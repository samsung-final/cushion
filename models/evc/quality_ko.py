"""귀로 듣기 전에 보는 음질 객관 지표: 한국어 보코더가 소리를 먹먹하게 만드는가, 같은 사람 목소리로 남는가.

ETRI 시험 화자 5명(26~30번)의 분노 문장 100개를 다섯 가지로 만든다.
  원본 녹음 / 보코더만(영어) / 보코더만(한국어) / 변환+영어 보코더 / 변환+한국어 보코더
지표
  - 고음역 비율: 4~8kHz 에너지 / 전체 에너지. 먹먹해지면 줄어든다(원본 대비 %로 본다)
  - 스펙트럼 중심(Hz): 소리의 '밝기'. 먹먹해지면 낮아진다
  - 화자 유사도: microsoft/wavlm-base-plus-sv 화자 임베딩 코사인. 원본 녹음과, 같은 문장을 차분하게 말한 실제 녹음과 각각 비교
    (같은 파일 0.999, 다른 화자 약 0.75 수준)

사용법: python evc/quality_ko.py <변환모델작업폴더> <한국어보코더 g_ko_best.pt>
"""
import json
import os
import sys

import numpy as np
import soundfile as sf
import torch
from transformers import AutoFeatureExtractor, WavLMForXVector

sys.path.insert(0, os.path.dirname(__file__))
from train import Converter  # noqa: E402

WORK, VOC = sys.argv[1], sys.argv[2]
knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
HUB = os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"); sys.path.insert(0, HUB)
from hifigan.models import Generator  # noqa: E402
from hifigan.utils import AttrDict  # noqa: E402

ko = Generator(AttrDict(json.load(open(os.path.join(HUB, "hifigan/config_v1_wavlm.json")))))
ko.load_state_dict(torch.load(VOC, map_location="cpu")["generator"]); ko.remove_weight_norm(); ko.eval()
en = knn.hifigan
cv = Converter(); cv.load_state_dict(torch.load(os.path.join(WORK, "converter_ko.pt"))); cv.eval()
fe = AutoFeatureExtractor.from_pretrained("microsoft/wavlm-base-plus-sv")
sv = WavLMForXVector.from_pretrained("microsoft/wavlm-base-plus-sv").eval()
test = torch.load(os.path.join(WORK, "aligned_ko.pt"))["test"]
test = test[: int(os.environ.get("LIMIT", len(test)))]     # 빠른 점검용


def spec_stats(w):
    S = torch.stft(torch.tensor(w, dtype=torch.float32), 512, 128, window=torch.hann_window(512), return_complex=True).abs() ** 2
    f = torch.linspace(0, 8000, S.shape[0])[:, None]
    tot = S.sum()
    return float(S[f[:, 0] >= 4000].sum() / tot), float((S * f).sum() / tot)


def xvec(ws):
    with torch.no_grad():
        return torch.nn.functional.normalize(sv(**fe(ws, sampling_rate=16000, return_tensors="pt", padding=True)).embeddings, dim=-1)


NAMES = ["원본 녹음", "보코더만(영어)", "보코더만(한국어)", "변환+영어 보코더", "변환+한국어 보코더"]
R = {n: dict(hf=[], cen=[], sim_ang=[], sim_neu=[]) for n in NAMES}
for i, d in enumerate(test):
    x = d["x"].float()
    raw = sf.read(d["ang"], dtype="float32")[0]
    neu = sf.read(d["neu"], dtype="float32")[0]
    with torch.inference_mode():
        c = cv(x[None])
        ws = [raw, en(x[None]).squeeze().numpy(), ko(x[None]).squeeze().numpy(), en(c).squeeze().numpy(), ko(c).squeeze().numpy()]
    E = xvec([raw, neu] + ws[1:])
    for n, w, k in zip(NAMES, ws, range(5)):
        hf, cen = spec_stats(w)
        R[n]["hf"].append(hf); R[n]["cen"].append(cen)
        e = E[0] if k == 0 else E[k + 1]
        R[n]["sim_ang"].append(float(e @ E[0])); R[n]["sim_neu"].append(float(e @ E[1]))
    if i % 20 == 0:
        print(f"{i}/{len(test)}", flush=True)

base_hf = np.mean(R["원본 녹음"]["hf"])
print("\n[음질 객관 지표] ETRI 시험 화자 5명 분노 문장", len(test), "개")
print(f"{'':22s}{'고음역(4~8kHz) 비율':>18s}{'원본 대비':>10s}{'스펙트럼 중심':>14s}{'화자 유사도(원본)':>18s}{'화자 유사도(차분 녹음)':>22s}")
for n in NAMES:
    r = R[n]; hf = np.mean(r["hf"])
    print(f"{n:22s}{hf:>18.2%}{hf / base_hf:>10.0%}{np.mean(r['cen']):>12.0f}Hz{np.mean(r['sim_ang']):>18.3f}{np.mean(r['sim_neu']):>22.3f}")
neu_sim = np.mean(R["원본 녹음"]["sim_neu"])
print(f"\n참고: 같은 사람의 화난 녹음 ↔ 차분한 녹음 유사도 {neu_sim:.3f} (감정만 다를 때의 기준)")
