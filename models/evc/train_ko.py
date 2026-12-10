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
import torch.nn.functional as F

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

# 전화 음질 변형(PHONE_AUG=1): 같은 쌍을 입력·목표 모두 전화 음질로 바꿔 학습·검증에 더한다.
# 실제 통화 입력에 익숙해지게 하고, 목표도 전화 음질이라 '음질 복원'이 아니라 '감정만 바꾸기'를 배운다.
phone_data = {"train": [], "val": []}
if os.environ.get("PHONE_AUG"):
    pcache = os.path.join(os.environ.get("PHONE_CACHE_DIR", WORK), "aligned_ko_phone.pt")
    if os.path.exists(pcache):
        phone_data = torch.load(pcache)
    else:
        t0 = time.time()
        for sp in ("train", "val"):
            for i, d in enumerate(data[sp]):
                a, b = feats(phone(load(d["ang"]), 16000)), feats(phone(load(d["neu"]), 16000))
                phone_data[sp].append(dict(x=a.half(), y=dtw_target(a, b).half(), spk=d["spk"]))
                if i % 200 == 0:
                    print(f"전화 음질 특징 {sp} {i}/{len(data[sp])} {time.time() - t0:.0f}s", flush=True)
        torch.save(phone_data, pcache)
    print("전화 음질 쌍 수:", {k: len(v) for k, v in phone_data.items()}, flush=True)

# ---------------------------------------------------------------- 학습
items = lambda sp: [(d["x"], d["y"]) for d in data[sp] + phone_data.get(sp, [])]  # half로 보관, batches()가 배치마다 float로 복사
tr, va = items("train"), items("val")


# 발음 유지(CONTENT_W>0): 학습 입력 특징을 k-평균으로 묶은 '소리 단위'(K개)를 만들고,
# 변환 결과가 입력과 같은 소리 단위에 머물도록 교차 엔트로피를 더한다. WavLM 중간층의 군집은 주로 음소를 나타내므로
# 감정(높낮이·세기·음색)은 바꾸되 '무슨 소리인지'는 지키게 하는 조건이다. 0이면 기존 학습과 같다.
CW = float(os.environ.get("CONTENT_W", 0))
COS_T = 0.1   # 소리 단위 코사인 로짓의 온도(아래 unit_logits 설명 참고)
if CW:
    upath = os.path.join(WORK, "units.pt")
    if os.path.exists(upath):
        U = torch.load(upath)
    else:
        g = torch.Generator().manual_seed(0)
        X = torch.cat([d["x"].float() for d in data["train"]])
        X = X[torch.randperm(len(X), generator=g)[:100000]]
        C = X[torch.randperm(len(X), generator=g)[:200]].clone()
        for it in range(25):
            a = torch.cdist(X, C).argmin(1)
            for k in range(len(C)):
                if (a == k).any():
                    C[k] = X[a == k].mean(0)
        d2 = torch.cdist(X, C) ** 2
        U = dict(C=C, tau=float(d2.min(1).values.mean()))      # 로짓 크기를 맞추는 온도: 가장 가까운 단위까지 거리² 평균
        torch.save(U, upath)
    UC = F.normalize(U["C"], dim=-1)
    print(f"소리 단위 {len(UC)}개, 코사인 온도 {COS_T}, 발음 유지 가중치 {CW}", flush=True)


# 코사인 유사도로 소리 단위를 고른다. 거리 기반(-|f-c|²/τ)으로 하면 특징을 단위 반대편으로 멀리 밀수록
# 손실이 계속 줄어, 12/4 시험에서 출력 특징 크기가 입력의 약 5배(107 → 501)로 커지고 받아쓰기가 무너졌다(88% → 14%).
# 코사인은 크기와 무관해 '방향(무슨 소리인지)'만 지키고, 크기는 L1 손실이 맞춘다.
# 다만 코사인 방식도 12/5 시험에서 받아쓰기 56~71%로 기존 모델(78~80%)보다 나빠 채택하지 않았다(이슈 #7).
def unit_logits(f):
    return F.normalize(f, dim=-1) @ UC.T / COS_T


def content_loss(pred, x, mask):
    tgt = unit_logits(x).argmax(-1)
    ce = F.cross_entropy(unit_logits(pred).flatten(0, 1), tgt.flatten(), reduction="none")
    return (ce * mask.flatten()).sum() / mask.sum()


def loss_fn(pred, x, y, m):
    return l1(pred, y, m) + (CW * content_loss(pred, x, m) if CW else 0)


def evaluate(model):
    with torch.no_grad():
        tot = n = same = 0
        for x, y, m in batches(va, 16, False):
            pred = model(x)
            tot += loss_fn(pred, x, y, m).item() * m.sum().item(); n += m.sum().item()
            if CW:
                same += ((unit_logits(pred).argmax(-1) == unit_logits(x).argmax(-1)).float() * m[..., 0]).sum().item()
    if CW:
        print(f"  검증: 입력과 같은 소리 단위에 머문 프레임 {same / n:.1%}", flush=True)
    return tot / n


model_path = os.path.join(WORK, "converter_ko.pt")
model = Converter()
print(f"검증 L1 변환 안 함 {evaluate(model):.4f}", flush=True)
opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
best, bad = float("inf"), 0
for epoch in range(1, 31):
    model.train(); t0 = time.time()
    for x, y, m in batches(tr, 16, True):
        loss = loss_fn(model(x), x, y, m); opt.zero_grad(); loss.backward(); opt.step()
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
