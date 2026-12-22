# 엔진(세기 0.8)으로 먼저 차분하게 바꾼 뒤, 그 결과에 RVC(bang_200e)로 방현수 목소리를 다시 입힌다.
# run_cushion.py를 같은 셀에서 먼저 '%run -i'로 돌린 뒤 실행(y1, y2, x48, DES, GATE, m, T를 그대로 씀).
import os, subprocess, numpy as np, torch, soundfile as sf, torchaudio.functional as AF
D = '/content/drive/MyDrive/쿠션_변환작업'
def sh(c):
    r = subprocess.run(c, shell=True, capture_output=True, text=True)
    if r.returncode: print(r.stdout[-1500:], r.stderr[-1500:]); raise SystemExit('실패: ' + c[:80])
print('조합 1/3 RVC 준비')
if not os.path.exists('/content/Applio'):
    sh('cd /content && git clone -q --depth 1 https://github.com/IAHispano/Applio.git')
    sh('pip install -q faiss-cpu torchcrepe torchfcpe stftpitchshift soxr einops noisereduce pedalboard onnxruntime onnx')
    sh('cd /content/Applio && python -c "from rvc.lib.tools.prerequisites_download import prequisites_download_pipeline as p; p(False, True, True)"')
t48 = np.arange(len(x48)) / 48000
des = np.zeros(len(x48), bool)
for s, e in DES: des |= (t48 >= s) & (t48 < e)
g = np.zeros(len(x48), bool)
for s, e in GATE: g |= (t48 >= s) & (t48 < e)
sm = lambda a, ms: np.convolve(a.astype(np.float32), np.ones(int(48 * ms)) / int(48 * ms), 'same')
mute48 = np.repeat(m, 3)[:len(x48)]; mute48 = np.pad(mute48, (0, len(x48) - len(mute48)))
for k, (name, y, mask) in enumerate([('조합_v1_분노구간만', y1, g & ~des), ('조합_v2_분노부터계속', y2, (t48 >= GATE[0][0]) & ~des)]):
    print(f'조합 {k + 2}/3 {name}')
    sf.write('/content/eng.wav', np.clip(y, -1, 1), 16000)
    sh(f'cd /content/Applio && python core.py infer --input-path /content/eng.wav --output-path /content/eng_rvc.wav --pth-path "{D}/bang_200e.pth" --index-path "{D}/bang.index" --index-rate 0.75 --pitch 0 --protect 0.33 --f0-method rmvpe --embedder-model contentvec --export-format WAV')
    r, rsr = sf.read('/content/eng_rvc.wav', dtype='float32'); r = r.mean(1) if r.ndim > 1 else r
    r = AF.resample(torch.from_numpy(r), rsr, 48000).numpy(); r = np.pad(r, (0, max(0, len(x48) - len(r))))[:len(x48)]
    a = sm(mask, 80); out = ((1 - a) * x48 + a * r) * (1 - mute48)
    sf.write(f'{D}/{name}.wav', np.clip(out, -1, 1), 48000)
print('끝. 드라이브 쿠션_변환작업 폴더에 조합_v1_분노구간만.wav, 조합_v2_분노부터계속.wav 저장 (48kHz)')
