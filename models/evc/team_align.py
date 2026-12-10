"""조원 녹음 쌍 → 학습용 특징·정렬 캐시 (train_ko.py와 같은 방식: WavLM 6층 특징, 코사인 DTW로 차분 목표 정렬).

입력: data/team_rec/<이름>/wav16/<이름>_NN_ang.wav, <이름>_NN_neu.wav  (team_rec_check.py가 m4a에서 만든 것)
출력: data/team_rec/<이름>/aligned.pt = [dict(x, y, spk, num, kind)]  kind: 'clean'(녹음 그대로) / 'phone'(전화 음질로 바꾼 것)
  phone 쪽은 converter_ko_phone 학습과 같이 입력·목표 모두 전화 음질(8kHz·300~3400Hz·μ-law)이다.
사용법: python models/evc/team_align.py <이름> [<이름> ...]   (이미 있으면 건너뜀)
"""
import glob
import os
import re
import sys
import time

import soundfile as sf
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_ko_utils import phone  # noqa: E402
from train import dtw_target  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")


def feats(x):
    with torch.inference_mode():
        return knn.get_features(torch.as_tensor(x, dtype=torch.float32)[None]).clone()


for name in sys.argv[1:]:
    d = os.path.join(ROOT, "data/team_rec", name)
    out = os.path.join(d, "aligned.pt")
    if os.path.exists(out):
        print(f"{name}: 이미 있음 ({out})"); continue
    rows, t0 = [], time.time()
    for ap in sorted(glob.glob(os.path.join(d, "wav16", f"{name}_*_ang.wav"))):
        num = int(re.search(r"_(\d+)_ang\.wav$", ap).group(1))
        npth = ap.replace("_ang.wav", "_neu.wav")
        if not os.path.exists(npth):
            print(f"  {num:02d}: 차분 파일 없음, 건너뜀"); continue
        a_w, n_w = sf.read(ap, dtype="float32")[0], sf.read(npth, dtype="float32")[0]
        for kind, f in (("clean", lambda w: w), ("phone", lambda w: phone(w, 16000))):
            a, b = feats(f(a_w)), feats(f(n_w))
            rows.append(dict(x=a.half(), y=dtw_target(a, b).half(), spk=f"team_{name}", num=num, kind=kind))
    torch.save(rows, out)
    print(f"{name}: {len(rows) // 2}쌍 × (그대로·전화 음질) → {out} ({time.time() - t0:.0f}s)", flush=True)
