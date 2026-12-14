"""한국어 변환 모델을 적대적 학습으로 미세 조정한다: 평균처럼 뭉개진 출력(기계음의 원인)을 실제 목소리 특징 쪽으로.

배경(12/7): 기존 변환 모델은 DTW로 맞춘 목표(차분한 프레임 여러 개의 평균)를 L1로 맞혀서, 출력이 실제 목소리에 없는
뭉개진 특징이 된다. 어느 보코더로 소리 내도 기계음이 남았다.
방법: 판별기 D가 '실제 중립 녹음의 WavLM 특징(정렬·평균 없이 그대로)'과 '변환 결과'를 64프레임 조각 단위로 가려낸다.
     변환 모델 G의 손실 = L1(정렬 목표, 내용·감정 방향 유지) + ADV_W·적대 손실(LSGAN) + FM_W·특징 일치.
     G는 기존 converter_ko.pt에서 시작한다. GAN은 검증 L1로 고르면 안 되므로 epoch마다 저장하고 나중에 왕복 불일치·청취로 고른다.

환경 변수: ADV_W(기본 0.5), FM_W(기본 1.0, 0이면 끔), EPOCHS(기본 12), LR(기본 2e-4), CROP(기본 64), PHONE(전화 음질), INIT(시작점)
사용법: python models/evc/archive/train_ko_adv.py <작업폴더>
  → <작업폴더>/converter_adv_eNN.pt (epoch마다), train_adv.log는 표준 출력을 저장해 쓴다.
"""
import os
import random
import sys
import time

import numpy as np
import soundfile as sf
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]   # archive/ 와 위 evc/(train·judge·demo_web)
from train import Converter, batches, l1  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # 저장소 맨 위(data/가 있는 곳)
DATA = os.path.join(ROOT, "data")
WORK = sys.argv[1]
os.makedirs(WORK, exist_ok=True)
ADV_W, FM_W = float(os.environ.get("ADV_W", 0.5)), float(os.environ.get("FM_W", 1.0))
EPOCHS, LR, CROP = int(os.environ.get("EPOCHS", 12)), float(os.environ.get("LR", 2e-4)), int(os.environ.get("CROP", 64))
torch.manual_seed(0); random.seed(0)

# PHONE=1: 학습 쌍과 판별기의 '진짜'를 모두 전화 음질로(실제 사용 조건). INIT: 변환 모델 시작점.
PHONE = bool(os.environ.get("PHONE"))
INIT = os.environ.get("INIT", os.path.join(DATA, "models/converter_ko/converter_ko.pt"))
data = torch.load(os.path.join(DATA, "models/converter_ko/aligned_ko.pt"), mmap=True)
if PHONE:
    ph = torch.load(os.path.join(DATA, "models/converter_ko_phone/aligned_ko_phone.pt"), mmap=True)
    tr = [(d["x"], d["y"]) for d in ph["train"]]
else:
    tr = [(d["x"], d["y"]) for d in data["train"]]


def load(p):
    w = np.fromfile(p, dtype="<i2").astype(np.float32) / 32768.0 if p.endswith(".raw") else sf.read(p, dtype="float32")[0]
    if PHONE:
        from eval_ko_utils import phone
        w = phone(w, 16000)
    return w


# ---------------------------------------------------------------- 판별기의 '진짜': 실제 중립 녹음 특징(정렬·평균 없음)
real_path = os.path.join(WORK, "neu_feats_phone.pt" if PHONE else "neu_feats.pt")
if os.path.exists(real_path):
    real = torch.load(real_path)
else:
    knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    real, t0 = [], time.time()
    for i, p in enumerate(sorted({d["neu"] for d in data["train"]})):
        with torch.inference_mode():
            real.append(knn.get_features(torch.as_tensor(load(p), dtype=torch.float32)).clone().half())
        if i % 200 == 0:
            print(f"중립 특징 {i} {time.time() - t0:.0f}s", flush=True)
    torch.save(real, real_path)
    del knn
real = [r for r in real if len(r) > CROP]
print(f"학습 쌍 {len(tr)}개, 판별기 진짜 발화 {len(real)}개, ADV_W={ADV_W} FM_W={FM_W} LR={LR} PHONE={PHONE} INIT={INIT}", flush=True)


class Disc(nn.Module):
    """특징 조각(B, T, 1024) → 프레임별 진짜 점수(B, T'). 중간 층은 특징 일치 손실에 쓴다."""

    def __init__(self, dim=1024, h=256):
        super().__init__()
        self.layers = nn.ModuleList([nn.Conv1d(dim, h, 5, padding=2), nn.Conv1d(h, h, 5, padding=4, dilation=2),
                                     nn.Conv1d(h, h, 5, padding=8, dilation=4)])
        self.out = nn.Conv1d(h, 1, 3, padding=1)

    def forward(self, f):
        h, feats = f.transpose(1, 2), []
        for layer in self.layers:
            h = F.leaky_relu(layer(h), 0.2); feats.append(h)
        return self.out(h).squeeze(1), feats


def crops(f, mask, n):
    """배치(B, T, D)에서 유효 구간 안의 CROP 길이 조각을 n개 뽑는다(같은 위치를 쓰도록 위치도 돌려준다)."""
    lens = mask[:, :, 0].sum(1).long()
    idx = [b for b in range(len(f)) if lens[b] > CROP]
    pos = [(b, random.randint(0, int(lens[b]) - CROP)) for b in random.choices(idx, k=n)] if idx else []
    return pos


def take(f, pos):
    return torch.stack([f[b, s:s + CROP] for b, s in pos])


def real_crops(n):
    out = []
    for r in random.choices(real, k=n):
        s = random.randint(0, len(r) - CROP); out.append(r[s:s + CROP].float())
    return torch.stack(out)


G = Converter(); G.load_state_dict(torch.load(INIT))
D = Disc()
opt_g = torch.optim.AdamW(G.parameters(), LR, betas=(0.8, 0.99))
opt_d = torch.optim.AdamW(D.parameters(), LR, betas=(0.8, 0.99))

for epoch in range(1, EPOCHS + 1):
    t0, stats = time.time(), np.zeros(5)
    G.train(); D.train(); n = 0
    for x, y, m in batches(tr, 16, True):
        pred = G(x)
        pos = crops(pred, m, 16)
        if not pos:
            continue
        fake = take(pred, pos)
        # 판별기
        d_real, _ = D(real_crops(len(pos))); d_fake, _ = D(fake.detach())
        loss_d = ((d_real - 1) ** 2).mean() + (d_fake ** 2).mean()
        opt_d.zero_grad(); loss_d.backward(); opt_d.step()
        # 변환 모델
        d_fake, h_fake = D(fake)
        _, h_tgt = D(take(y, pos))                       # 같은 위치의 정렬 목표로 특징 일치(내용·감정 방향 유지)
        loss_rec = l1(pred, y, m)
        loss_adv = ((d_fake - 1) ** 2).mean()
        loss_fm = sum(F.l1_loss(a, b.detach()) for a, b in zip(h_fake, h_tgt))
        loss_g = loss_rec + ADV_W * loss_adv + FM_W * loss_fm
        opt_g.zero_grad(); loss_g.backward(); opt_g.step()
        stats += [loss_rec.item(), loss_adv.item(), loss_fm.item(), loss_d.item(), d_real.mean().item()]; n += 1
    torch.save(G.state_dict(), os.path.join(WORK, f"converter_adv_e{epoch:02d}.pt"))
    s = stats / max(n, 1)
    print(f"epoch {epoch:2d} L1 {s[0]:.4f} 적대 {s[1]:.3f} 특징일치 {s[2]:.3f} 판별기 {s[3]:.3f} (진짜 점수 {s[4]:.2f}) {time.time() - t0:.0f}s", flush=True)
print("끝.", WORK)
