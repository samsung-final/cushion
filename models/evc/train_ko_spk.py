"""변환 모델을 고른 화자들의 쌍으로만 추가 학습(L1)한다.

배경(12/7): 학습 쌍의 95%가 여성 음역(acriil 213Hz, ETRI 1~15번)인데 시험 화자(ETRI 26~30번)는 모두 남성이라,
변환이 남성 목소리를 여성 쪽으로 끌고 갔다(청취: 5번 화자 '여자 목소리 같음', 변환을 거친 경우에만).
남성 학습 화자(ETRI 16~20번, 깨끗+전화 음질 200쌍)로 추가 학습하고, 남성 검증 화자(ETRI 21~24번)의 L1로 멈출 때를 고른다.

환경 변수: TRAIN_SPK(기본 etri16,etri17,etri18,etri19,etri20), VAL_SPK(기본 etri21,etri22,etri23,etri24),
         INIT(기본 converter_ko_phone), LR(기본 3e-4), EPOCHS(기본 40), PATIENCE(기본 6)
         TEAM: 조원 녹음 이름들(쉼표, 예 choi) — data/team_rec/<이름>/aligned.pt(team_align.py)를 학습에 더한다.
         TEAM_HOLD(기본 4): 조원마다 마지막 번호 문장 몇 개를 검증으로 뺀다(같은 사람의 처음 보는 문장).
         TEAM_REP(기본 3): 조원 쌍을 몇 번 반복해 넣을지(ETRI 남성 360쌍에 비해 수가 적어서).
         TEAM_VAL_ONLY: 학습에는 안 넣고 검증에만 쓸 조원 이름들(처음 듣는 목소리로 시험할 때).
사용법: python models/evc/train_ko_spk.py <작업폴더>   → <작업폴더>/converter_ko.pt (검증 L1 최저)
"""
import os
import sys
import time

import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from train import Converter, batches, l1  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
M = os.path.join(ROOT, "data", "models")
WORK = sys.argv[1]
os.makedirs(WORK, exist_ok=True)
TRAIN_SPK = os.environ.get("TRAIN_SPK", "etri16,etri17,etri18,etri19,etri20").split(",")
VAL_SPK = os.environ.get("VAL_SPK", "etri21,etri22,etri23,etri24").split(",")
INIT = os.environ.get("INIT", os.path.join(M, "converter_ko_phone/converter_ko.pt"))
LR, EPOCHS, PATIENCE = float(os.environ.get("LR", 3e-4)), int(os.environ.get("EPOCHS", 40)), int(os.environ.get("PATIENCE", 6))
torch.manual_seed(0)

clean = torch.load(os.path.join(M, "converter_ko/aligned_ko.pt"), mmap=True)
phone = torch.load(os.path.join(M, "converter_ko_phone/aligned_ko_phone.pt"), mmap=True)


def pick(spks):
    """시험 화자(test)는 절대 쓰지 않는다. train/val 어느 쪽에 있든 고른 화자의 쌍을 모은다."""
    return [(d["x"], d["y"]) for src in (clean, phone) for sp in ("train", "val") for d in src[sp] if d["spk"] in spks]


assert not set(TRAIN_SPK) & set(VAL_SPK), "학습·검증 화자가 겹침"
tr, va = pick(TRAIN_SPK), pick(VAL_SPK)
TEAM = [t for t in os.environ.get("TEAM", "").split(",") if t]
TEAM_VAL_ONLY = [t for t in os.environ.get("TEAM_VAL_ONLY", "").split(",") if t]
HOLD, REP = int(os.environ.get("TEAM_HOLD", 4)), int(os.environ.get("TEAM_REP", 3))
va_team = []
for name in TEAM + TEAM_VAL_ONLY:
    rows = torch.load(os.path.join(ROOT, "data/team_rec", name, "aligned.pt"))
    nums = sorted({r["num"] for r in rows})
    held = set(nums) if name in TEAM_VAL_ONLY else set(nums[-HOLD:]) if HOLD else set()
    va_team += [(r["x"], r["y"]) for r in rows if r["num"] in held]
    tr += [(r["x"], r["y"]) for r in rows if r["num"] not in held] * REP
    print(f"조원 {name}: 학습 {sum(r['num'] not in held for r in rows)}쌍 ×{REP}, 검증 {sum(r['num'] in held for r in rows)}쌍"
          f"(문장 {sorted(held)})", flush=True)
print(f"학습 {len(tr)}쌍({','.join(TRAIN_SPK + TEAM)}), 검증 {len(va)}쌍({','.join(VAL_SPK)}) + 조원 {len(va_team)}쌍, 시작점 {INIT}", flush=True)


def evaluate(m, data=None):
    data = va + va_team if data is None else data
    if not data:
        return float("nan")
    m.eval(); tot = n = 0
    with torch.no_grad():
        for x, y, mk in batches(data, 16, False):
            tot += l1(m(x), y, mk).item() * mk.sum().item(); n += mk.sum().item()
    return tot / n


def parts(m):
    return f"(ETRI {evaluate(m, va):.4f}, 조원 {evaluate(m, va_team):.4f})" if va_team else ""


model = Converter(); model.load_state_dict(torch.load(INIT))
ident = Converter()                                   # 출력층이 0이라 '변환 안 함'과 같다
print(f"검증 L1: 변환 안 함 {evaluate(ident):.4f} {parts(ident)}, 시작점 {evaluate(model):.4f} {parts(model)}", flush=True)
opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-4)
best, bad, path = evaluate(model), 0, os.path.join(WORK, "converter_ko.pt")
torch.save(model.state_dict(), path)
for epoch in range(1, EPOCHS + 1):
    model.train(); t0 = time.time()
    for x, y, mk in batches(tr, 16, True):
        loss = l1(model(x), y, mk); opt.zero_grad(); loss.backward(); opt.step()
    v = evaluate(model)
    if v < best:
        best, bad = v, 0; torch.save(model.state_dict(), path)
    else:
        bad += 1
    print(f"epoch {epoch:2d} train {loss.item():.4f} val {v:.4f} {parts(model)}{' *' if bad == 0 else ''} ({time.time() - t0:.0f}s)", flush=True)
    if bad >= PATIENCE:
        break
print(f"끝. 최저 검증 L1 {best:.4f} → {path}", flush=True)
