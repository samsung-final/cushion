"""VOC_CONV 보코더 학습용 중립 음성 모음: AI Hub 286 neu(.raw) + ETRI(kesdy18) 1~25번 화자 neutral. 26~30번(시험 화자)은 뺀다.

사용법: python models/evc/archive/vocoder_calm_data.py <출력 폴더>   → <출력>/aihub286/*.wav, <출력>/etri/*.wav (16kHz)
"""
import glob
import os
import re
import sys

import numpy as np
import soundfile as sf

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # 저장소 맨 위(data/가 있는 곳)
OUT = sys.argv[1]
os.makedirs(os.path.join(OUT, "aihub286"), exist_ok=True)
os.makedirs(os.path.join(OUT, "etri"), exist_ok=True)

raws = sorted(glob.glob(os.path.join(ROOT, "data/aihub_samples/286/neu/raw/*.raw")))
for p in raws:
    x = np.fromfile(p, dtype="<i2").astype(np.float32) / 32768.0
    sf.write(os.path.join(OUT, "aihub286", os.path.basename(p)[:-4] + ".wav"), x, 16000)

n = 0
for p in sorted(glob.glob(os.path.join(ROOT, "data/kesdy18/*/*/neutral/*.wav"))):
    spk = int(p.split("/")[-4])
    if spk > 25:
        continue
    x, sr = sf.read(p, dtype="float32")
    assert sr == 16000, (p, sr)
    sf.write(os.path.join(OUT, "etri", re.sub(r"\W", "_", os.path.relpath(p, os.path.join(ROOT, "data/kesdy18"))[:-4]) + ".wav"), x, 16000)
    n += 1
print(f"AI Hub 286 neu {len(raws)}개, ETRI 1~25번 neutral {n}개 → {OUT}")
