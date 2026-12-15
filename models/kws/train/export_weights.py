"""확정 필터(v4 묶음 + CTC run3)를 파일 하나 kws-v12.1.pt로 모은다. 사용법: python export_weights.py <kws_filter_v4 폴더> <출력.pt>"""
import json
import os
import sys

import numpy as np
import torch

sys.path.insert(0, sys.argv[1])
import kws_stream as old  # noqa: E402

f = old.KwsFilter(rate=10, device="cpu")          # 씨불 빼기·협박 낱말 더하기까지 끝난 상태를 그대로 옮긴다
ref, st = np.load(old.REF_NPZ), torch.load(old.V12_PT, weights_only=False, map_location="cpu")
cfg = json.load(open(os.path.join(old.CTC_DIR, "model", "config.json"), encoding="utf-8"))
c, T = f.ctc, torch.as_tensor
torch.save(dict(
    version="kws-v12.1", w=float(f.w), threat_th=float(f.threat_th),
    th={int(r): float(t) for r, t in zip(ref["th_rates"], ref["th"])}, A=[T(a) for a in f.A], B=T(f.B),
    mlps=[st["models"][k] for k in old.SEEDS], mu=st["mu"].cpu(), sd=st["sd"].cpu(),
    ctc=dict(config=cfg, model={k: v.cpu().clone() for k, v in c.model.state_dict().items()}, blank=int(c.blank), delim=int(c.delim),
             M=c.M, ext=c.ext, skip=c.skip, last=c.last, ntok=c.ntok, kc=T(c.kc), thr=T(c.thr), cats=T(f.cats), tcats=T(f.tcats), tkid=T(f.tkid)),
), sys.argv[2])
print(f"{sys.argv[2]}: {os.path.getsize(sys.argv[2]) / 1e6:.0f}MB")
