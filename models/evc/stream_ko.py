"""0.24초 조각 단위 변환 시험: 실시간처럼 조각을 이어 붙여도 문장 통째 처리와 같은 결과가 나오는가.

실시간 처리 흉내
  - WavLM: 조각이 들어올 때마다 '최근 1초' 창만 넣고(뒤의 소리를 보지 않음) 새로 생긴 12프레임(0.24초)만 쓴다
  - 변환 모델: 원래 미래를 보지 않는 구조라 그대로
  - 보코더: 새 12프레임 + 앞 8프레임 문맥만 넣고, 새 구간 소리만 잘라 이어 붙인다(미래 프레임 없음)
비교(같은 보코더끼리): 문장 통째 처리 vs 조각 처리
  - 글자 오류율(Whisper small, 대본 기준, 문장당 최대 100%) / 판별기 ② 분노 확률
  - 이음새 튐: 조각 경계에서의 샘플 변화량 ÷ 전체 평균 변화량 (1에 가까울수록 이음새가 매끄러움)

사용법: python evc/stream_ko.py <변환모델작업폴더> <한국어보코더 g_ko_best.pt> <청취샘플폴더>
"""
import json
import os
import re
import sys

import numpy as np
import soundfile as sf
import torch
from transformers import pipeline

sys.path.insert(0, os.path.dirname(__file__))
from eval_ko_utils import cer, phone  # noqa: E402
from judge import embed  # noqa: E402
from train import Converter  # noqa: E402

WORK, VOC, LISTEN = sys.argv[1], sys.argv[2], sys.argv[3]
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("CUSHION_DATA", os.path.join(REPO, "data"))   # 데이터 폴더(저장소 밖에 두려면 환경 변수로 지정)
W, CH, CTX, HOP = 16000, 3840, 8, 320          # 창 1초, 조각 0.24초(12프레임), 보코더 앞 문맥 8프레임
knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
HUB = os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"); sys.path.insert(0, HUB)
from hifigan.models import Generator  # noqa: E402
from hifigan.utils import AttrDict  # noqa: E402

ko = Generator(AttrDict(json.load(open(os.path.join(HUB, "hifigan/config_v1_wavlm.json")))))
ko.load_state_dict(torch.load(VOC, map_location="cpu")["generator"]); ko.remove_weight_norm(); ko.eval()
VOCS = {"영어 보코더": knn.hifigan, "한국어 보코더": ko}
cv = Converter(); cv.load_state_dict(torch.load(os.path.join(WORK, "converter_ko.pt"))); cv.eval()
wl = knn.wavlm
J = torch.load(os.path.join(DATA, "models/judge3/judge3_full.pt"))["model2"]
lin = torch.nn.Linear(2048, 3); lin.load_state_dict(J["state"]); lin.eval()
KE = torch.load(os.path.join(DATA, "models/judge3/cache/kesdy.pt"))
asr = pipeline("automatic-speech-recognition", model="openai/whisper-small", device="cpu",
               generate_kwargs={"language": "korean", "task": "transcribe"})
test = torch.load(os.path.join(WORK, "aligned_ko.pt"))["test"]
test = test[: int(os.environ.get("LIMIT", len(test)))]     # 빠른 점검용
os.makedirs(LISTEN, exist_ok=True)


def feats(x):
    with torch.inference_mode():
        return knn.get_features(torch.as_tensor(x, dtype=torch.float32)).clone()


def stream_feats(xp):
    """xp: 앞에 1초 무음을 붙인 음성. 조각마다 최근 1초 창으로 WavLM을 돌려 새 프레임만 모은다."""
    out, nxt = [], 0
    for e in range(W, len(xp) + 1, CH):
        f = feats(xp[e - W:e]); g0 = (e - W) // HOP
        take = f[nxt - g0:] if nxt >= g0 else f
        out.append(take); nxt = g0 + len(f)
    return torch.cat(out)


def stream_vocode(voc, c):
    out = []
    with torch.inference_mode():
        for k0 in range(0, len(c), CH // HOP):
            k1 = min(len(c), k0 + CH // HOP); s = max(0, k0 - CTX)
            y = voc(c[s:k1][None]).squeeze().numpy()
            out.append(y[-(k1 - k0) * HOP:])
    return np.concatenate(out)


def anger(w, base):
    e = embed(wl, phone(w, 16000))
    with torch.no_grad():
        return float(torch.softmax(lin((torch.cat([e, e - base]) - J["mu"]) / J["sd"]), -1)[0])


def seam(w):
    """앞 무음(1초)을 잘라낸 뒤의 조각 경계 위치: 3840의 배수 - 16000."""
    d = np.abs(np.diff(w)); b = np.arange((-W) % CH, len(d), CH)
    return float(d[b].mean() / (d.mean() + 1e-9)) if len(b) else float("nan")


R = {f"{v} {m}": dict(cer=[], ang=[], seam=[]) for v in VOCS for m in ("통째", "조각")}
for i, d in enumerate(test):
    s = int(d["spk"][4:]); sent = re.search(r"_a_(\d+)\.wav", d["ang"]).group(1)
    base = torch.stack([e for sp, em, se, e in KE if sp == s and em == "neutral" and se != sent]).mean(0)
    ref = open(d["ang"][:-4] + ".txt", "rb").read().decode("cp949").strip()
    raw = sf.read(d["ang"], dtype="float32")[0]
    pad = (-len(raw)) % CH
    xp = np.concatenate([np.zeros(W, np.float32), raw, np.zeros(pad, np.float32)])
    f_off, f_str = feats(xp), stream_feats(xp)
    n = min(len(f_off), len(f_str))
    with torch.inference_mode():
        c_off, c_str = cv(f_off[None])[0][:n], cv(f_str[None])[0][:n]
    for vn, voc in VOCS.items():
        with torch.inference_mode():
            y_off = voc(c_off[None]).squeeze().numpy()
        y_str = stream_vocode(voc, c_str)
        for m, y in (("통째", y_off), ("조각", y_str)):
            y = y[W:W + len(raw)]                           # 앞에 붙인 무음 제거
            r = R[f"{vn} {m}"]
            r["cer"].append(cer(ref, asr({"raw": y, "sampling_rate": 16000})["text"]))
            r["ang"].append(anger(y, base)); r["seam"].append(seam(y))
            if i in (0, 45, 85):
                sf.write(f"{LISTEN}/{i:03d}_{d['spk']}_{vn.replace(' ', '')}_{m}.wav", y / max(1e-6, np.abs(y).max()) * 0.9, 16000)
    if i % 10 == 0:
        print(f"{i}/{len(test)}", flush=True)

print("\n[조각 단위 변환] ETRI 시험 화자 5명 분노 문장", len(test), "개 (조각 0.24초, WavLM 창 1초, 보코더 앞 문맥 8프레임)")
print(f"{'':16s}{'글자 오류율':>10s}{'오류율 10% 이하':>16s}{'분노 확률':>10s}{'이음새 튐':>10s}")
for k, r in R.items():
    print(f"{k:16s}{np.mean(r['cer']):>10.1%}{np.mean(np.array(r['cer']) <= .1):>16.0%}{np.mean(r['ang']):>10.2f}{np.nanmean(r['seam']):>10.2f}")
print("청취 샘플:", LISTEN)
