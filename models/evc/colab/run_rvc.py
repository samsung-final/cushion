# 쿠션 시연 음성 2개 만들기 (코랩 GPU). 드라이브의 '쿠션_변환작업' 폴더를 씀.
# v1: 생산 대사 중 분노 판별기가 켜진 구간만 방현수 목소리 / v2: 처음 분노가 잡힌 순간(6.7초)부터 생산 대사 전부 방현수 목소리
# 둘 다 욕설 필터(kws-v12.1)가 잡은 0.24초 조각은 묵음. 설계 대사는 원래 목소리 그대로.
import os, sys, subprocess, numpy as np, torch, soundfile as sf, torchaudio.functional as AF
D = '/content/drive/MyDrive/쿠션_변환작업'
def sh(c):
    r = subprocess.run(c, shell=True, capture_output=True, text=True)
    if r.returncode: print(r.stdout[-1500:], r.stderr[-1500:]); raise SystemExit('실패: ' + c[:80])
print('1/5 준비 (약 2분)')
if not os.path.exists('/content/Applio'):
    sh('cd /content && git clone -q --depth 1 https://github.com/IAHispano/Applio.git')
    sh('pip install -q faiss-cpu torchcrepe torchfcpe stftpitchshift soxr einops noisereduce pedalboard onnxruntime onnx')
    sh('cd /content/Applio && python -c "from rvc.lib.tools.prerequisites_download import prequisites_download_pipeline as p; p(False, True, True)"')
sh(f'ffmpeg -loglevel error -y -i "{D}/2.m4a" -ac 1 -ar 48000 /content/in48.wav')
x48, _ = sf.read('/content/in48.wav', dtype='float32')
x16 = AF.resample(torch.from_numpy(x48), 48000, 16000).numpy()
T = len(x48) / 48000; print(f'녹음 {T:.1f}초')

print('2/5 방현수 목소리로 변환 (RVC bang_200e)')
sh(f'cd /content/Applio && python core.py infer --input-path /content/in48.wav --output-path /content/rvc.wav --pth-path "{D}/bang_200e.pth" --index-path "{D}/bang.index" --index-rate 0.75 --pitch 0 --protect 0.33 --f0-method rmvpe --embedder-model contentvec --export-format WAV')
r, rsr = sf.read('/content/rvc.wav', dtype='float32')
r = r.mean(1) if r.ndim > 1 else r
r = AF.resample(torch.from_numpy(r), rsr, 48000).numpy()
r = np.pad(r, (0, max(0, len(x48) - len(r))))[:len(x48)]

print('3/5 욕설 필터 (kws-v12.1, 0.24초 조각)')
sys.path.insert(0, D); from kws_stream import KwsFilter, HOP
kws = KwsFilter(device='cuda', weights=f'{D}/kws-v12.1.pt')
w = kws.new_call()
for _ in range(5): w.push(np.zeros(HOP, np.float32))
call = kws.new_call(); res = [call.push(x16[k*HOP:(k+1)*HOP]) for k in range(len(x16) // HOP)]
mute_k = [k for k, q in enumerate(res) if q['mute']]; thr_k = [k for k, q in enumerate(res) if q['threat_start']]

print('4/5 섞기')
DES = [(0, 2.5), (11.3, 12.8), (23.5, 27.4), (37.5, 41.9), (59.7, 64.8), (72.2, 76.0), (83.2, 86.7), (93.2, T)]  # 설계 대사(받아쓰기 시각)
GATE = [(6.7, 9.8), (11.5, 14.6), (29.8, 32.9), (66.2, 72.2), (78.7, 82.8)]  # 분노 판별기①(엔진과 같게 0.96초마다 최근 2초, 기준 0.5, 3초 유지)이 켜진 구간
t = np.arange(len(x48)) / 48000
des = np.zeros(len(x48), bool)
for s, e in DES: des |= (t >= s) & (t < e)
def smooth(m, ms):
    n = int(48 * ms); k = np.ones(n) / n
    return np.convolve(m.astype(np.float32), k, 'same')
mute = np.zeros(len(x48), bool)
for k in mute_k: mute[int(k*.24*48000):int((k+1)*.24*48000)] = True
mute &= ~des
g1 = np.zeros(len(x48), bool)
for s, e in GATE: g1 |= (t >= s) & (t < e)
masks = {'v1_분노구간만': g1 & ~des, 'v2_분노부터계속': (t >= GATE[0][0]) & ~des}
for name, m in masks.items():
    a = smooth(m, 80); y = (1 - a) * x48 + a * r
    y *= 1 - smooth(mute, 20)
    sf.write(f'{D}/{name}.wav', np.clip(y, -1, 1), 48000)
sf.write(f'{D}/방현수_전체변환.wav', np.clip(r, -1, 1), 48000)

print('5/5 끝. 드라이브 쿠션_변환작업 폴더에 v1_분노구간만.wav, v2_분노부터계속.wav, 방현수_전체변환.wav 저장')
print('묵음(초):', ' '.join(f'{k*.24:.2f}' for k in mute_k if not des[int(k*.24*48000)]) or '없음')
print('협박 알림(초):', ' '.join(f'{k*.24:.2f}' for k in thr_k) or '없음')
