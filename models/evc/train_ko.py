"""한국어 감정 변환 모델(화남 → 차분) 학습·평가.

구조는 사전 검증과 같다: WavLM 6번째 층 특징 → 작은 인과 변환 모델(train.Converter) → kNN-VC HiFi-GAN 보코더.
쌍 데이터
- 감정 음성합성 데이터셋(성우 1명): 같은 문장 번호의 분노·중립 중 전사가 같은 것. 문장 번호 끝자리 0은 검증
- ETRI KESDy18(성우 30명): 같은 화자·같은 문장의 angry·neutral. 1~20번 학습, 21~25번 검증, 26~30번 시험(판별기와 같은 분할)
평가: 시험 화자의 화난 음성을 변환해, 확정 판별기(② 소리+기준선, 전화 음질)로 분노 확률을 잰다.
     비교는 같은 보코더를 거친 소리끼리 한다(원본 그대로 vs 변환).

사용법: python evc/train_ko.py <작업폴더> <청취샘플폴더>
"""
import glob
import os
import random
import re
import sys
import time

import numpy as np
import soundfile as sf
import torch

sys.path.insert(0, os.path.dirname(__file__))
from judge import embed  # noqa: E402
import torchaudio.functional as AF  # noqa: E402


def phone(x, sr):
    """판별기와 같은 전화 음질(8kHz·300~3400Hz·μ-law)로 바꾼다."""
    x = torch.as_tensor(x, dtype=torch.float32)
    x = AF.resample(x, sr, 8000) if sr != 8000 else x
    x = AF.lowpass_biquad(AF.highpass_biquad(x, 8000, 300.0), 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    return AF.resample(AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256), 8000, 16000).numpy()
from train import Converter, batches, dtw_target, l1  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("CUSHION_DATA", os.path.join(REPO, "data"))   # 데이터 폴더(저장소 밖에 두려면 환경 변수로 지정)
WORK, LISTEN = sys.argv[1], sys.argv[2]
os.makedirs(WORK, exist_ok=True)
torch.manual_seed(0)
knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")


def feats(x):
    with torch.inference_mode():
        return knn.get_features(torch.as_tensor(x, dtype=torch.float32)[None]).clone()


def read_raw(p):
    return np.fromfile(p, dtype="<i2").astype(np.float32) / 32768.0


# ---------------------------------------------------------------- 쌍 목록
def pairs_286():
    D = os.path.join(DATA, "aihub_samples/286")
    txt = lambda e, n: open(f"{D}/{e}/txt/acriil_{e}_{n:08d}.txt", "rb").read().decode("utf-8", "ignore").strip()
    nums = [n for n in random.Random(5).sample(range(1, 3001), 2000) if txt("ang", n) == txt("neu", n)]
    return [(f"{D}/ang/raw/acriil_ang_{n:08d}.raw", f"{D}/neu/raw/acriil_neu_{n:08d}.raw", "acriil",
             "val" if n % 10 == 0 else "train") for n in nums]


def pairs_kesdy():
    out, seen = [], set()
    for a in sorted(glob.glob(os.path.join(DATA, "kesdy18/*/*/angry/*.wav"))):
        spk, sent = a.split("/")[-4], re.search(r"_a_(\d+)\.wav", a).group(1)
        n = glob.glob(os.path.join(DATA, f"kesdy18/{spk}/*/neutral/*_n_{sent}.wav"))
        if n and (spk, sent) not in seen:
            seen.add((spk, sent)); s = int(spk)
            out.append((a, n[0], f"etri{s}", "train" if s <= 20 else ("val" if s <= 25 else "test")))
    return out


def load(p):
    return read_raw(p) if p.endswith(".raw") else sf.read(p, dtype="float32")[0]


# ---------------------------------------------------------------- 특징·정렬(캐시)
cache = os.path.join(WORK, "aligned_ko.pt")
if os.path.exists(cache):
    data = torch.load(cache)
else:
    data = {"train": [], "val": [], "test": []}
    allp = pairs_286() + pairs_kesdy()
    t0 = time.time()
    for i, (ap, np_, spk, sp) in enumerate(allp):
        a, b = feats(load(ap)), feats(load(np_))
        data[sp].append(dict(x=a.half(), y=dtw_target(a, b).half(), spk=spk, ang=ap, neu=np_))
        if i % 200 == 0:
            print(f"특징 {i}/{len(allp)} {time.time() - t0:.0f}s", flush=True)
    torch.save(data, cache)
print("쌍 수:", {k: len(v) for k, v in data.items()}, flush=True)

# ---------------------------------------------------------------- 학습
items = lambda sp: [(d["x"].float(), d["y"].float()) for d in data[sp]]
tr, va = items("train"), items("val")


def evaluate(model):
    with torch.no_grad():
        tot = n = 0
        for x, y, m in batches(va, 16, False):
            tot += l1(model(x), y, m).item() * m.sum().item(); n += m.sum().item()
    return tot / n


model_path = os.path.join(WORK, "converter_ko.pt")
model = Converter()
print(f"검증 L1 변환 안 함 {evaluate(model):.4f}", flush=True)
opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
best, bad = float("inf"), 0
for epoch in range(1, 31):
    model.train(); t0 = time.time()
    for x, y, m in batches(tr, 16, True):
        loss = l1(model(x), y, m); opt.zero_grad(); loss.backward(); opt.step()
    model.eval(); v = evaluate(model)
    if v < best:
        best, bad = v, 0; torch.save(model.state_dict(), model_path)
    else:
        bad += 1
    print(f"epoch {epoch:2d} train {loss.item():.4f} val {v:.4f}{' *' if bad == 0 else ''} ({time.time() - t0:.0f}s)", flush=True)
    if bad >= 5:
        break
model.load_state_dict(torch.load(model_path)); model.eval()

# ---------------------------------------------------------------- 평가: 확정 판별기(②)로 채점
J = torch.load(os.path.join(DATA, "models/judge3/judge3_full.pt"))["model2"]
lin = torch.nn.Linear(2048, 3); lin.load_state_dict(J["state"]); lin.eval()
wl = knn.wavlm
KE = torch.load(os.path.join(DATA, "models/judge3/cache/kesdy.pt"))       # (spk, emo, sent, 전화음질 임베딩)
E286 = torch.load(os.path.join(DATA, "models/judge3/cache/e286.pt"))      # {(emo, 번호): 전화음질 임베딩}


def anger_prob(wav, base):
    e = embed(wl, phone(wav, 16000))
    z = (torch.cat([e, e - base]) - J["mu"]) / J["sd"]
    with torch.no_grad():
        return float(torch.softmax(lin(z), -1)[0])


def vocode(f):
    with torch.inference_mode():
        return knn.vocode(f[None]).squeeze().numpy()


os.makedirs(LISTEN, exist_ok=True)
res = {"원본(보코더)": [], "변환": []}
rows = []
test = data["test"] + [d for d in data["val"] if d["spk"] == "acriil"][:60]
for i, d in enumerate(test):
    if d["spk"].startswith("etri"):
        s = int(d["spk"][4:]); sent = re.search(r"_a_(\d+)\.wav", d["ang"]).group(1)
        base = torch.stack([e for sp, em, se, e in KE if sp == s and em == "neutral" and se != sent]).mean(0)
    else:
        base = None
    x = d["x"].float()
    with torch.no_grad():
        c = model(x[None])[0]
    w0, w1 = vocode(x), vocode(c)
    if base is None:            # 감정 음성합성 화자: 기준선은 그 화자의 다른 문장 중립 녹음(판별기 캐시) 평균
        n_this = int(re.search(r"(\d{8})", d["neu"]).group(1))
        base = torch.stack([e for (em, n), e in E286.items() if em == "neu" and n != n_this]).mean(0)
    p0, p1 = anger_prob(w0, base), anger_prob(w1, base)
    res["원본(보코더)"].append(p0); res["변환"].append(p1); rows.append((d["spk"], p0, p1))
    if i < 6 or (d["spk"].startswith("etri") and i % 20 == 0):
        tag = f"{i:03d}_{d['spk']}"
        sf.write(f"{LISTEN}/{tag}_A_원본.wav", w0 / max(1e-6, np.abs(w0).max()) * 0.9, 16000)
        sf.write(f"{LISTEN}/{tag}_B_변환.wav", w1 / max(1e-6, np.abs(w1).max()) * 0.9, 16000)
a0, a1 = np.array(res["원본(보코더)"]), np.array(res["변환"])
for name, sel in [("ETRI 시험 화자 5명", [r[0].startswith("etri") for r in rows]), ("감정 음성합성(검증 문장)", [r[0] == "acriil" for r in rows])]:
    m = np.array(sel)
    print(f"[{name}] n={m.sum()}  분노 확률 평균 {a0[m].mean():.3f} → {a1[m].mean():.3f} | 분노 판정(≥0.5) {np.mean(a0[m] >= .5):.0%} → {np.mean(a1[m] >= .5):.0%} | 점수가 내려간 클립 {np.mean(a1[m] < a0[m]):.0%}", flush=True)
print("청취 샘플:", LISTEN)
