"""엔진 전달용 숫자 재기(쿠션 엔진 모델 전달 규칙 3·4번): 서버와 같은 Call.push로 0.24초 조각 하나 처리 시간(평균·상위 5%)과 GPU 메모리 증가량.

python -I -X utf8 bench_engine.py --pt D:/cushion_repo/data/models/denoise/denoise-v3.pt [--n 1000] [--out bench_engine.json]
다른 학습·평가가 GPU·CPU를 쓰지 않을 때 재야 함(그러면 시간이 부풀려짐).
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import denoise_stream as ds  # noqa: E402


def run(dn, n, rng):
    call = dn.new_call()
    x = (0.05 * rng.standard_normal((n + 30, ds.CHUNK))).astype(np.float32)   # 계산량은 내용과 무관
    for i in range(30):                                                       # 예열(cuDNN 선택·메모리 확보)
        call.push(x[i])
    ts = []
    for i in range(30, n + 30):
        t0 = time.perf_counter()
        call.push(x[i])                                                       # numpy로 돌려받으므로 GPU도 끝까지 기다린 시간
        ts.append((time.perf_counter() - t0) * 1000)
    ts = np.array(ts)
    return dict(mean_ms=round(float(ts.mean()), 2), p95_ms=round(float(np.percentile(ts, 95)), 2), max_ms=round(float(ts.max()), 2), n=n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pt", required=True)
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--out")
    a = ap.parse_args()
    rng = np.random.default_rng(0)
    res = dict(pt=os.path.basename(a.pt), torch=torch.__version__, cpu_threads=torch.get_num_threads())
    if torch.cuda.is_available():
        torch.cuda.init()
        torch.zeros(1, device="cuda")                                         # 엔진은 이미 CUDA를 쓰므로 문맥 자체는 빼고 잼
        torch.cuda.synchronize()
        a0, r0 = torch.cuda.memory_allocated(), torch.cuda.memory_reserved()
        torch.cuda.reset_peak_memory_stats()
        dn = ds.Denoiser(path=a.pt, device="cuda")
        res["gpu_name"] = torch.cuda.get_device_name(0)
        res["gpu"] = run(dn, a.n, rng)
        res["gpu_mem"] = dict(weights_mb=round((torch.cuda.memory_allocated() - a0) / 2 ** 20, 1),
                              peak_mb=round((torch.cuda.max_memory_allocated() - a0) / 2 ** 20, 1),
                              reserved_mb=round((torch.cuda.memory_reserved() - r0) / 2 ** 20, 1))
        del dn
    dn = ds.Denoiser(path=a.pt, device="cpu")
    res["cpu"] = run(dn, min(a.n, 500), rng)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
