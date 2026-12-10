"""조원 녹음(m4a) → 16kHz wav 변환 + 품질 점검.

점검: 길이, 최대 크기·찢어짐, 말소리 대비 배경 잡음, 음높이, 판별기 ①(소리만)의 분노 확률(화남 버전이 실제로 화나게 들리는지).
사용법: python models/evc/team_rec_check.py <녹음폴더(name_NN_neu/ang.m4a)> <PyAV 경로(선택)>
  → <녹음폴더>/wav16/name_NN_neu.wav, name_NN_ang.wav
"""
import glob
import os
import sys

if len(sys.argv) > 2:
    sys.path.insert(0, sys.argv[2])
import av  # noqa: E402
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402
import torchaudio.functional as AF  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_ko_utils import phone  # noqa: E402
from judge import embed  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
D = sys.argv[1]
OUT = os.path.join(D, "wav16")
os.makedirs(OUT, exist_ok=True)


def decode(p):
    c = av.open(p); s = c.streams.audio[0]
    def mono(f):
        a = f.to_ndarray().astype(np.float32)
        return a.mean(0) if f.format.is_planar else a.reshape(-1, s.channels).mean(1)
    x = np.concatenate([mono(f) for f in c.decode(audio=0)]); sr = s.rate
    if np.abs(x).max() > 1.5:
        x = x / 32768.0
    return AF.resample(torch.from_numpy(x), sr, 16000).numpy(), sr


def f0(w):
    f = AF.detect_pitch_frequency(torch.as_tensor(w), 16000, frame_time=0.02, win_length=15, freq_low=60, freq_high=500).numpy()
    hop = len(w) // len(f); e = np.array([np.mean(w[i * hop:(i + 1) * hop] ** 2) for i in range(len(f))])
    return float(np.median(f[e > e.max() * 10 ** -2.5]))


knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
J = torch.load(os.path.join(ROOT, "data/models/judge3/judge3_full.pt"))["model1"]
lin = torch.nn.Linear(1024, 3); lin.load_state_dict(J["state"]); lin.eval()

rows = []
for p in sorted(glob.glob(os.path.join(D, "*.m4a"))):
    w, sr = decode(p)
    name = os.path.basename(p)[:-4]
    sf.write(os.path.join(OUT, name + ".wav"), np.clip(w, -1, 1), 16000)
    fr = w[: len(w) // 320 * 320].reshape(-1, 320); db = 10 * np.log10((fr ** 2).mean(1) + 1e-10)
    with torch.no_grad():
        pa = float(torch.softmax(lin((embed(knn.wavlm, phone(w, 16000)) - J["mu"]) / J["sd"]), -1)[0])
    rows.append(dict(name=name, sr=sr, dur=len(w) / 16000, peak=float(np.abs(w).max()), clip=float(np.mean(np.abs(w) > 0.99)),
                     snr=float(np.percentile(db, 90) - np.percentile(db, 10)), f0=f0(w), anger=pa))
for r in rows:
    print(f"{r['name']:14s} {r['sr']}Hz {r['dur']:5.1f}초 최대 {r['peak']:.2f} 찢어짐 {r['clip'] * 100:4.1f}% 잡음차 {r['snr']:3.0f}dB 음높이 {r['f0']:4.0f}Hz 분노확률 {r['anger']:.2f}")
for k, lab in (("neu", "차분"), ("ang", "화남")):
    rs = [r for r in rows if r["name"].endswith(k)]
    print(f"[{lab} {len(rs)}개] 길이 평균 {np.mean([r['dur'] for r in rs]):.1f}초 | 음높이 중앙 {np.median([r['f0'] for r in rs]):.0f}Hz | "
          f"분노 확률 평균 {np.mean([r['anger'] for r in rs]):.2f}, 0.5 이상 {np.mean([r['anger'] >= 0.5 for r in rs]):.0%} | "
          f"찢어짐 있는 파일 {sum(r['clip'] > 0.001 for r in rs)}개")
