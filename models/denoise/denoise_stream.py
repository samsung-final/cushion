"""잡음 제거 실시간 필터: 통화마다 상태를 가지고 0.24초 조각(16kHz 3,840샘플)을 넣으면 잡음을 줄인 같은 길이 조각을 돌려준다.

모델(DnNet): 미래를 보지 않는 CRN. STFT(32ms 창, 16ms 간격, 257칸) → 압축 스펙트럼(크기^0.3, 실수·허수 3채널)
  → 주파수를 줄이는 합성곱 4층(시간은 지난 1프레임만 봄) → GRU 2층(256) → 되돌리는 합성곱 4층(건너뛰기 연결)
  → 복소 마스크(크기 tanh로 1 이하) × 원래 스펙트럼 → 역 STFT. 파라미터 약 140만 개.
지연: 겹쳐 잇기 때문에 출력이 입력보다 256샘플(16ms) 늦다(조각 길이는 그대로). 계산 시간은 GPU·CPU 모두 조각당 몇 ms.
실시간(push)과 통째(enhance)는 같은 계산이다(첫 조각 앞은 0으로 채움).

사용:
    from denoise_stream import Denoiser
    dn = Denoiser(device="cuda")     # 서버 시작 때 한 번(이 폴더의 denoise-v3.pt, 다른 파일은 path=)
    call = dn.new_call()             # 통화마다 하나(상태: 지난 256샘플, 합성곱 1프레임, GRU 상태, 겹쳐 잇기 꼬리)
    y = call.push(chunk3840)         # 16kHz 모노 float32 3840샘플 → 잡음 줄인 3840샘플(16ms 늦음)
    y = dn.enhance(x)                # 파일 통째로(지연을 빼서 입력과 시각을 맞춤)
  atten_db: 잡음을 최대 몇 dB까지 줄일지(기본 None = 제한 없음). 예: Denoiser(atten_db=20)이면 원음을 10% 섞어
    잡음을 20dB까지만 줄임(말소리 손상이 걱정될 때).
엔진 연결(쿠션 엔진 모델 전달 규칙): Denoiser.HOP = 늦는 샘플 수(256 = 16ms), Denoiser.WEIGHTS = 기본 가중치 파일 이름(버전).
  환경 변수는 읽지 않는다(엔진 server.py가 DN_PT·DN_ATTEN을 읽어 path·atten_db로 넘김).
명령줄: python -I -X utf8 denoise_stream.py a.wav [b.wav ...] [--pt 가중치.pt] [--out 폴더] [--atten 20]  → <이름>_dn.wav
"""
import os
import sys

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

SR, CHUNK, NFFT, HOP = 16000, 3840, 512, 256
NF = NFFT // 2 + 1
HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW = torch.hann_window(NFFT, periodic=True).sqrt()     # 분석·합성 모두 sqrt-hann, 50% 겹침이면 합이 1


class CausalConv(nn.Module):
    """시간축은 과거 kt-1 프레임만 보는 2차원 합성곱. cache가 있으면 0 대신 지난 프레임을 앞에 붙인다(실시간)."""

    def __init__(self, cin, cout, kf, sf, kt=2):
        super().__init__()
        self.kt = kt
        self.conv = nn.Conv2d(cin, cout, (kt, kf), stride=(1, sf), padding=(0, kf // 2))
        self.bn, self.act = nn.BatchNorm2d(cout), nn.PReLU(cout)

    def forward(self, x, cache=None):                        # x [B, C, T, F]
        if cache is None:
            cache = x.new_zeros(x.shape[0], x.shape[1], self.kt - 1, x.shape[3])
        xx = torch.cat([cache, x], 2)
        return self.act(self.bn(self.conv(xx))), xx[:, :, -(self.kt - 1):]


class Up(nn.Module):
    def __init__(self, cin, cout, kf, last=False):
        super().__init__()
        self.conv = nn.ConvTranspose2d(cin, cout, (1, kf), stride=(1, 2), padding=(0, kf // 2))
        self.post = nn.Identity() if last else nn.Sequential(nn.BatchNorm2d(cout), nn.PReLU(cout))

    def forward(self, x):
        return self.post(self.conv(x))


class DnNet(nn.Module):
    """입력 X: 복소 스펙트럼 [B, T, 257]. 출력: 잡음 줄인 복소 스펙트럼 [B, T, 257]과 새 상태."""

    def __init__(self, ch=(16, 32, 32, 64), hidden=256):
        super().__init__()
        c1, c2, c3, c4 = ch
        self.enc = nn.ModuleList([CausalConv(3, c1, 5, 2), CausalConv(c1, c2, 3, 2), CausalConv(c2, c3, 3, 2), CausalConv(c3, c4, 3, 2)])
        self.fdim = c4 * 17                                     # 257 → 129 → 65 → 33 → 17
        self.inp = nn.Linear(self.fdim, hidden)
        self.gru = nn.GRU(hidden, hidden, 2, batch_first=True)
        self.outp = nn.Linear(hidden, self.fdim)
        self.dec = nn.ModuleList([Up(2 * c4, c3, 3), Up(2 * c3, c2, 3), Up(2 * c2, c1, 3), Up(2 * c1, 2, 5, last=True)])

    def forward(self, X, state=None):
        mag = X.abs().clamp_min(1e-8)
        c = mag ** 0.3
        h = torch.stack([c, X.real * c / mag, X.imag * c / mag], 1)   # [B, 3, T, F]
        caches = state["conv"] if state else [None] * 4
        skips, new_caches = [], []
        for layer, cc in zip(self.enc, caches):
            h, nc = layer(h, cc)
            skips.append(h); new_caches.append(nc)
        B, C, T, Fq = h.shape
        z = self.inp(h.permute(0, 2, 1, 3).reshape(B, T, C * Fq))
        z, hn = self.gru(z, state["gru"] if state else None)
        h = self.outp(z).reshape(B, T, C, Fq).permute(0, 2, 1, 3)
        for up, sk in zip(self.dec, reversed(skips)):
            h = up(torch.cat([h, sk], 1))
        h = h.float()                                           # 반정밀도 학습(autocast)에서도 마스크는 float32로
        m = torch.complex(h[:, 0], h[:, 1])                     # [B, T, F]
        ma = m.abs().clamp_min(1e-8)
        M = m * (torch.tanh(ma) / ma)
        return M * X, {"conv": new_caches, "gru": hn}


def stft(x):
    """x [B, N] → [B, T, 257]. 앞에 256샘플 0을 붙이고 center=False(실시간과 같은 프레임 경계).
    뒤에도 0을 붙여 마지막 샘플까지 겹쳐 잇기가 끝나게 함(istft가 길이 N을 그대로 돌려줌)."""
    x = F.pad(x, (HOP, HOP + (-x.shape[-1]) % HOP))
    return torch.stft(x, NFFT, HOP, window=WINDOW.to(x.device), center=False, return_complex=True).transpose(1, 2)


def ola(S, tail=None):
    """복소 스펙트럼 [B, T, 257] → 겹쳐 잇기 [B, T*256]과 아직 끝나지 않은 뒤 절반 [B, 256].
    sqrt-hann을 분석·합성에 한 번씩 쓰면 50% 겹침 합이 정확히 1이라 나누지 않는다."""
    fr = torch.fft.irfft(S, NFFT) * WINDOW.to(S.device)    # [B, T, 512]
    a, b = fr[..., :HOP], fr[..., HOP:]
    prev = torch.zeros_like(b[:, :1]) if tail is None else tail[:, None]
    y = a + torch.cat([prev, b[:, :-1]], 1)
    return y.reshape(S.shape[0], -1), b[:, -1]


def istft(S, n):
    """stft의 역. 출력 [B, n]은 입력과 같은 시각(앞에 붙인 256샘플을 떼어 냄)."""
    return ola(S)[0][:, HOP:HOP + n]


class Denoiser:
    SR, CHUNK, HOP = SR, CHUNK, HOP                         # 엔진이 읽는 상수: 16kHz, 조각 3840샘플, 출력이 늦는 샘플 수 256(16ms)
    WEIGHTS = "denoise-v3.pt"                               # 기본 가중치(이 폴더). 버전 = 파일 이름. run3 28,000걸음, sha256 d461c7ff…

    def __init__(self, path=None, device=None, atten_db=None):
        self.dev = device or ("cuda" if torch.cuda.is_available() else "cpu")
        path = path or os.path.join(HERE, self.WEIGHTS)
        if not os.path.exists(path):
            raise FileNotFoundError(f"잡음 제거 가중치가 없음: {path} (이 폴더에 {self.WEIGHTS}를 두거나 path=로 경로를 주세요)")
        self.version = os.path.splitext(os.path.basename(path))[0]
        st = torch.load(path, map_location="cpu", weights_only=True)
        self.net = DnNet(**st.get("cfg", {})).to(self.dev).eval()
        self.net.load_state_dict(st["model"])
        self.win = WINDOW.to(self.dev)
        self.mix = 0.0 if atten_db is None else 10 ** (-atten_db / 20)

    def new_call(self):
        return Call(self)

    @torch.inference_mode()
    def enhance(self, x):
        """넓은 대역 16kHz 음성 전체(1차원) → 같은 길이, 같은 시각의 잡음 줄인 음성(numpy float32)."""
        x = torch.as_tensor(np.asarray(x, np.float32), device=self.dev)[None]
        n = x.shape[1]
        X = stft(x)
        Y, _ = self.net(X)
        y = istft(Y, n)
        if self.mix:
            y = y + self.mix * (x - y)
        return y[0].cpu().numpy()


class Call:
    """통화 하나의 상태. push(3840샘플) → 3840샘플, 출력은 입력보다 256샘플(16ms) 늦다."""

    def __init__(self, d):
        self.d = d
        self.prev = torch.zeros(HOP, device=d.dev)          # 지난 조각 끝 256샘플(다음 첫 프레임의 앞 절반)
        self.tail = None                                    # 겹쳐 잇기에서 아직 끝나지 않은 뒤 절반
        self.state = None

    @torch.inference_mode()
    def push(self, chunk):
        c = torch.as_tensor(np.asarray(chunk, np.float32), device=self.d.dev).flatten()
        assert len(c) == CHUNK, f"조각은 16kHz 3840샘플이어야 함: {len(c)}"
        x = torch.cat([self.prev, c])                           # 4096 = 프레임 15개
        X = torch.stft(x[None], NFFT, HOP, window=self.d.win, center=False, return_complex=True).transpose(1, 2)
        Y, self.state = self.d.net(X, self.state)
        y, self.tail = ola(Y, self.tail)
        y = y[0]
        if self.d.mix:                                          # 출력과 같은 시각의 원음 = 지난 256샘플 + 이번 조각 앞부분
            y = y + self.d.mix * (x[:CHUNK] - y)
        self.prev = c[-HOP:]
        return y.cpu().numpy()


if __name__ == "__main__":
    import soundfile as sf
    import torchaudio.functional as AF
    args = sys.argv[1:]
    opt = {}
    for k in ("--out", "--atten", "--pt"):
        if k in args:
            i = args.index(k); opt[k] = args[i + 1]; del args[i:i + 2]
    dn = Denoiser(path=opt.get("--pt"), atten_db=float(opt["--atten"]) if "--atten" in opt else None)
    print(f"잡음 제거 {dn.version} ({dn.dev})")
    for p in args:
        x, sr = sf.read(p, dtype="float32", always_2d=True)
        x = x.mean(1)
        if sr != SR:
            x = AF.resample(torch.from_numpy(x), sr, SR).numpy()
        y = dn.enhance(x)
        out = os.path.join(opt.get("--out", os.path.dirname(os.path.abspath(p))), os.path.splitext(os.path.basename(p))[0] + "_dn.wav")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        sf.write(out, y, SR)
        print(f"{p} → {out}")
