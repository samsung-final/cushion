"""한국어 변환 모델 추가 평가: 말의 내용이 남는지(음성 인식 글자 오류율), 분노가 '그 외'로 가는지 '불안·당황'으로 가는지.

ETRI 시험 화자 5명(26~30번, 변환·판별기 모두 학습에 안 씀)의 분노 문장 100개를
  원본 녹음 / 원본(보코더만 거침) / 변환(변환 모델 + 보코더)
세 가지로 만들어 비교한다. 음성 인식은 Whisper small(한국어 고정), 정답 문장은 ETRI 대본(.txt).

사용법: python evc/eval_ko.py <변환모델작업폴더(aligned_ko.pt, converter_ko.pt)>
"""
import os
import re
import sys
from collections import Counter

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF
from transformers import pipeline

sys.path.insert(0, os.path.dirname(__file__))
from judge import embed  # noqa: E402
from train import Converter  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("CUSHION_DATA", os.path.join(REPO, "data"))   # 데이터 폴더(저장소 밖에 두려면 환경 변수로 지정)
WORK = sys.argv[1]
NAMES = ["분노", "불안·당황", "그 외"]


def phone(x, sr):
    """판별기와 같은 전화 음질(8kHz·300~3400Hz·μ-law)."""
    x = torch.as_tensor(x, dtype=torch.float32)
    x = AF.resample(x, sr, 8000) if sr != 8000 else x
    x = AF.lowpass_biquad(AF.highpass_biquad(x, 8000, 300.0), 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    return AF.resample(AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256), 8000, 16000).numpy()


def norm(t):
    return re.sub(r"[^가-힣0-9]", "", t)


def cer(ref, hyp):
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return min(1.0, d[len(h)] / max(1, len(r)))   # Whisper가 짧은 말을 반복 출력(환각)하면 수십 배가 되므로 100%로 자른다


knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
wl = knn.wavlm
if os.environ.get("VOCODER"):            # 한국어로 미세 조정한 보코더(g_ko_best.pt)로 교체
    import json as _j
    HUB = os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"); sys.path.insert(0, HUB)
    from hifigan.models import Generator
    from hifigan.utils import AttrDict
    _g = Generator(AttrDict(_j.load(open(os.path.join(HUB, "hifigan/config_v1_wavlm.json")))))
    _g.load_state_dict(torch.load(os.environ["VOCODER"], map_location="cpu")["generator"]); _g.remove_weight_norm()
    knn.hifigan.load_state_dict(_g.state_dict()); knn.hifigan.eval()
    print("보코더 교체:", os.environ["VOCODER"], flush=True)
model = Converter(); model.load_state_dict(torch.load(os.path.join(WORK, "converter_ko.pt"))); model.eval()
J = torch.load(os.path.join(DATA, "models/judge3/judge3_full.pt"))["model2"]
lin = torch.nn.Linear(2048, 3); lin.load_state_dict(J["state"]); lin.eval()
KE = torch.load(os.path.join(DATA, "models/judge3/cache/kesdy.pt"))
asr = pipeline("automatic-speech-recognition", model="openai/whisper-small", device="cpu",
               generate_kwargs={"language": "korean", "task": "transcribe"})
test = torch.load(os.path.join(WORK, "aligned_ko.pt"))["test"]


def probs(wav, base):
    e = embed(wl, phone(wav, 16000))
    with torch.no_grad():
        return torch.softmax(lin((torch.cat([e, e - base]) - J["mu"]) / J["sd"]), -1).numpy()


rows = []
for i, d in enumerate(test):
    s = int(d["spk"][4:]); sent = re.search(r"_a_(\d+)\.wav", d["ang"]).group(1)
    base = torch.stack([e for sp, em, se, e in KE if sp == s and em == "neutral" and se != sent]).mean(0)
    ref = open(d["ang"][:-4] + ".txt", "rb").read().decode("cp949").strip()
    x = d["x"].float()
    if os.environ.get("PHONE_IN"):          # 실제 통화처럼 전화 음질(8kHz 대역) 음성을 변환 모델에 넣는다
        raw_in = phone(sf.read(d["ang"], dtype="float32")[0], 16000)
        x = knn.get_features(torch.tensor(raw_in, dtype=torch.float32)).clone()
    with torch.inference_mode():
        voc = knn.vocode(x[None]).squeeze().numpy()
        ALPHA = float(os.environ.get("ALPHA", 1.0))   # 변환 세기: 변화량의 ALPHA배만 적용(1.0 = 전부)
        cnv = knn.vocode(x[None] + ALPHA * (model(x[None]) - x[None])).squeeze().numpy()
    raw = raw_in if os.environ.get("PHONE_IN") else sf.read(d["ang"], dtype="float32")[0]
    row = dict(spk=s, ref=ref)
    for k, w in (("원본", raw), ("보코더", voc), ("변환", cnv)):
        row[k + "_txt"] = asr({"raw": w, "sampling_rate": 16000})["text"]
        row[k + "_cer"] = cer(ref, row[k + "_txt"])
        if k != "원본":
            row[k + "_p"] = probs(w, base)
    rows.append(row)
    if i % 10 == 0:
        print(f"{i}/{len(test)} 정답 '{ref}' | 변환 '{row['변환_txt']}'", flush=True)

import json
json.dump([{k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in r.items()} for r in rows], open(os.path.join(WORK, "eval_ko_rows_%s%s.json" % ("ko_vocoder" if os.environ.get("VOCODER") else "en_vocoder", "_phone" if os.environ.get("PHONE_IN") else "")), "w", encoding="utf-8"), ensure_ascii=False)
print("\n[내용 보존] 글자 오류율(CER, 낮을수록 좋음) — 대본 기준, ETRI 시험 화자 5명 분노 문장", len(rows), "개")
for k in ("원본", "보코더", "변환"):
    print(f"  {k:6s} 평균 {np.mean([r[k + '_cer'] for r in rows]):.1%}  | 오류율 10% 이하 문장 {np.mean([r[k + '_cer'] <= .1 for r in rows]):.0%}")
print("\n[판별기 3분류] 가장 높은 확률의 감정 비율")
for k in ("보코더", "변환"):
    c = Counter(NAMES[int(np.argmax(r[k + "_p"]))] for r in rows)
    m = np.mean([r[k + "_p"] for r in rows], 0)
    print(f"  {k:6s} " + " / ".join(f"{n} {c[n] / len(rows):.0%}" for n in NAMES) + "  | 평균 확률 " + " / ".join(f"{n} {v:.2f}" for n, v in zip(NAMES, m)))
print("\n[화자별] 변환 후 분노 판정 비율 / 변환 글자 오류율")
for s in sorted({r["spk"] for r in rows}):
    rs = [r for r in rows if r["spk"] == s]
    print(f"  ETRI {s}번: 분노 {np.mean([np.argmax(r['변환_p']) == 0 for r in rs]):.0%} / CER {np.mean([r['변환_cer'] for r in rs]):.1%}")
worst = sorted(rows, key=lambda r: r["변환_cer"] - r["보코더_cer"], reverse=True)[:5]
print("\n[변환으로 내용이 가장 많이 바뀐 문장]")
for r in worst:
    print(f"  {r['spk']}번 정답 '{r['ref']}'\n     보코더 '{r['보코더_txt']}'\n     변환   '{r['변환_txt']}'")
