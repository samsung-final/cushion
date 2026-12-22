# 쿠션 엔진 변환 모델(converter_ko_team2, 세기 0.8)로 시연 음성 2개 만들기 (코랩 GPU). 드라이브 '쿠션_변환작업' 폴더를 씀.
# 계산은 models/evc/demo_voice.py의 convert()와 같다: 0.24초 조각, WavLM 최근 3초 → 변환 모델로 차분한 쪽으로 0.8만큼
# → 평균 맞추기 → 방현수 녹음에서 가장 비슷한 조각 4개 평균(kNN-VC) → 보코더. 미래 소리는 보지 않는다.
# v1: 분노 판별기가 켜진 구간만 변환 / v2: 처음 분노가 잡힌 6.7초부터 생산 대사 전부 변환. 설계 대사는 원래 소리. 욕설은 kws-v12.1로 묵음.
import os, sys, glob, subprocess, numpy as np, torch, soundfile as sf, torchaudio.functional as AF
D = '/content/drive/MyDrive/쿠션_변환작업'; sys.path.insert(0, D)
ALPHA = float(os.environ.get('ALPHA', 0.8))   # 변환 세기 0~1
ONLY = os.environ.get('ONLY', '')               # 'always'면 생산 대사 전부(처음부터) 변환한 버전 하나만 만든다
K, SR, CH, HOP, CTX, CV_CTX, WX, N0, XF = 4, 16000, 3840, 320, 8, 32, 3 * 16000, 100, 320
FADE = np.linspace(0, 1, XF, dtype=np.float32)
dev = 'cuda'
print('1/5 모델 불러오기')
from train import Converter
knn = torch.hub.load('bshall/knn-vc', 'knn_vc', prematched=True, trust_repo=True, pretrained=True, device=dev)
cv = Converter().to(dev); cv.load_state_dict(torch.load(f'{D}/converter_ko.pt', map_location=dev)); cv.eval()
PRIOR = torch.load(f'{D}/prior_mean.pt', map_location=dev)
with torch.inference_mode():
    pool = torch.cat([knn.get_features(torch.as_tensor(w[i:i + 30 * SR])).clone()
                      for w in (sf.read(p, dtype='float32')[0] for p in sorted(glob.glob(f'{D}/bang_wav16/*.wav')))
                      for i in range(0, len(w), 30 * SR) if len(w) - i >= SR // 2])
pool_n, vmean = torch.nn.functional.normalize(pool, dim=-1), pool.mean(0)
print(f'방현수 목표 목소리 {len(pool) / 50 / 60:.1f}분')

subprocess.run(f'ffmpeg -loglevel error -y -i "{D}/2.m4a" -ac 1 -ar 48000 /content/in48.wav', shell=True, check=True)
x48, _ = sf.read('/content/in48.wav', dtype='float32')
x = np.clip(AF.resample(torch.from_numpy(x48), 48000, SR).numpy(), -1, 1).astype(np.float32)
T = len(x) / SR
DES = [(0, 2.5), (11.3, 12.8), (23.5, 27.4), (37.5, 41.9), (59.7, 64.8), (72.2, 76.0), (83.2, 86.7), (93.2, T)]  # 설계 대사(받아쓰기 시각)
GATE = [(6.7, 9.8), (11.5, 14.6), (29.8, 32.9), (66.2, 72.2), (78.7, 82.8)]  # 분노 판별기①(엔진과 같게 0.96초마다 최근 2초, 기준 0.5, 3초 유지)이 켜진 구간
isdes = lambda t: any(s <= t < e for s, e in DES)

def join(full, n, held):
    if len(full) < n + XF: full = np.concatenate([np.zeros(n + XF - len(full), np.float32), full])
    seg = full[-n - XF:-XF].copy()
    if held is not None: seg[:XF] = held * (1 - FADE) + seg[:XF] * FADE
    return seg, full[-XF:].copy()

def convert(target_on):
    """target_on(t초) -> 그 조각을 변환할지. 켜고 끌 때 조각마다 0.25씩 서서히(엔진과 같음)."""
    pad = (-len(x)) % CH
    xp = np.concatenate([np.zeros(WX, np.float32), x, np.zeros(pad, np.float32)])
    hist, vhist, out = torch.zeros(0, 1024, device=dev), torch.zeros(0, 1024, device=dev), []
    acc, nfr, held, on = torch.zeros(1024, device=dev), 0, None, 0.0
    with torch.inference_mode():
        for e in range(WX, len(xp) + 1, CH):
            t = (e - WX) / SR
            on += float(np.clip((1.0 if target_on(t - CH / SR) else 0.0) - on, -0.25, 0.25))
            f = knn.get_features(torch.as_tensor(xp[e - WX:e]))[-CH // HOP:]
            hist = torch.cat([hist, f])[-(CV_CTX + len(f)):]
            c = f + ALPHA * (cv(hist[None])[0][-len(f):] - f)
            if not isdes(t - CH / SR):               # 평균 맞추기는 생산(고객) 소리로만 쌓는다(실제 서비스는 고객 소리만 들어옴)
                acc += c.sum(0); nfr += len(c)
            c = c - (acc + N0 * PRIOR) / (nfr + N0) + vmean
            s = torch.nn.functional.normalize(c, dim=-1) @ pool_n.T
            c = pool[s.topk(K, dim=-1).indices].mean(1)
            vin = torch.cat([vhist, c])
            v, held = join(knn.hifigan(vin[None]).squeeze().float().cpu().numpy(), len(c) * HOP, held)
            vhist = vin[-CTX:]
            out.append(v if on >= 1 else (1 - on) * xp[e - len(v) - XF:e - XF] + on * v)
    if held is not None: out.append(held * min(on, 1.0))
    return np.concatenate(out)[CH + XF:CH + XF + len(x)]   # 첫 조각은 앞 패딩이라 CH+XF만큼 밀림(demo_voice와 같음)

print(f'변환 세기 {ALPHA}')
if ONLY == 'always':
    print('2/5 항상 변환 (생산 대사 전부)')
    OUTS = [(f'엔진_항상_세기{ALPHA}', convert(lambda t: not isdes(t)))]
else:
    print('2/5 v1 변환 (분노 구간만)')
    y1 = convert(lambda t: any(s <= t < e for s, e in GATE) and not isdes(t))
    print('3/5 v2 변환 (6.7초부터 계속)')
    y2 = convert(lambda t: t >= GATE[0][0] and not isdes(t))
    OUTS = [('엔진_v1_분노구간만', y1), ('엔진_v2_분노부터계속', y2)]

print('4/5 욕설 필터 (kws-v12.1)')
from kws_stream import KwsFilter, HOP as KH
kws = KwsFilter(device=dev, weights=f'{D}/kws-v12.1.pt')
w = kws.new_call()
for _ in range(5): w.push(np.zeros(KH, np.float32))
call = kws.new_call(); res = [call.push(x[k * KH:(k + 1) * KH]) for k in range(len(x) // KH)]
mute_k = [k for k, q in enumerate(res) if q['mute'] and not isdes(k * .24)]
thr_k = [k for k, q in enumerate(res) if q['threat_start']]
m = np.zeros(len(x), np.float32)
for k in mute_k: m[k * KH:(k + 1) * KH] = 1
m = np.convolve(m, np.ones(320) / 320, 'same')    # 묵음 경계 20ms 서서히

for name, y in OUTS:
    y = y[:len(x)] * (1 - m[:len(y)])
    sf.write(f'{D}/{name}.wav', np.clip(y, -1, 1), SR)
print('5/5 끝. 드라이브 쿠션_변환작업 폴더에 저장 (16kHz):', ', '.join(n + '.wav' for n, _ in OUTS))
print('묵음(초):', ' '.join(f'{k * .24:.2f}' for k in mute_k) or '없음')
print('협박 알림(초):', ' '.join(f'{k * .24:.2f}' for k in thr_k) or '없음')
