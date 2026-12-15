"""조각(0.24초) 하나 처리 시간: DeepFilterNet3(CPU, 따로 띄운 프로세스) vs 우리 모델(push, GPU·CPU).

DF3는 파이썬 패키지에 실시간(상태 이어 받기) 처리가 없어 조각마다 enhance를 새로 부른다(시간 재기용).
실제로 실시간으로 쓰려면 Rust로 된 libDF 실시간 처리 쪽을 붙여야 함.
실행: python -I -X utf8 df3_latency.py
"""
import os
import sys
import time

import numpy as np
import soundfile as sf
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import denoise_stream as ds  # noqa: E402
from df3_client import DF3  # noqa: E402

CH, N = 3840, 60
wav = os.path.join(HERE, "..", "..", "demo", "04_571_씨발.wav")
x, sr = sf.read(wav, dtype="float32")
assert sr == 16000
x = np.tile(x, CH * N // len(x) + 1)[:CH * N]
chunks = x.reshape(N, CH)


def stat(name, f):
    f(chunks[0])                                   # 준비 운동
    t = []
    for c in chunks:
        t0 = time.perf_counter(); f(c); t.append((time.perf_counter() - t0) * 1000)
    t = np.array(t)
    print(f"{name:34s} 중앙 {np.median(t):6.1f}ms  95% {np.percentile(t, 95):6.1f}ms  최대 {t.max():6.1f}ms", flush=True)


d = DF3(norm_db=None)
stat("DeepFilterNet3 CPU 8스레드", d.enhance)
d.close()
d = DF3(threads=2, norm_db=None)
stat("DeepFilterNet3 CPU 2스레드", d.enhance)
d.close()
for dev in ("cuda", "cpu"):
    dn = ds.Denoiser(device=dev).new_call()
    stat(f"우리 모델(run1) {dev}", dn.push)
    if dev == "cuda":
        torch.cuda.synchronize()
