"""실시간 처리 속도 측정: 0.24초 조각 하나를 처리하는 데 걸리는 시간(CPU).

stream_ko.py와 같은 조각 처리 방식:
  WavLM-Large: 최근 1초 창 → 새 12프레임 / 변환 모델: 최근 44프레임(수용 영역 약 31 + 새 12)만 넣고 새 12프레임
  / 보코더: 새 12프레임 + 앞 문맥 8프레임
조각 처리 시간이 0.24초보다 짧아야 실시간을 따라간다. 사람이 느끼는 지연 ≈ 조각 길이 0.24초 + 처리 시간.

사용법: python models/evc/latency_ko.py <변환모델.pt> [스레드 수...]
"""
import os
import sys
import time

import numpy as np
import soundfile as sf
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from train import Converter  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
W, CH, HOP, CTX, CV_CTX = 16000, 3840, 320, 8, 32
knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
cv = Converter(); cv.load_state_dict(torch.load(sys.argv[1])); cv.eval()
d = torch.load(os.path.join(ROOT, "data/models/converter_ko/aligned_ko.pt"), mmap=True)["test"][0]
raw = sf.read(d["ang"], dtype="float32")[0]
xp = np.concatenate([np.zeros(W, np.float32), raw, np.zeros((-len(raw)) % CH, np.float32)])


def run():
    t_w, t_c, t_v, hist = [], [], [], torch.zeros(0, 1024)
    vhist = torch.zeros(0, 1024)
    with torch.inference_mode():
        for e in range(W, len(xp) + 1, CH):
            t0 = time.perf_counter()
            f = knn.get_features(torch.as_tensor(xp[e - W:e]))[-CH // HOP:]
            t1 = time.perf_counter()
            hist = torch.cat([hist, f])[-(CV_CTX + len(f)):]
            c = cv(hist[None])[0][-len(f):]
            t2 = time.perf_counter()
            vin = torch.cat([vhist, c])
            y = knn.hifigan(vin[None]).squeeze()[-len(c) * HOP:]
            vhist = vin[-CTX:]
            t3 = time.perf_counter()
            t_w.append(t1 - t0); t_c.append(t2 - t1); t_v.append(t3 - t2)
    return [np.array(t) for t in (t_w, t_c, t_v)]


for th in [int(a) for a in sys.argv[2:]] or [torch.get_num_threads()]:
    torch.set_num_threads(th)
    run()                                                  # 첫 실행(준비 동작)은 버린다
    tw, tc, tv = run()
    tot = tw + tc + tv
    print(f"스레드 {th:2d} | 조각 {len(tot)}개 | WavLM {tw.mean()*1000:5.0f}ms  변환 {tc.mean()*1000:4.0f}ms  보코더 {tv.mean()*1000:4.0f}ms"
          f" | 합계 평균 {tot.mean()*1000:5.0f}ms, 느린 5% {np.percentile(tot, 95)*1000:5.0f}ms"
          f" | 실시간 배율 {tot.mean()/0.24:.2f} ({'따라감' if np.percentile(tot, 95) < 0.24 else '못 따라감'})", flush=True)
