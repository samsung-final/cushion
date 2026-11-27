"""CREMA-D wav마다 WavLM 6번째 층 특징(kNN-VC 보코더가 받는 형식)을 뽑아 .pt로 저장한다.

사용법: python models/evc/extract.py ~/data/cremad ~/data/cremad_feats
"""
import sys
import time
from pathlib import Path

import torch

src, dst = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser()
dst.mkdir(parents=True, exist_ok=True)
knn_vc = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")

wavs = [p for p in sorted(src.glob("*.wav")) if p.stat().st_size > 0]
t0 = time.time()
for i, p in enumerate(wavs):
    out = dst / f"{p.stem}.pt"
    if out.exists():
        continue
    with torch.inference_mode():
        torch.save(knn_vc.get_features(str(p)).clone(), out)
    if i % 100 == 0:
        print(f"{i}/{len(wavs)}  {time.time() - t0:.0f}s", flush=True)
print(f"done {len(wavs)} files in {time.time() - t0:.0f}s")
