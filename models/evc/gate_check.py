"""실시간 분노 감지(변환 켜기/끄기)용: 판별기 ①(소리만)이 최근 2초 구간만 보고도 분노/차분을 가르는가.

검증 화자(ETRI 21~25번, 판별기·변환 모델 기준을 고를 때만 씀)의 분노·차분 녹음을 1초 간격 2초 구간으로 잘라
구간별 분노 확률을 구하고, 지수 평활(새 값 절반)한 값이 기준을 넘는 비율을 본다.
  분노 녹음: 문장 안에서 한 번이라도 켜지는 비율, 켜진 구간 비율
  차분 녹음: 한 번이라도 잘못 켜지는 비율
사용법: python models/evc/gate_check.py
"""
import os
import sys

import numpy as np
import soundfile as sf
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_ko_utils import phone  # noqa: E402
from judge import embed  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
SR, WIN, STEP = 16000, 32000, 16000
knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
J = torch.load(os.path.join(ROOT, "data/models/judge3/judge3_full.pt"))
st = J["model1"]; lin = torch.nn.Linear(1024, 3); lin.load_state_dict(st["state"]); lin.eval()
print("저장된 기준:", J["threshold"], "| 분류:", J["classes"], flush=True)


def probs(wav):
    """1초마다 최근 2초(처음엔 있는 만큼, 최소 1초)의 분노 확률."""
    out = []
    for e in range(SR, len(wav) + STEP, STEP):
        seg = wav[max(0, e - WIN):min(e, len(wav))]
        with torch.no_grad():
            z = embed(knn.wavlm, phone(seg, SR))
            out.append(float(torch.softmax(lin((z - st["mu"]) / st["sd"]), -1)[0]))
    return np.array(out)


def smooth(p):
    s, out = None, []
    for v in p:
        s = v if s is None else 0.5 * s + 0.5 * v
        out.append(s)
    return np.array(out)


val = [d for d in torch.load(os.path.join(ROOT, "data/models/converter_ko/aligned_ko.pt"), mmap=True)["val"] if d["spk"].startswith("etri")]
P = {"분노": [], "차분": []}
for i, d in enumerate(val):
    for k, key in (("분노", "ang"), ("차분", "neu")):
        P[k].append(smooth(probs(sf.read(d[key], dtype="float32")[0])))
    if i % 20 == 0:
        print(f"{i}/{len(val)}", flush=True)
print(f"\n검증 화자 ETRI 21~25번, 문장 {len(val)}개씩 (1초마다 최근 2초 판정, 평활)")
print("기준 | 분노 문장에서 켜짐 | 분노 문장 중 켜진 구간 | 차분 문장에서 잘못 켜짐 | 차분 문장 중 잘못 켜진 구간")
for t in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
    a_any = np.mean([(p >= t).any() for p in P["분노"]]); a_frac = np.mean(np.concatenate(P["분노"]) >= t)
    n_any = np.mean([(p >= t).any() for p in P["차분"]]); n_frac = np.mean(np.concatenate(P["차분"]) >= t)
    print(f"{t:.1f}  | {a_any:6.0%} | {a_frac:6.0%} | {n_any:6.0%} | {n_frac:6.0%}")
