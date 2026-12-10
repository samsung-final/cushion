"""음높이를 직접 입력받는 kNN-VC 보코더(NSF-HiFiGAN 방식).

배경(12/8): 지금 보코더는 WavLM 특징 속에 섞인 음높이를 '짐작'해서 소리를 만든다. 변환된 특징이 실제 목소리와 조금만
달라도 음높이를 잘못 짐작해 튀고 기계음이 난다. 노래 목소리 변환(RVC·so-vits-svc)이 쓰는 방법처럼
음높이(F0)로 만든 사인파 신호를 보코더 각 단계에 더해 준다.

구조: 원래 Generator + (F0 → 여러 배음 사인파 + 무성음 잡음 → 1채널 원천 신호) → 업샘플 단계마다 크기를 맞춘 합성곱으로 더함.
새로 붙인 합성곱은 0으로 시작 → 학습 시작 시점에는 원래 보코더와 똑같이 동작한다(기존 가중치 그대로 이어받음).

실시간: 위상을 이어 가야 조각 경계에서 소리가 끊기지 않는다. forward(x, f0, phase0)는 첫 표본의 위상을 받고,
다음 조각에서 쓸 위상을 next_phase()로 계산할 수 있다.
"""
import math

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

SR, HOP = 16000, 320


def extract_f0(wav, n_frames=None, sr=SR):
    """pyworld DIO+StoneMask, 20ms 간격(WavLM 프레임과 같은 간격). 무성음은 0. 길이를 n_frames에 맞춘다."""
    import pyworld
    x = np.asarray(wav, dtype=np.float64)
    f0, t = pyworld.dio(x, sr, f0_floor=60.0, f0_ceil=500.0, frame_period=1000 * HOP / sr)
    f0 = pyworld.stonemask(x, f0, t, sr).astype(np.float32)
    if n_frames is not None:
        f0 = f0[:n_frames] if len(f0) >= n_frames else np.pad(f0, (0, n_frames - len(f0)), mode="edge")
    return torch.from_numpy(f0)


class SineSource(nn.Module):
    """F0(프레임) → 표본 단위 원천 신호. 배음 H개 사인파(유성) + 작은 잡음(무성)을 선형 결합."""

    def __init__(self, harmonics=8, amp=0.1, noise=0.003):
        super().__init__()
        self.h, self.amp, self.noise = harmonics, amp, noise
        self.merge = nn.Linear(harmonics, 1)

    def forward(self, f0, phase0=None):
        """f0: (B, T) Hz. phase0: (B,) 첫 표본의 기본 위상(라디안). 없으면 무작위(학습용)."""
        B = f0.shape[0]
        f = f0.repeat_interleave(HOP, dim=1)                                  # (B, T*HOP)
        voiced = (f > 0).float()
        inc = 2 * math.pi * f / SR
        if phase0 is None:
            phase0 = torch.rand(B, device=f0.device) * 2 * math.pi
        phase = torch.cumsum(inc, dim=1) - inc[:, :1] + phase0[:, None]       # 첫 표본 위상 = phase0
        k = torch.arange(1, self.h + 1, device=f0.device, dtype=f0.dtype)
        sines = torch.sin(phase[..., None] * k) * self.amp                     # (B, N, H)
        sines = sines * voiced[..., None] + torch.randn_like(sines) * self.noise
        return torch.tanh(self.merge(sines)).transpose(1, 2)                   # (B, 1, N)


def next_phase(f0, phase0):
    """조각 f0(B, T)를 다 쓰고 난 다음 표본의 위상."""
    return (phase0 + (2 * math.pi * f0 / SR).sum(1) * HOP) % (2 * math.pi)


def make_nsf_generator(Generator, h):
    """hifigan.models.Generator(h)를 받아 음높이 입력이 붙은 생성기를 만든다."""

    class NSFGenerator(Generator):
        def __init__(self, h):
            super().__init__(h)
            self.source = SineSource()
            self.noise_convs = nn.ModuleList()
            total = int(np.prod(h.upsample_rates))
            cum = 1
            for i, u in enumerate(h.upsample_rates):
                cum *= u
                stride = total // cum
                ch = h.upsample_initial_channel // (2 ** (i + 1))
                conv = nn.Conv1d(1, ch, stride * 2, stride, padding=stride // 2) if stride > 1 else nn.Conv1d(1, ch, 1)
                nn.init.zeros_(conv.weight); nn.init.zeros_(conv.bias)           # 시작 = 원래 보코더
                self.noise_convs.append(conv)

        def forward(self, x, f0=None, phase0=None):
            if f0 is None:
                f0 = torch.zeros(x.shape[0], x.shape[1], device=x.device)
            s = self.source(f0, phase0)
            x = self.lin_pre(x).permute(0, 2, 1)
            x = self.conv_pre(x)
            for i in range(self.num_upsamples):
                x = F.leaky_relu(x, 0.1)
                x = self.ups[i](x)
                n = self.noise_convs[i](s)
                x = x + n[..., : x.shape[-1]] if n.shape[-1] >= x.shape[-1] else x + F.pad(n, (0, x.shape[-1] - n.shape[-1]))
                xs = None
                for j in range(self.num_kernels):
                    r = self.resblocks[i * self.num_kernels + j](x)
                    xs = r if xs is None else xs + r
                x = xs / self.num_kernels
            x = F.leaky_relu(x)
            return torch.tanh(self.conv_post(x))

    return NSFGenerator(h)
