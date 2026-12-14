"""변환 모델을 처음부터 학습하되, 화자 집단별로 고르게 뽑는다(녹음 없이 성별 쏠림 줄이기).

배경(12/7): 학습 쌍의 81%가 여성 화자 acriil 한 명, ETRI 1~15번도 여성 음역이라 남성 목소리를 여성 쪽으로 끌고 갔다.
남성 쌍으로 덧대어 고친 converter_ko_male2가 나아졌으므로, 처음부터 집단 비율을 맞춰 학습해 본다.

집단: acriil / ETRI 여성(1~15번) / ETRI 남성(16~24번). 매 epoch에서 세 집단을 같은 확률로 복원 추출한다.
학습 데이터 범위는 converter_ko_male2와 같다(ETRI 21~24번 포함, 시험 화자 26~30번 제외).
검증: ETRI 25번(남성, 학습에 안 씀)의 L1으로 가장 좋은 epoch를 고른다. acriil 검증 L1도 함께 출력한다.

환경 변수: EPOCHS(기본 30), PER_EPOCH(epoch당 뽑는 쌍 수, 기본 3000), LR(기본 1e-3), PATIENCE(기본 6)
사용법: python models/evc/archive/train_ko_bal.py <작업폴더>   → <작업폴더>/converter_ko.pt
"""
import os
import sys
import time

import torch

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]   # archive/ 와 위 evc/(train·judge·demo_web)
from train import Converter, batches, l1  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # 저장소 맨 위(data/가 있는 곳)
M = os.path.join(ROOT, "data", "models")
WORK = sys.argv[1]
os.makedirs(WORK, exist_ok=True)
EPOCHS, PER_EPOCH = int(os.environ.get("EPOCHS", 30)), int(os.environ.get("PER_EPOCH", 3000))
LR, PATIENCE = float(os.environ.get("LR", 1e-3)), int(os.environ.get("PATIENCE", 6))
torch.manual_seed(0)

clean = torch.load(os.path.join(M, "converter_ko/aligned_ko.pt"), mmap=True)
phone = torch.load(os.path.join(M, "converter_ko_phone/aligned_ko_phone.pt"), mmap=True)
MALE_TRAIN = {f"etri{i}" for i in range(16, 25)}
VAL_SPK = {"etri25"}


def group(spk):
    if spk == "acriil":
        return 0
    return 2 if spk in MALE_TRAIN else 1


tr, grp = [], []
for src in (clean, phone):
    for sp in ("train", "val"):
        for d in src[sp]:
            if d["spk"] in VAL_SPK or (sp == "val" and d["spk"] not in MALE_TRAIN):
                continue                                  # 검증 화자, 그리고 acriil 검증 문장은 학습에서 뺀다
            tr.append((d["x"], d["y"])); grp.append(group(d["spk"]))
va = [(d["x"], d["y"]) for src in (clean, phone) for d in src["val"] if d["spk"] in VAL_SPK]
va_acr = [(d["x"], d["y"]) for src in (clean, phone) for d in src["val"] if d["spk"] == "acriil"]
grp = torch.tensor(grp)
cnt = torch.bincount(grp, minlength=3).float()
w = (1.0 / cnt)[grp]                                       # 집단마다 합이 같아지는 가중치
print(f"학습 {len(tr)}쌍 (acriil {int(cnt[0])}, ETRI 여성 {int(cnt[1])}, ETRI 남성 {int(cnt[2])}) → 집단별 1/3씩 뽑음 | "
      f"검증 ETRI25 {len(va)}쌍, acriil {len(va_acr)}쌍", flush=True)


def evaluate(m, data):
    m.eval(); tot = n = 0
    with torch.no_grad():
        for x, y, mk in batches(data, 16, False):
            tot += l1(m(x), y, mk).item() * mk.sum().item(); n += mk.sum().item()
    return tot / n


ref = Converter(); ref.load_state_dict(torch.load(os.path.join(M, "converter_ko_male2/converter_ko.pt")))
print(f"비교 기준 converter_ko_male2: 검증 L1 ETRI25 {evaluate(ref, va):.4f}, acriil {evaluate(ref, va_acr):.4f}", flush=True)
del ref

model = Converter()
opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-4)
best, bad, path = float("inf"), 0, os.path.join(WORK, "converter_ko.pt")
for epoch in range(1, EPOCHS + 1):
    model.train(); t0 = time.time()
    idx = torch.multinomial(w, PER_EPOCH, replacement=True).tolist()
    for x, y, mk in batches([tr[i] for i in idx], 16, False):
        loss = l1(model(x), y, mk); opt.zero_grad(); loss.backward(); opt.step()
    v, va2 = evaluate(model, va), evaluate(model, va_acr)
    if v < best:
        best, bad = v, 0; torch.save(model.state_dict(), path)
    else:
        bad += 1
    print(f"epoch {epoch:2d} train {loss.item():.4f} val ETRI25 {v:.4f}{' *' if bad == 0 else ''} acriil {va2:.4f} ({time.time() - t0:.0f}s)", flush=True)
    if bad >= PATIENCE:
        break
print(f"끝. 최저 검증 L1(ETRI25) {best:.4f} → {path}", flush=True)
