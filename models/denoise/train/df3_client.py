"""팩 환경에서 DeepFilterNet3(비교용)를 부르는 쪽. 우리 Denoiser와 같은 enhance(x) 모양이라 evaluate.py·review.py에 그대로 넣을 수 있다.

    from df3_client import DF3
    d = DF3()                 # D:/cushion_denoise/df3env의 python으로 df3_server.py를 띄움(CPU)
    y = d.enhance(x)          # 16kHz 1차원 float32 → 같은 길이, 같은 시각

크기 맞춤(12/14 추가, norm_db=-26 기본): 클립마다 RMS를 -26dBFS로 맞춰 넣고 출력을 같은 배율로 되돌림(SI-SDR 등에는 영향 없음).
  공정성 점검(합성 시험 SNR 0·20dB 각 20개)에서 시각 어긋남은 0샘플, 16k→48k→16k 왕복은 SI-SDR 49.7dB로 문제가 없었지만,
  아주 조용한 입력(-42dBFS 근처)에서 DF3가 크게 흔들려(예: 한 클립 8.1 → 맞춘 뒤 27.5dB) 평균 SI-SDR이 1~1.5dB 낮게 나왔음.
  실제 통화는 자동 음량 조절을 거치므로 맞춰 넣는 것이 공정하다고 봄. 클립 전체 RMS를 쓰므로 실시간(앞만 보는) 처리와는 다름.
  norm_db=None이면 예전처럼 그대로 넣음.
"""
import os
import struct
import subprocess

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.environ.get("DF3_PY", "D:/cushion_denoise/df3env/Scripts/python.exe")


class DF3:
    name = "DeepFilterNet3"

    def __init__(self, threads=8, norm_db=-26.0):
        self.norm_db = norm_db
        self.p = subprocess.Popen([PY, "-I", os.path.join(HERE, "df3_server.py"), str(threads)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if self.p.stdout.read(2) != b"OK":
            raise RuntimeError("DeepFilterNet3 처리 프로세스가 뜨지 않음(df3env 확인)")

    def enhance(self, x):
        x = np.ascontiguousarray(np.asarray(x, np.float32).ravel())
        r = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
        g = 10 ** (self.norm_db / 20) / r if (self.norm_db is not None and r > 1e-7) else 1.0
        xi = (x * g).astype(np.float32)
        self.p.stdin.write(struct.pack("<I", len(xi))); self.p.stdin.write(xi.tobytes()); self.p.stdin.flush()
        n = struct.unpack("<I", self.p.stdout.read(4))[0]
        return np.frombuffer(self.p.stdout.read(4 * n), np.float32).copy() / g

    def batch(self, x):
        """torch [B, L] → torch [B, L] (같은 장치)"""
        return torch.from_numpy(np.stack([self.enhance(r) for r in x.detach().cpu().numpy()])).to(x.device)

    def close(self):
        if self.p.poll() is None:
            self.p.stdin.close(); self.p.wait(timeout=30)
