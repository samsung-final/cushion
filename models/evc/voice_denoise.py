"""목표 목소리 재료의 배경 잡음을 지우고 재료(pool.pt)를 다시 만든다.

12/9: 녹음 잡음이 큰 재료(최현서·차희성, 말 없는 구간 -51~-54dB)는 변환 결과에 기계음이 더 섞였다.
      잡음 제거(noisereduce, 정상 잡음 가정, 90% 감쇠) 후 다시 만든 재료로 PC 패키지를 만들었다.
입력: data/team_rec/<이름>_voice/wav16/*.wav  → 출력: <이름>_voice/nr_all/*.wav, pool_전체잡음제거.pt, pool.pt(덮어씀)
      처음 덮어쓸 때 원래 pool.pt를 pool_직전.pt로 남긴다.
필요: pip install noisereduce

사용법: python models/evc/voice_denoise.py <이름> [<이름> ...]   예) choi cha
"""
import glob
import os
import shutil
import sys

import noisereduce as nr
import numpy as np
import soundfile as sf
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys_argv, sys.argv = sys.argv[1:], sys.argv[:1]      # demo_web이 sys.argv를 포트로 읽으므로 비워 둔다
import demo_web as dw  # noqa: E402


def floor_db(x):
    """말 없는 구간의 크기: 0.02초 칸 에너지의 하위 5%."""
    return 10 * np.log10(np.percentile([np.mean(x[i:i + 320] ** 2) for i in range(0, len(x) - 320, 320)], 5) + 1e-12)


for who in sys_argv:
    D = os.path.join(dw.ROOT, f"data/team_rec/{who}_voice"); os.makedirs(f"{D}/nr_all", exist_ok=True)
    feats, fl = [], []
    with torch.inference_mode():
        for p in sorted(glob.glob(f"{D}/wav16/*.wav")):
            x = sf.read(p, dtype="float32")[0]
            y = nr.reduce_noise(y=x, sr=16000, stationary=True, prop_decrease=0.9).astype(np.float32)
            sf.write(f"{D}/nr_all/{os.path.basename(p)}", y, 16000); fl.append((floor_db(x), floor_db(y)))
            feats += [dw.knn.get_features(torch.as_tensor(y[i:i + 30 * 16000])).clone()
                      for i in range(0, len(y), 30 * 16000) if len(y) - i >= 8000]
    pool = torch.cat(feats); torch.save(pool, f"{D}/pool_전체잡음제거.pt")
    if os.path.exists(f"{D}/pool.pt") and not os.path.exists(f"{D}/pool_직전.pt"):
        shutil.copy(f"{D}/pool.pt", f"{D}/pool_직전.pt")
    shutil.copy(f"{D}/pool_전체잡음제거.pt", f"{D}/pool.pt")
    a = np.array(fl)
    print(f"{who}: 파일 {len(fl)}개, 말 없는 구간 평균 {a[:, 0].mean():.1f} → {a[:, 1].mean():.1f}dB, 재료 {len(pool) / 50 / 60:.1f}분", flush=True)
