"""DeepFilterNet3(비교용, MIT/Apache-2.0)를 따로 만든 Python 3.11 환경에서 돌리는 처리 프로세스. df3_client.py가 띄운다.

표준 입력: [4바이트 샘플 수][float32 16kHz 음성], 표준 출력: 같은 길이 잡음 제거 음성. 시작하면 b"OK" 두 바이트를 먼저 보냄.
16kHz → 48kHz로 올려 DeepFilterNet3에 넣고(pad=True: 모델 지연을 빼서 시각을 맞춤) 다시 16kHz로 내림. 잡음 줄이기 한도 없음.
환경: D:/cushion_denoise/df3env (Python 3.11.9, torch 2.1.2 CPU, deepfilternet 0.5.6. deepfilterlib에 3.12용 Windows 파일이 없어 3.11)
"""
import struct
import sys

import numpy as np
import torch
import torchaudio.functional as AF
from df.enhance import enhance, init_df

torch.set_num_threads(int(sys.argv[1]) if len(sys.argv) > 1 else 8)
model, st, _ = init_df(log_level="ERROR")
SR = st.sr()
out, inp = sys.stdout.buffer, sys.stdin.buffer
out.write(b"OK"); out.flush()
while True:
    h = inp.read(4)
    if len(h) < 4:
        break
    n = struct.unpack("<I", h)[0]
    x = torch.from_numpy(np.frombuffer(inp.read(4 * n), np.float32).copy())[None]
    y = AF.resample(enhance(model, st, AF.resample(x, 16000, SR), pad=True), SR, 16000)[0, :n]
    y = torch.nn.functional.pad(y, (0, n - len(y))).numpy().astype(np.float32)
    out.write(struct.pack("<I", n)); out.write(y.tobytes()); out.flush()
