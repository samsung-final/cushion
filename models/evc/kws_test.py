"""욕설 실시간 가림 1차 시험: 단어가 시작되고 0.2/0.3/0.5초만 듣고 욕설인지 알 수 있나.

데이터: AI Hub 연령대별 특징적 발화(은어·속어) 음성의 '일상' 단어 녹음 (data/full/은어속어, 목록.json)
  - 욕설·모욕어 18개 단어(단어당 약 75명) vs 일반 은어·속어 536개 단어(단어당 5개)
원칙
  - 모든 음성을 전화 음질(8kHz·300~3400Hz·μ-law)로 바꾼다.
  - 화자 단위로 학습 60% / 검증 20% / 시험 20%. 한 사람은 한 세트에만.
  - 실시간 조건: 단어 시작 0.5초 전부터 '시작 + N초'까지만 WavLM에 넣는다(뒤의 소리를 보지 않음).
  - 판정 기준은 검증 세트에서 '일반어를 욕설로 잘못 가리는 비율 ≤ 2%'로 고르고, 시험 세트는 한 번만 본다.
비교: (A) 본보기 비교 = 학습 녹음 중 가장 비슷한 5개와의 유사도, (B) 작은 분류기(로지스틱 회귀)

사용법: python evc/kws_test.py <작업폴더>
"""
import hashlib
import json
import os
import sys
import time
from collections import Counter, defaultdict

import numpy as np
import soundfile as sf
import torch
import torch.nn.functional as F
import torchaudio.functional as AF

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("CUSHION_DATA", os.path.join(REPO, "data"))   # 데이터 폴더(저장소 밖에 두려면 환경 변수로 지정)
D = os.path.join(DATA, "full/은어속어")
WORK = sys.argv[1]; os.makedirs(WORK, exist_ok=True)
SR, PRE = 16000, 0.5
WINS = [0.2, 0.3, 0.5, "전체"]
LAYERS = [6, 12]
torch.manual_seed(0)


def phone(x):
    x = torch.as_tensor(x, dtype=torch.float32)
    x = AF.lowpass_biquad(AF.highpass_biquad(AF.resample(x, SR, 8000), 8000, 300.0), 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    return AF.resample(AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256), 8000, SR)


def speech_span(x):
    """20ms 에너지로 말소리 시작·끝(초). 최대값보다 30dB 낮은 곳까지를 말소리로 본다."""
    n = int(0.02 * SR)
    r = np.sqrt((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(1)) + 1e-9
    on = np.where(20 * np.log10(r / r.max()) > -30)[0]
    return on[0] * 0.02, (on[-1] + 1) * 0.02


def split_of(spk):
    h = int(hashlib.md5(spk.encode()).hexdigest(), 16) % 10
    return "train" if h < 6 else ("val" if h < 8 else "test")


rows = json.load(open(os.path.join(D, "목록.json"), encoding="utf-8"))["rows"]
cache = os.path.join(WORK, "kws_feats.pt")
if os.path.exists(cache):
    F_ = torch.load(cache)
else:
    knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    wl = knn.wavlm.eval()
    F_ = []
    t0 = time.time()
    for i, r in enumerate(rows):
        x = sf.read(os.path.join(D, r["split"], r["file"]), dtype="float32")[0]
        on, off = speech_span(x)
        y = phone(x)
        s = max(0, int((on - PRE) * SR))
        feats = {}
        for w in WINS:
            e = int(off * SR) if w == "전체" else int((on + w) * SR)
            with torch.inference_mode():
                _, lr = wl.extract_features(y[s:e][None], output_layer=max(LAYERS), ret_layer_results=True)[0]
            k0 = int(round((on - s / SR) / 0.02))                      # 단어 시작 프레임
            for L in LAYERS:
                f = lr[L][0].transpose(0, 1)[0][k0:]                   # 단어 시작부터 그 시점까지의 프레임
                if len(f) == 0:
                    f = lr[L][0].transpose(0, 1)[0][-1:]
                feats[(w, L)] = torch.cat([f.mean(0), f[-3:].mean(0)]).half()   # 평균 + 마지막 60ms
        F_.append(dict(word=r["word"], prof=r["prof"], spk=r["spk"], feats=feats, dur=off - on))
        if i % 300 == 0:
            print(f"특징 {i}/{len(rows)} {time.time() - t0:.0f}s", flush=True)
    torch.save(F_, cache)

for r in F_:
    r["sp"] = split_of(r["spk"])
cnt = Counter((r["sp"], r["prof"]) for r in F_)
print("표본(세트, 욕설여부):", dict(cnt), "| 단어 길이 중앙값", f"{np.median([r['dur'] for r in F_]):.2f}초", flush=True)


def fit_lr(X, y, epochs=300):
    lin = torch.nn.Linear(X.shape[1], 1)
    opt = torch.optim.AdamW(lin.parameters(), lr=1e-2, weight_decay=1e-2)
    pw = torch.tensor([(y == 0).sum() / max(1, (y == 1).sum())])
    for _ in range(epochs):
        loss = F.binary_cross_entropy_with_logits(lin(X).squeeze(1), y.float(), pos_weight=pw)
        opt.zero_grad(); loss.backward(); opt.step()
    return lambda Z: torch.sigmoid(lin(Z).squeeze(1)).detach()


def knn_score(Xtr, ytr, Z, k=5):
    S = F.normalize(Z, dim=1) @ F.normalize(Xtr, dim=1).T
    pos = S[:, ytr == 1].topk(k, dim=1).values.mean(1)
    neg = S[:, ytr == 0].topk(k, dim=1).values.mean(1)
    return pos - neg


def pick_threshold(s, y, max_fp=0.02):
    neg = np.sort(s[y == 0].numpy())
    return neg[int(np.ceil(len(neg) * (1 - max_fp))) - 1] + 1e-6


results = {}
for w in WINS:
    for L in LAYERS:
        get = lambda sp: (torch.stack([r["feats"][(w, L)].float() for r in F_ if r["sp"] == sp]),
                          torch.tensor([int(r["prof"]) for r in F_ if r["sp"] == sp]))
        (Xtr, ytr), (Xva, yva), (Xte, yte) = get("train"), get("val"), get("test")
        mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-5
        Xtr, Xva, Xte = (Xtr - mu) / sd, (Xva - mu) / sd, (Xte - mu) / sd
        clf = fit_lr(Xtr, ytr)
        for name, score in (("A 본보기", lambda Z: knn_score(Xtr, ytr, Z)), ("B 분류기", clf)):
            th = pick_threshold(score(Xva), yva)
            st = score(Xte)
            hit = st >= th
            results[(w, L, name)] = dict(recall=float(hit[yte == 1].float().mean()), fp=float(hit[yte == 0].float().mean()),
                                         hit=hit, y=yte)

print("\n[시험 세트, 처음 보는 화자] 욕설 검출률 / 일반어 오가림률 (기준: 검증에서 오가림 ≤2%)")
print(f"{'듣는 길이':10s}" + "".join(f"{f'{n} {L}층':>18s}" for L in LAYERS for n in ("A 본보기", "B 분류기")))
for w in WINS:
    print(f"{(str(w) + '초') if w != '전체' else '단어 전체':10s}" + "".join(
        f"{results[(w, L, n)]['recall']:>10.0%} / {results[(w, L, n)]['fp']:<5.1%}" for L in LAYERS for n in ("A 본보기", "B 분류기")))

best = max(((w, L, n) for w in (0.2, 0.3) for L in LAYERS for n in ("A 본보기", "B 분류기")), key=lambda k: results[k]["recall"])
print(f"\n[0.3초 이내 최고 조합 {best[0]}초·{best[1]}층·{best[2]}] 단어별 검출률")
te = [r for r in F_ if r["sp"] == "test"]
hit = results[best]["hit"]
by = defaultdict(list)
for r, h in zip(te, hit.tolist()):
    by[r["word"]].append(h)
print("  욕설:", ", ".join(f"{w} {np.mean(v):.0%}" for w, v in sorted(by.items(), key=lambda kv: -np.mean(kv[1])) if any(r["prof"] and r["word"] == w for r in te)))
fp_words = sorted(((w, np.mean(v), len(v)) for w, v in by.items() if not any(r["prof"] and r["word"] == w for r in te) and np.mean(v) > 0), key=lambda t: -t[1])
print("  잘못 가린 일반어:", ", ".join(f"{w}({int(m * n)}/{n})" for w, m, n in fp_words[:20]))
