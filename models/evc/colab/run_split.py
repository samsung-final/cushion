# 생산·설계 분리 방식: 생산 대사만 이어 붙여 엔진(쿠션 변환 모델)에 한 번에 넣고, 바뀐 소리를 원래 자리에 돌려놓은 뒤 설계 원래 소리를 붙인다.
# (12/22 청취: 설계 말 뒤 생산 첫소리 '아', '어', '지'가 안 바뀜 → 원인: 설계 구간에서 변환을 껐다 켤 때 0.25씩 서서히 켜져 약 1초가 덜 바뀜,
#  받아쓰기 시각이 말 경계와 조금 어긋남. 그래서 생산 소리만 끊김 없이 변환하고, 경계는 경계 근처의 가장 조용한 곳으로 다시 잡는다.)
# 욕설 필터도 실제 서비스처럼 생산(고객) 소리만 보고 묵음한다.
import os, sys, glob, subprocess
os.environ.setdefault('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments:True')
import numpy as np, torch, soundfile as sf, torchaudio.functional as AF
D = '/content/drive/MyDrive/쿠션_변환작업'; sys.path.insert(0, D)
ALPHA = float(os.environ.get('ALPHA', 0.8))     # 변환 세기 0~1
# 시간별 세기: '0:0,30:0.4,60:0.8' = 0초부터 0, 30초부터 0.4, 60초부터 0.8 (원래 녹음 기준). 비우면 ALPHA 하나로.
SCHED = sorted((float(a), float(b)) for a, b in (p.split(':') for p in os.environ.get('ALPHAS', '').split(',') if p))
def alpha_at(t):
    a = ALPHA if not SCHED else SCHED[0][1]
    for t0, v in SCHED:
        if t >= t0: a = v
    return a
START = float(os.environ.get('START', 6.7))     # 이 시각(원래 녹음 기준, 초)부터 생산 대사 변환. 6.7 = 분노 판별기가 처음 켜진 때, 0 = 처음부터 항상
K = int(os.environ.get('K', 8))                 # 방현수 녹음에서 비슷한 조각 몇 개를 평균할지(12/16 실험: 8개가 4개보다 틀린 글자 23%→18%)
COMBO = os.environ.get('COMBO', '1') == '1'     # 1이면 엔진 결과에 RVC(bang_200e)를 입힌 혼합 버전도 같이 만든다(생산 소리만 넣음)
SR, CH, HOP, CTX, CV_CTX, WX, N0, XF = 16000, 3840, 320, 8, 32, 3 * 16000, 100, 320
FADE = np.linspace(0, 1, XF, dtype=np.float32)
dev = 'cuda'
print(f'1/5 모델 불러오기 (세기 {ALPHA}, {START}초부터, 조각 {K}개)')
from train import Converter
knn = torch.hub.load('bshall/knn-vc', 'knn_vc', prematched=True, trust_repo=True, pretrained=True, device=dev)
cv = Converter().to(dev); cv.load_state_dict(torch.load(f'{D}/converter_ko.pt', map_location=dev)); cv.eval()
PRIOR = torch.load(f'{D}/prior_mean.pt', map_location=dev)
# 방현수 녹음 특징: GPU에서 30초씩 넣으면 WavLM 메모리가 길이²로 커져 14GB를 넘으므로(12/22 T4에서 메모리 부족) 10초씩 뽑아 CPU에 모은다.
feats = []
with torch.inference_mode():
    for p in sorted(glob.glob(f'{D}/bang_wav16/*.wav')):
        w = sf.read(p, dtype='float32')[0]; w = w.mean(1) if w.ndim > 1 else w
        for i in range(0, len(w), 10 * SR):
            if len(w) - i >= SR // 2: feats.append(knn.get_features(torch.as_tensor(w[i:i + 10 * SR])).float().cpu())
        torch.cuda.empty_cache()
pool = torch.cat(feats).to(dev); del feats
pool_n, vmean = torch.nn.functional.normalize(pool, dim=-1), pool.mean(0)

subprocess.run(f'ffmpeg -loglevel error -y -i "{D}/2.m4a" -ac 1 -ar 16000 /content/in16.wav', shell=True, check=True)
x, _ = sf.read('/content/in16.wav', dtype='float32'); x = np.clip(x, -1, 1).astype(np.float32); N = len(x); T = N / SR

print('2/5 생산·설계 경계 다시 잡기')
DES = [(0, 2.5), (11.3, 12.8), (23.5, 27.4), (37.5, 41.9), (59.7, 64.8), (72.2, 76.0), (83.2, 86.7), (93.2, T)]  # 설계 대사(받아쓰기 시각)
fr = 160; e = np.convolve((x ** 2)[:N // fr * fr].reshape(-1, fr).mean(1), np.ones(10) / 10, 'same')   # 10ms마다, 100ms 평균 세기
def quiet(b, w=0.8):
    lo, hi = max(0, int((b - w) * 100)), min(len(e) - 1, int((b + w) * 100))
    return (lo + int(np.argmin(e[lo:hi + 1]))) / 100
# 말을 끊고 들어가 조용한 틈이 없는 경계(-60dB보다 시끄러움)는 화자 특징(WavLM 화자 인식 모델)으로 누가 말하는지 보고 자른다.
from transformers import AutoFeatureExtractor, WavLMForXVector
fe = AutoFeatureExtractor.from_pretrained('microsoft/wavlm-base-plus-sv'); sv = WavLMForXVector.from_pretrained('microsoft/wavlm-base-plus-sv').to(dev).eval()
def xvec(t0, t1):
    seg = x[max(0, int(t0 * SR)):min(N, int(t1 * SR))]
    with torch.inference_mode():
        z = sv(**{k: v.to(dev) for k, v in fe(seg, sampling_rate=SR, return_tensors='pt').items()}).embeddings[0]
    return torch.nn.functional.normalize(z, dim=-1)
def ref(ivs):
    zs = [xvec(t, t + 1.0) for s, e_ in ivs for t in np.arange(s + 0.5, e_ - 1.5, 0.5)]
    return torch.nn.functional.normalize(torch.stack(zs).mean(0), dim=-1)
PRO0, prev = [], 0.0
for s_, e_ in DES:
    if s_ > prev: PRO0.append((prev, s_))
    prev = e_
R_pro, R_des = ref(PRO0), ref([d for d in DES if d[1] - d[0] > 2.5])
MANUAL = {}   # 들어 보고 고칠 경계: {받아쓰기 시각: 바꿀 시각}, 예 {41.9: 42.0}
def cut(b, left_is_pro, w=1.0):
    q = quiet(b)
    if 10 * np.log10(e[int(q * 100)] + 1e-10) < -60: return q, '조용한 틈'
    if b in MANUAL: return MANUAL[b], '직접 지정'
    return b, '받아쓰기'    # 12/22 청취: 화자 인식으로 자르면 40~41초 설계가 바뀌고 87~88초 생산이 안 바뀜 → 틈 없는 경계는 받아쓰기 시각 그대로
    ps = np.arange(b - w, b + w + 1e-9, 0.05)
    sc = np.array([float(xvec(p - 0.3, p + 0.3) @ R_pro - xvec(p - 0.3, p + 0.3) @ R_des) for p in ps])   # +면 생산, -면 설계
    sgn = 1 if left_is_pro else -1
    best = max(range(1, len(ps)), key=lambda i: sgn * (sc[:i].sum() - sc[i:].sum()))
    return float(ps[best]), '목소리'
DESr = []
for s_, e_ in DES:
    S, how1 = (0.0, '-') if s_ == 0 else cut(s_, True)
    E2, how2 = (T, '-') if e_ >= T - 1e-6 else cut(e_, False)
    DESr.append((S, E2)); print(f'  설계 {s_:5.1f}~{e_:5.1f}초 → {S:5.2f}({how1})~{E2:5.2f}({how2})초')
del sv, fe; torch.cuda.empty_cache()                 # 화자 인식 모델은 경계 잡기에만 씀
PRO, prev = [], 0.0
for s, e_ in DESr:
    if s > prev: PRO.append((prev, s))
    prev = e_
if prev < T: PRO.append((prev, T))
iv = [(int(s * SR), int(e_ * SR)) for s, e_ in PRO]
stream = np.concatenate([x[a:b] for a, b in iv])
otime = np.concatenate([np.arange(a, b) for a, b in iv]) / SR     # 이어 붙인 소리의 각 샘플이 원래 녹음 몇 초인지
print(f'  생산 대사 {len(stream) / SR:.1f}초를 이어 붙임')

def join(full, n, held):
    if len(full) < n + XF: full = np.concatenate([np.zeros(n + XF - len(full), np.float32), full])
    seg = full[-n - XF:-XF].copy()
    if held is not None: seg[:XF] = held * (1 - FADE) + seg[:XF] * FADE
    return seg, full[-XF:].copy()

print('3/5 엔진 변환 (생산 소리만, 끊김 없이)')
pad = (-len(stream)) % CH
xp = np.concatenate([np.zeros(WX, np.float32), stream, np.zeros(pad, np.float32)])
hist, vhist, out = torch.zeros(0, 1024, device=dev), torch.zeros(0, 1024, device=dev), []
acc, nfr, held = torch.zeros(1024, device=dev), 0, None
on = 1.0 if START <= 0 else 0.0
with torch.inference_mode():
    for e2 in range(WX, len(xp) + 1, CH):
        i0 = min(len(stream) - 1, max(0, e2 - WX - CH))
        on += float(np.clip((1.0 if otime[i0] >= START else 0.0) - on, -0.25, 0.25))
        f = knn.get_features(torch.as_tensor(xp[e2 - WX:e2]))[-CH // HOP:]
        hist = torch.cat([hist, f])[-(CV_CTX + len(f)):]
        c = f + alpha_at(otime[i0]) * (cv(hist[None])[0][-len(f):] - f)
        acc += c.sum(0); nfr += len(c)
        c = c - (acc + N0 * PRIOR) / (nfr + N0) + vmean
        s = torch.nn.functional.normalize(c, dim=-1) @ pool_n.T
        c = pool[s.topk(K, dim=-1).indices].mean(1)
        vin = torch.cat([vhist, c])
        v, held = join(knn.hifigan(vin[None]).squeeze().float().cpu().numpy(), len(c) * HOP, held)
        vhist = vin[-CTX:]
        out.append(v if on >= 1 else (1 - on) * xp[e2 - len(v) - XF:e2 - XF] + on * v)
if held is not None: out.append(held * min(on, 1.0))
ys = np.concatenate(out)[CH + XF:CH + XF + len(stream)]
ys = np.pad(ys, (0, len(stream) - len(ys)))

print('4/5 욕설 필터 (생산 소리만)')
from kws_stream import KwsFilter, HOP as KH
kws = KwsFilter(device=dev, weights=f'{D}/kws-v12.1.pt', wavlm=knn.wavlm)   # WavLM은 엔진 것을 같이 씀(엔진과 같음, 메모리 1.2GB 아낌)
w = kws.new_call()
for _ in range(5): w.push(np.zeros(KH, np.float32))
call = kws.new_call(); res = [call.push(stream[k * KH:(k + 1) * KH]) for k in range(len(stream) // KH)]
m = np.zeros(len(stream), np.float32)
for k, q in enumerate(res):
    if q['mute']: m[k * KH:(k + 1) * KH] = 1
m = np.convolve(m, np.ones(320) / 320, 'same')
ys_raw = ys.copy(); ys = ys * (1 - m)

print('5/5 원래 자리에 돌려놓고 설계 소리 붙이기')
y, pos, fade = x.copy(), 0, 160                           # 경계 10ms만 서서히(딸깍 소리 방지)
for a, b in iv:
    seg = ys[pos:pos + (b - a)]; pos += b - a
    r = np.ones(b - a, np.float32); n = min(fade, (b - a) // 2)
    r[:n] = np.linspace(0, 1, n); r[len(r) - n:] = np.linspace(1, 0, n)
    y[a:b] = (1 - r) * x[a:b] + r * seg
TAG = ('세기' + '_'.join(f'{v:g}' for _, v in SCHED) if SCHED else f'세기{ALPHA}')
name = f'분리_엔진_K{K}_{TAG}_' + ('항상' if START <= 0 else f'{START}초부터')
sf.write(f'{D}/{name}.wav', np.clip(y, -1, 1), SR)
mt = sorted({round(float(otime[k * KH]), 2) for k, q in enumerate(res) if q['mute']})
print(f'끝. 드라이브 쿠션_변환작업 폴더에 {name}.wav 저장 (16kHz)')
print('묵음(원래 녹음 기준 초):', ' '.join(f'{t:.2f}' for t in mt) or '없음')
print('협박 알림(초):', ' '.join(f'{float(otime[k * KH]):.2f}' for k, q in enumerate(res) if q['threat_start']) or '없음')

del kws, call, w; torch.cuda.empty_cache()
if COMBO:
    # 혼합: 이어 붙인 생산 소리의 엔진 결과(묵음 전)만 RVC에 넣는다. 설계 소리는 RVC에도 들어가지 않는다.
    def sh(c):
        r = subprocess.run(c, shell=True, capture_output=True, text=True)
        if r.returncode: print(r.stdout[-1500:], r.stderr[-1500:]); raise SystemExit('실패: ' + c[:80])
    print('혼합 1/2 RVC 준비')
    if not os.path.exists('/content/Applio'):
        sh('cd /content && git clone -q --depth 1 https://github.com/IAHispano/Applio.git')
        sh('pip install -q faiss-cpu torchcrepe torchfcpe stftpitchshift soxr einops noisereduce pedalboard onnxruntime onnx')
        sh('cd /content/Applio && python -c "from rvc.lib.tools.prerequisites_download import prequisites_download_pipeline as p; p(False, True, True)"')
    print('혼합 2/2 RVC 변환 (생산 소리만)')
    sf.write('/content/stream_eng.wav', np.clip(ys_raw, -1, 1), SR)
    sh(f'cd /content/Applio && python core.py infer --input-path /content/stream_eng.wav --output-path /content/stream_rvc.wav --pth-path "{D}/bang_200e.pth" --index-path "{D}/bang.index" --index-rate 0.75 --pitch 0 --protect 0.33 --f0-method rmvpe --embedder-model contentvec --export-format WAV')
    r, rsr = sf.read('/content/stream_rvc.wav', dtype='float32'); r = r.mean(1) if r.ndim > 1 else r
    subprocess.run(f'ffmpeg -loglevel error -y -i "{D}/2.m4a" -ac 1 -ar 48000 /content/in48.wav', shell=True, check=True)
    x48, _ = sf.read('/content/in48.wav', dtype='float32')
    r = AF.resample(torch.from_numpy(r), rsr, 48000).numpy(); L = len(stream) * 3; r = np.pad(r, (0, max(0, L - len(r))))[:L]
    s48 = np.concatenate([x48[a * 3:b * 3] for a, b in iv]); s48 = np.pad(s48, (0, max(0, L - len(s48))))[:L]
    wgt = np.repeat((otime >= START).astype(np.float32), 3)[:L]                     # START 전은 원래 소리(엔진 v2와 같게)
    wgt = np.convolve(wgt, np.ones(3840) / 3840, 'same')                              # 켜질 때 80ms 서서히
    rs = (wgt * r + (1 - wgt) * s48) * (1 - np.repeat(m, 3)[:L])
    y48, pos, fade = x48.copy(), 0, 480
    for a, b in iv:
        a3, b3 = a * 3, min(b * 3, len(x48)); seg = rs[pos:pos + (b3 - a3)]; pos += b * 3 - a * 3
        rr = np.ones(b3 - a3, np.float32); n = min(fade, (b3 - a3) // 2)
        rr[:n] = np.linspace(0, 1, n); rr[len(rr) - n:] = np.linspace(1, 0, n)
        y48[a3:b3] = (1 - rr) * x48[a3:b3] + rr * seg[:b3 - a3]
    name2 = f'분리_혼합_K{K}_{TAG}_' + ('항상' if START <= 0 else f'{START}초부터')
    sf.write(f'{D}/{name2}.wav', np.clip(y48, -1, 1), 48000)
    print(f'혼합 끝. {name2}.wav 저장 (48kHz)')
