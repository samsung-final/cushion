"""화난 WavLM 특징 -> 같은 배우·같은 문장의 차분한 특징으로 바꾸는 작은 인과(causal) 변환 모델을 학습한다.

사용법: python models/evc/train.py ~/data/cremad_feats models/evc/model.pt
- 배우 번호가 10의 배수인 9명은 학습에서 빼고 검증에만 쓴다.
- 길이가 다른 두 발화는 DTW로 프레임을 짝지어, 화난 쪽 시간축에 맞춘 정답 시퀀스를 만든다.
"""
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

SENTENCES = "IEO TIE IOM IWW TAI MTI IWL ITH DFA ITS TSI WSI".split()
torch.manual_seed(0)


def is_val(actor):
    return int(actor) % 10 == 0


def load_pairs(feat_dir):
    pairs = []
    for ang in sorted(feat_dir.glob("*_ANG_*.pt")):
        actor, sent = ang.stem.split("_")[:2]
        neu = feat_dir / f"{actor}_{sent}_NEU_XX.pt"
        if neu.exists():
            pairs.append((actor, sent, ang, neu))
    return pairs


def dtw_target(a, b):
    """a(Ta,D) 각 프레임에 대응하는 b 프레임들의 평균 -> (Ta,D). 거리는 코사인."""
    an, bn = F.normalize(a, dim=1), F.normalize(b, dim=1)
    cost = (1 - an @ bn.T).numpy()
    Ta, Tb = cost.shape
    acc = np.full((Ta + 1, Tb + 1), np.inf)
    acc[0, 0] = 0
    for i in range(1, Ta + 1):
        for j in range(1, Tb + 1):
            acc[i, j] = cost[i - 1, j - 1] + min(acc[i - 1, j], acc[i, j - 1], acc[i - 1, j - 1])
    i, j, path = Ta, Tb, []
    while i > 0 and j > 0:
        path.append((i - 1, j - 1))
        step = np.argmin([acc[i - 1, j - 1], acc[i - 1, j], acc[i, j - 1]])
        i, j = (i - 1, j - 1) if step == 0 else (i - 1, j) if step == 1 else (i, j - 1)
    target, count = torch.zeros_like(a), torch.zeros(Ta, 1)
    for ia, ib in path:
        target[ia] += b[ib]
        count[ia] += 1
    return target / count


class CausalConv(nn.Conv1d):
    def forward(self, x):
        return super().forward(F.pad(x, ((self.kernel_size[0] - 1) * self.dilation[0], 0)))


class Converter(nn.Module):
    """미래 프레임을 보지 않으므로 스트리밍으로 돌릴 수 있다. 입력에 변화량만 더한다."""

    def __init__(self, dim=1024, hidden=512, dilations=(1, 2, 4, 8)):
        super().__init__()
        self.inp = nn.Conv1d(dim, hidden, 1)
        self.blocks = nn.ModuleList(CausalConv(hidden, hidden, 3, dilation=d) for d in dilations)
        self.out = nn.Conv1d(hidden, dim, 1)
        nn.init.zeros_(self.out.weight)
        nn.init.zeros_(self.out.bias)  # 학습 시작 시점은 "변환 안 함"과 같다

    def forward(self, x):  # x: (B, T, D)
        h = self.inp(x.transpose(1, 2))
        for blk in self.blocks:
            h = h + F.gelu(blk(h))
        return x + self.out(h).transpose(1, 2)


def batches(items, size, shuffle):
    order = torch.randperm(len(items)).tolist() if shuffle else range(len(items))
    order = list(order)
    for k in range(0, len(order), size):
        chunk = [items[i] for i in order[k:k + size]]
        T = max(x.shape[0] for x, _ in chunk)
        x = torch.zeros(len(chunk), T, chunk[0][0].shape[1])
        y, mask = torch.zeros_like(x), torch.zeros(len(chunk), T, 1)
        for n, (a, t) in enumerate(chunk):
            x[n, :len(a)], y[n, :len(a)], mask[n, :len(a)] = a, t, 1
        yield x, y, mask


def l1(pred, y, mask):
    return ((pred - y).abs() * mask).sum() / (mask.sum() * y.shape[2])


def main():
    feat_dir, model_path = Path(sys.argv[1]).expanduser(), Path(sys.argv[2])
    cache = feat_dir / "aligned.pt"
    if cache.exists():
        data = torch.load(cache)
    else:
        data = {"train": [], "val": []}
        for actor, sent, ang, neu in load_pairs(feat_dir):
            a, b = torch.load(ang), torch.load(neu)
            data["val" if is_val(actor) else "train"].append((a, dtw_target(a, b)))
        torch.save(data, cache)
    print(f"pairs: train {len(data['train'])}, val {len(data['val'])}")

    def evaluate(model):
        with torch.no_grad():
            tot = n = 0
            for x, y, m in batches(data["val"], 32, False):
                tot += l1(model(x), y, m).item() * m.sum().item()
                n += m.sum().item()
        return tot / n

    model = Converter()
    print(f"params {sum(p.numel() for p in model.parameters()) / 1e6:.1f}M")
    print(f"val L1  identity(변환 안 함) {evaluate(model):.4f}")
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    best = float("inf")
    for epoch in range(1, 41):
        model.train()
        for x, y, m in batches(data["train"], 16, True):
            loss = l1(model(x), y, m)
            opt.zero_grad()
            loss.backward()
            opt.step()
        model.eval()
        v = evaluate(model)
        if v < best:
            best = v
            torch.save(model.state_dict(), model_path)
        print(f"epoch {epoch:2d}  train {loss.item():.4f}  val {v:.4f}{'  *' if v == best else ''}", flush=True)
    print(f"best val {best:.4f} -> {model_path}")


if __name__ == "__main__":
    main()
