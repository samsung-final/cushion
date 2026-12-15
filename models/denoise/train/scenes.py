"""상황 라이브러리(run3, 12/14): 고객이 있을 법한 잡음 종류 × 통화 경로(기기·코덱·잔향)를 고르게 뽑아 섞는다.

왜: run1·run2는 생활 잡음(DEMAND·MS-SNSD)과 색 잡음·웅성거림·전원 험, 전화 대역만 봤다. 상담 전화의 고객은
공장·현장, 길거리·차 안, TV 앞, 스피커폰, 블루투스, 끊기는 통화 등 훨씬 다양하다. 실제 녹음이 없는 것은 합성하고,
가진 실제 잡음은 속도·음색·뒤집기로 불려(부트스트랩) 쓴다. 종류마다 뽑는 비율은 weights로 바꿀 수 있어서
학습 중 약한 칸을 더 자주 뽑는다(train.py --scenes, 리밸런싱).

잡음 종류(CATS)                       통화 경로(CHANS, 말소리와 잡음이 같이 지나감)
  0 생활(실제 잡음, 부트스트랩)          0 그대로(넓은 대역 마이크)
  1 웅성거림(3~12명, 잔향)               1 전화 좁은 대역(200~350 ~ 3300~3800Hz, 8kHz, 절반 μ/A-law)
  2 옆 사람 말소리(1~2명, 말소리보다 작게) 2 잔향(스피커폰·큰 방·현장, RT60 0.2~1.2초)
  3 기계·공장(엔진·모터·연마·드릴·두드림) 3 코덱 손상·패킷 손실(스펙트럼 거칠게, 20ms 조각 빠짐)
  4 경보·신호음(사이렌·삐삐·벨·후진음)    4 블루투스·싼 마이크(8/16kHz, 음색 비틀림, 살짝 포화, 기기 잡음)
  5 바람·교통(돌풍, 지나가는 차, 비)      5 과부하·자동 음량(소리 찢어짐, 음량 출렁임)
  6 음악·TV(화음·박자·베이스)
  7 충격음(문·물건 떨어짐·쇠 부딪힘)
  8 색 잡음·전원 험
정답(깨끗한 소리): 말소리가 같은 경로를 지나간 것. 단 잔향은 직접음+50ms까지만(긴 울림은 지우게), 코덱 손상·찢어짐은 빼고
  (거칠어진 것은 되돌리게), 패킷 손실로 빠진 조각은 정답에서도 0(없는 말을 지어내지 않게), 자동 음량은 정답에도 같이.
할 수 없는 것: 옆 사람 말소리가 고객보다 크면 누가 고객인지 모른다 → 이 종류는 SNR 3dB 이상만.
실제 녹음(run4, bank.ext = ExtBank, prepare_ext.py·prepare_fsd50k.py): 종류마다 실제 녹음이 있으면 그 종류의 절반을 실제 녹음으로
  (생활: MUSAN 잡음·점 잡음·방 전체 잡음·FSD50K 생활 / 음악·TV: MUSAN 음악·FSD50K 음악 / 웅성거림: FSD50K 군중 /
   기계·공장·경보·바람·교통·충격음: FSD50K 같은 종류), 잔향의 절반을 실제·모의 방 울림(RIRS_NOISES)으로 바꾼다.
  검증·시험 세트는 ext 없이 만들어 run끼리 비교됨.
"""
import math
import os

import numpy as np
import torch
import torch.nn.functional as F

SR = 16000
CATS = ["생활", "웅성거림", "옆 사람 말소리", "기계·공장", "경보·신호음", "바람·교통", "음악·TV", "충격음", "색 잡음·험"]
CHANS = ["그대로", "전화 좁은 대역", "잔향", "코덱·패킷 손실", "블루투스·싼 마이크", "과부하·자동 음량"]


def rms(x):
    return x.pow(2).mean(-1).add(1e-12).sqrt()


def active_rms(s):
    """말소리 구간 RMS(train.py와 같음): 20ms 프레임 중 가장 큰 것보다 40dB 이내만."""
    fr = s[:, :s.shape[1] // 320 * 320].reshape(s.shape[0], -1, 320).pow(2).mean(2)
    act = fr >= fr.max(1, keepdim=True).values * 1e-4
    return ((fr * act).sum(1) / act.sum(1).clamp_min(1)).add(1e-12).sqrt()


def unit(x):
    x = x - x.mean(-1, keepdim=True)
    return x / rms(x)[:, None]


class R:
    """배치 하나 동안 쓰는 난수 도우미(모두 같은 Generator)."""

    def __init__(self, g, B, dev):
        self.g, self.B, self.dev = g, B, dev

    def u(self, *shape):
        return torch.rand(*(shape or (self.B,)), generator=self.g, device=self.dev)

    def n(self, *shape):
        return torch.randn(*(shape or (self.B,)), generator=self.g, device=self.dev)

    def rng(self, a, b, *shape):
        return a + (b - a) * self.u(*shape)


def tvec(L, dev):
    return torch.arange(L, device=dev, dtype=torch.float32) / SR


def smooth_env(r, B, L, rate_hz, depth):
    """천천히 출렁이는 양수 포락선 [B, L]: 무작위 값을 rate_hz 간격으로 찍고 선형 보간."""
    k = max(2, int(L / SR * rate_hz) + 2)
    pts = r.n(B, 1, k)
    env = F.interpolate(pts, size=L, mode="linear", align_corners=True)[:, 0]
    return torch.exp(depth[:, None] * env)


def fftconv(x, h):
    """x [B, L], h [B, K] → [B, L] (앞부분만)."""
    L, K = x.shape[1], h.shape[1]
    n = 1 << (L + K - 1).bit_length()
    return torch.fft.irfft(torch.fft.rfft(x, n) * torch.fft.rfft(h, n), n)[:, :L]


def bandpass(x, lo, hi):
    """주파수 영역에서 부드럽게 자름. lo, hi [B] Hz(0이면 안 자름)."""
    X = torch.fft.rfft(x)
    f = torch.linspace(0, SR / 2, X.shape[1], device=x.device)[None]
    m = torch.ones_like(f).expand(x.shape[0], -1)
    m = m * torch.where(hi[:, None] > 0, torch.sigmoid((hi[:, None] - f) / (hi[:, None] * 0.04 + 1)), torch.ones_like(f))
    m = m * torch.where(lo[:, None] > 0, torch.sigmoid((f - lo[:, None]) / (lo[:, None] * 0.15 + 1)), torch.ones_like(f))
    return torch.fft.irfft(X * m, x.shape[1])


def peq(x, r, n_peaks=3, max_db=8.0, tilt_db=6.0):
    """무작위 음색(기울기 + 봉우리·골 몇 개). 기기 마이크·스피커 특성 흉내."""
    B = x.shape[0]
    X = torch.fft.rfft(x)
    f = torch.linspace(1, SR / 2, X.shape[1], device=x.device)[None]
    lf = torch.log2(f / 1000)
    db = r.rng(-tilt_db, tilt_db)[:, None] * lf / 3
    for _ in range(n_peaks):
        c = r.rng(math.log2(0.15), math.log2(6.0))[:, None]
        w = r.rng(0.2, 1.2)[:, None]
        db = db + r.rng(-max_db, max_db)[:, None] * torch.exp(-0.5 * ((lf - c) / w) ** 2)
    return torch.fft.irfft(X * 10 ** (db / 20), x.shape[1])


def speed(x, rate, L):
    """선형 보간으로 속도·음높이 같이 바꿈(잡음 부트스트랩). x [B, L0], rate [B](L0 >= L * rate) → [B, L]."""
    B, L0 = x.shape
    pos = torch.arange(L, device=x.device)[None] * rate[:, None]
    pos = pos.clamp(max=L0 - 2)
    i0 = pos.floor().long()
    w = pos - i0
    return torch.gather(x, 1, i0) * (1 - w) + torch.gather(x, 1, i0 + 1) * w


class ExtBank:
    """prepare_ext.py가 만든 실제 잡음(int16)·방 울림(float16 [N, 16000], 직접음이 32번째 샘플 근처)."""

    KINDS_FOR = {0: [0, 2, 3, 10], 1: [11], 3: [13], 4: [14], 5: [15], 6: [1, 16], 7: [17]}   # 상황 종류 → 실제 녹음 종류

    def __init__(self, folder, split):
        # 잡음은 메모리에 올리지 않고 디스크에서 바로 읽음(mmap). 폴더는 SSD에 둘 것(HDD면 느림). 메모리 부족으로 학습이 멈춘 일(12/14) 대비
        self.nzs, self.paths, idxs = [], [], []
        for pre in ("noise_ext", "noise_fsd"):                                  # MUSAN·RIRS_NOISES, FSD50K(있으면)
            f = os.path.join(folder, f"{pre}_{split}.npy")
            if os.path.exists(f):
                ix = np.load(os.path.join(folder, f"{pre}_{split}_idx.npy")).astype(np.int64).reshape(-1, 3)
                idxs.append(np.concatenate([ix, np.full((len(ix), 1), len(self.nzs))], 1))   # 4번째 열: 어느 파일인지
                self.nzs.append(np.load(f, mmap_mode="r"))
                self.paths.append(f)
        self.idx = np.concatenate(idxs)
        self.by_kind = {k: np.where(self.idx[:, 2] == k)[0] for k in np.unique(self.idx[:, 2]).tolist()}
        self.rir = torch.from_numpy(np.load(os.path.join(folder, f"rir_{split}.npy")))          # float16 그대로(메모리 절반)
        print(f"실제 녹음({split}): 잡음 {len(self.idx)}개 {self.idx[:, 1].sum() / SR / 3600:.1f}시간 "
              f"(종류별 개수 { {k: len(v) for k, v in self.by_kind.items()} }), 방 울림 {len(self.rir)}개", flush=True)

    def reopen(self):
        """mmap을 다시 열어 프로세스 메모리에 쌓인 읽은 부분을 놓음(train.release_cache)"""
        self.nzs = [np.load(f, mmap_mode="r") for f in self.paths]

    def kinds_for(self, cat):
        return [k for k in self.KINDS_FOR.get(cat, []) if len(self.by_kind.get(k, []))]

    def noise(self, rng, B, L, kinds):
        kinds = [k for k in kinds if len(self.by_kind.get(k, []))]
        out = np.zeros((B, L), np.float32)
        for b in range(B):
            f = rng.choice(self.by_kind[kinds[rng.integers(len(kinds))]])
            st, n, _, src = self.idx[f]
            nz = self.nzs[src]
            if n < L:
                seg = np.tile(np.asarray(nz[st:st + n]), L // n + 1)
                o = rng.integers(0, len(seg) - L + 1)
                out[b] = seg[o:o + L]
            else:
                o = rng.integers(0, n - L + 1)
                out[b] = nz[st + o:st + o + L]                                  # 필요한 부분만 디스크에서 읽음
        return out / 32768

    def rirs(self, rng, B, K, dev):
        """→ (전체, 직접음+50ms) [B, K]"""
        h = self.rir[rng.integers(0, len(self.rir), B), :K].to(dev).float()
        early = h.clone()
        early[:, 32 + int(0.05 * SR):] = 0
        return h, early


# ---------------------------------------------------------------- 잡음 만들기(모두 [B, L], 크기는 나중에 맞춤)

def n_real(bank, rng, r, B, L):
    """실제 잡음 + 부트스트랩: 70%는 속도 0.8~1.25배, 50% 음색 비틀기, 20% 뒤집기, 30% 두 개 섞기."""
    raw = torch.from_numpy(bank.noise(rng, B, int(L * 1.3))).to(r.dev)
    rate = torch.where(r.u() < 0.7, r.rng(0.8, 1.25), torch.ones(B, device=r.dev))
    x = speed(raw, rate, L)
    x = torch.where((r.u() < 0.5)[:, None], peq(x, r, 2, 6.0, 4.0), x)
    x = torch.where((r.u() < 0.2)[:, None], x.flip(1), x)
    two = torch.from_numpy(bank.noise(rng, B, L)).to(r.dev)
    x = unit(x) + torch.where((r.u() < 0.3)[:, None], unit(two) * 10 ** (-r.u()[:, None] * 0.5), 0)
    return x


def n_babble(bank, rng, r, B, L):
    k = int(r.rng(3, 13, 1).item())
    x = sum(unit(torch.from_numpy(bank.speech(rng, B, L)).to(r.dev) + 1e-4 * r.n(B, L)) * 10 ** ((r.u()[:, None] - 0.5) * 0.6)
            for _ in range(k))
    rt = r.rng(0.3, 1.0)
    return torch.where((r.u() < 0.6)[:, None], fftconv(x, rir(r, B, rt)[0]), x)


def n_talker(bank, rng, r, B, L):
    x = unit(torch.from_numpy(bank.speech(rng, B, L)).to(r.dev) + 1e-4 * r.n(B, L))
    two = r.u() < 0.3
    x2 = unit(torch.from_numpy(bank.speech(rng, B, L)).to(r.dev) + 1e-4 * r.n(B, L))
    x = x + torch.where(two[:, None], x2 * 0.7, 0)
    x = torch.where((r.u() < 0.5)[:, None], peq(x, r, 3, 8.0, 6.0), x)          # TV·스피커 너머 목소리
    return torch.where((r.u() < 0.5)[:, None], fftconv(x, rir(r, B, r.rng(0.3, 0.9))[0]), x)


def n_machine(r, B, L):
    t = tvec(L, r.dev)[None]
    f0 = torch.exp(r.rng(math.log(18), math.log(450)))[:, None]                    # 회전·모터 기본 주파수
    drift = 1 + 0.05 * smooth_env(r, B, L, 0.5, torch.full((B,), 1.0, device=r.dev)).log().clamp(-1, 1)
    ph = torch.cumsum(2 * math.pi * f0 * drift / SR, 1)
    roll = r.rng(0.5, 0.95)[:, None]
    x = torch.zeros(B, L, device=r.dev)
    for k in range(1, 25):
        amp = roll ** (k - 1) * (1 + 0.5 * r.n(B, 1))
        x = x + torch.where(f0 * k < SR / 2, amp * torch.sin(k * ph + 6.28 * r.u(B, 1)), 0)
    x = unit(x)
    nb = unit(bandpass(r.n(B, L), r.rng(200, 4000), r.rng(4500, 7900)))           # 연마·마찰 띠 잡음
    nb = nb * torch.where((r.u() < 0.5)[:, None], 1 + 0.8 * torch.sin(2 * math.pi * r.rng(2, 30)[:, None] * t), 1)  # 드릴·연마 출렁임
    hits = (r.u(B, L) < (r.rng(1, 15) / SR)[:, None]).float()                     # 두드림
    hit = unit(fftconv(hits, (torch.exp(-tvec(800, r.dev)[None] * r.rng(40, 300)[:, None]) * r.n(B, 800))) + 1e-6 * r.n(B, L))
    w = torch.softmax(r.n(B, 3) * 1.5, 1)
    return w[:, :1] * x + w[:, 1:2] * nb + w[:, 2:] * torch.where((r.u() < 0.6)[:, None], hit, nb)


def n_alarm(r, B, L):
    t = tvec(L, r.dev)[None]
    kind = r.u()
    fc = r.rng(500, 2500)[:, None]
    sweep = fc * (1 + r.rng(0.2, 0.6)[:, None] * torch.sin(2 * math.pi * r.rng(0.2, 4)[:, None] * t))   # 사이렌
    beep = fc.expand(B, L)                                                         # 삐삐·후진음·벨
    dtmf = torch.stack([fc.expand(B, L), (fc * r.rng(1.2, 1.6)[:, None]).expand(B, L)], 0)
    f = torch.where((kind < 0.4)[:, None], sweep, beep)
    ph = torch.cumsum(2 * math.pi * f / SR, 1)
    harm = r.rng(0.1, 0.6)[:, None]
    x = torch.sin(ph) + harm * torch.sin(3 * ph) + harm ** 2 * torch.sin(5 * ph)
    x = x + torch.where((kind >= 0.8)[:, None], torch.sin(torch.cumsum(2 * math.pi * dtmf[1] / SR, 1)), 0)
    per = r.rng(0.15, 1.2)[:, None]
    duty = r.rng(0.3, 0.7)[:, None]
    gate = (((t / per) % 1) < duty).float()
    gate = F.avg_pool1d(gate[:, None], 81, 1, 40)[:, 0]
    x = torch.where((kind >= 0.4)[:, None], x * gate, x)
    return x + 0.05 * r.n(B, L)


def n_wind_traffic(r, B, L):
    t = tvec(L, r.dev)[None]
    w = bandpass(r.n(B, L), torch.zeros(B, device=r.dev), r.rng(80, 900))
    gust = smooth_env(r, B, L, 3.0, r.rng(0.6, 1.5))
    wind = unit(w * gust)
    wind = torch.where((r.u() < 0.3)[:, None], torch.tanh(wind * r.rng(1, 4)[:, None]), wind)   # 마이크에 바람이 직접 닿아 포화
    car = torch.zeros(B, L, device=r.dev)
    for _ in range(3):
        c = r.rng(-0.5, 1.5)[:, None] * L / SR
        wdt = r.rng(0.5, 2.5)[:, None]
        car = car + torch.exp(-0.5 * ((t - c) / wdt) ** 2) * r.rng(0.3, 1.0)[:, None]
    road = unit(bandpass(torch.cumsum(r.n(B, L), 1) * 0.01 + r.n(B, L) * 0.3, r.rng(30, 100), r.rng(1500, 4000))) * (0.2 + car)
    rain = unit(bandpass((r.u(B, L) < 0.02).float() * r.n(B, L), r.rng(1000, 3000), torch.zeros(B, device=r.dev)))
    k = r.u()
    return torch.where((k < 0.45)[:, None], wind, torch.where((k < 0.85)[:, None], unit(road), rain + 0.3 * unit(road)))


def n_music(r, B, L):
    t = tvec(L, r.dev)[None]
    bpm = r.rng(70, 160)[:, None]
    beat = 60 / bpm
    root = 110 * 2 ** (r.u(B, 1) * 1.0)
    x = torch.zeros(B, L, device=r.dev)
    chord_idx = torch.floor(t / (beat * 4))
    prog = torch.tensor([0, 5, 7, 3, 8, 10, 2], device=r.dev, dtype=torch.float32)
    deg = prog[(chord_idx.long() + (r.u(B, 1) * 7).long()) % 7]
    for iv in (0, 4, 7, 12):                                                        # 화음
        f = root * 2 ** ((deg + iv + torch.where(r.u(B, 1) < 0.5, 0.0, -1.0) * (iv == 4)) / 12)
        for h in range(1, 5):
            x = x + 0.6 ** (h - 1) * torch.sin(2 * math.pi * f * h * t + 6.28 * r.u(B, 1))
    env = torch.exp(-((t % beat) / (beat * r.rng(0.3, 1.0)[:, None])))
    x = x * (0.4 + 0.6 * env)
    bass = torch.sin(2 * math.pi * root / 2 * 2 ** (deg / 12) * t) * env
    kick = torch.sin(2 * math.pi * 55 * (t % beat)) * torch.exp(-(t % beat) * 30)
    hat = bandpass(r.n(B, L), torch.full((B,), 5000.0, device=r.dev), torch.zeros(B, device=r.dev)) * torch.exp(-((t + beat / 2) % (beat / 2)) * 60)
    y = unit(x) + 0.6 * unit(bass) + r.rng(0, 1)[:, None] * unit(kick) + r.rng(0, 0.5)[:, None] * unit(hat)
    y = torch.where((r.u() < 0.5)[:, None], peq(y, r, 3, 8.0, 6.0), y)              # TV 스피커 너머
    return y


def n_impact(r, B, L):
    rate = r.rng(0.3, 4.0)
    ev = (r.u(B, L) < (rate / SR)[:, None]).float() * r.rng(0.3, 1.0, B, L)
    K = 4000
    tk = tvec(K, r.dev)[None]
    body = torch.zeros(B, K, device=r.dev)
    for _ in range(6):                                                              # 쇠·나무·문 울림(감쇠 사인 몇 개)
        f = torch.exp(r.rng(math.log(80), math.log(5000)))[:, None]
        body = body + r.rng(0.2, 1.0)[:, None] * torch.sin(2 * math.pi * f * tk) * torch.exp(-tk * r.rng(5, 60)[:, None])
    click = r.n(B, K) * torch.exp(-tk * 800)
    h = body + 2 * click
    x = fftconv(ev, h)
    return x + 1e-3 * r.n(B, L)


def n_color_hum(r, B, L, colored, hum, g):
    c = colored(B, L, g, r.dev)
    h = hum(B, L, g, r.dev)
    return torch.where((r.u() < 0.7)[:, None], unit(c), unit(h))


# ---------------------------------------------------------------- 통화 경로

def rir(r, B, rt60, K=12000):
    """합성 방 울림 [B, K]: 직접음 1 + 초기 반사 몇 개 + 지수 감쇠 꼬리. → (전체, 직접음+50ms)"""
    t = tvec(K, r.dev)[None]
    d0 = (r.rng(0.001, 0.004) * SR).long()                                          # 직접음 시각
    tail = r.n(B, K) * torch.exp(-6.9 * t / rt60[:, None])
    drr = 10 ** (r.rng(-6, 12) / 20)                                                # 직접음 대 울림
    tail = tail / tail.pow(2).sum(1, keepdim=True).sqrt().clamp_min(1e-6) / drr[:, None]
    idx = torch.arange(K, device=r.dev)[None]
    h = torch.where(idx > d0[:, None], tail, 0)
    h = h + (idx == d0[:, None]).float()
    for _ in range(5):
        dt = d0 + (r.rng(0.002, 0.03) * SR).long()
        h = h + (idx == dt[:, None]).float() * r.rng(-0.6, 0.6)[:, None]
    early = torch.where(idx <= (d0 + int(0.05 * SR))[:, None], h, 0)
    return h, early


def to8k(x):
    """8kHz로 내렸다 올림(4kHz 위 없앰)."""
    y = F.avg_pool1d(x[:, None], 2, 2)[:, 0]
    y = bandpass(F.interpolate(y[:, None], scale_factor=2, mode="linear", align_corners=False)[:, 0],
                 torch.zeros(x.shape[0], device=x.device), torch.full((x.shape[0],), 3800.0, device=x.device))
    return y[:, :x.shape[1]]


def g711(x, r):
    """μ-law 또는 A-law 8비트."""
    pk = x.abs().amax(1, keepdim=True).clamp_min(1e-4)
    y = (x / pk * 0.9).clamp(-1, 1)
    mu = 255.0
    q_mu = torch.sign(y) * torch.log1p(mu * y.abs()) / math.log1p(mu)
    A = 87.6
    ya = y.abs()
    q_a = torch.sign(y) * torch.where(ya < 1 / A, A * ya / (1 + math.log(A)), (1 + torch.log((A * ya).clamp_min(1e-9))) / (1 + math.log(A)))
    q = torch.where((r.u() < 0.5)[:, None], q_mu, q_a)
    q = torch.round(q * 127) / 127
    d_mu = torch.sign(q) * ((1 + mu) ** q.abs() - 1) / mu
    qa = q.abs() * (1 + math.log(A))
    d_a = torch.sign(q) * torch.where(qa < 1, qa / A, torch.exp(qa - 1) / A)
    d = torch.where((r.u() < 0.5)[:, None], d_mu, d_a)
    return d * pk / 0.9


def codec_sim(x, r):
    """저비트 코덱 흉내: 20ms 스펙트럼 크기를 dB 계단으로 깎고, 작은 칸은 0(스펙트럼 구멍), 대역 위를 자름."""
    B, L = x.shape
    win = torch.hann_window(320, device=x.device)
    X = torch.stft(x, 320, 160, window=win, return_complex=True)
    mag, ph = X.abs(), X / X.abs().clamp_min(1e-8)
    step = r.rng(1.5, 6.0)[:, None, None]
    db = 20 * torch.log10(mag.clamp_min(1e-7))
    db = torch.round(db / step) * step
    pct = r.rng(0.2, 0.6)
    thr = torch.stack([torch.quantile(db[b].flatten()[::7], pct[b]) for b in range(B)])[:, None, None]
    m = 10 ** (db / 20) * (db > thr)
    f = torch.linspace(0, SR / 2, X.shape[1], device=x.device)[None, :, None]
    cut = torch.where(r.u() < 0.5, 4000.0, torch.where(r.u() < 0.5, 6000.0, 7000.0))[:, None, None]
    m = m * (f < cut)
    return torch.istft(m * ph, 320, 160, window=win, length=L)


def packet_loss(r, B, L, rate):
    """20ms 조각 손실 마스크(몰려서 빠짐, Gilbert-Elliott 흉내). → [B, L] 0/1, 앞뒤 2ms 부드럽게."""
    n = L // 320 + 1
    p_bad = rate[:, None]
    stay = 0.6
    st = torch.zeros(B, device=r.dev, dtype=torch.bool)
    keep = []
    for i in range(n):
        go = r.u() < torch.where(st, torch.full((B,), stay, device=r.dev), p_bad[:, 0] / (1 - stay) * 0.4)
        st = go
        keep.append((~st).float())
    k = torch.stack(keep, 1).repeat_interleave(320, 1)[:, :L]
    return F.avg_pool1d(k[:, None], 65, 1, 32)[:, 0]


def agc(x, r):
    """자동 음량(빠르게 줄이고 천천히 키움) 이득 곡선 [B, L]."""
    fr = x[:, :x.shape[1] // 160 * 160].reshape(x.shape[0], -1, 160).pow(2).mean(2).add(1e-10).sqrt()
    target = r.rng(0.05, 0.2)[:, None]
    gn = (target / fr).clamp(0.1, 10)
    att, rel = 0.5, r.rng(0.9, 0.99)[:, None]
    out, cur = [], gn[:, 0]
    for i in range(gn.shape[1]):
        a = torch.where(gn[:, i] < cur, att, rel[:, 0])
        cur = a * cur + (1 - a) * gn[:, i]
        out.append(cur)
    gcurve = torch.stack(out, 1).repeat_interleave(160, 1)
    gcurve = F.pad(gcurve, (0, x.shape[1] - gcurve.shape[1]), mode="replicate")
    return gcurve


# ---------------------------------------------------------------- 섞기

def make_scene_batch(bank, rng, g, B, L, dev, colored, hum, weights=None, cat=None, chan=None, snr=None):
    """→ noisy, clean, cat_id [B], chan_id [B]. weights = (잡음 종류 비율[9], 경로 비율[6]); cat·chan·snr을 주면 고정(시험표)."""
    r = R(g, B, dev)
    wc = torch.as_tensor(weights[0] if weights else [1.0] * len(CATS), device=dev, dtype=torch.float32)
    wh = torch.as_tensor(weights[1] if weights else [1.0] * len(CHANS), device=dev, dtype=torch.float32)
    ci = torch.full((B,), cat, device=dev) if cat is not None else torch.multinomial(wc / wc.sum(), B, True, generator=g)
    hi = torch.full((B,), chan, device=dev) if chan is not None else torch.multinomial(wh / wh.sum(), B, True, generator=g)

    s = torch.from_numpy(bank.speech(rng, B, L)).to(dev)
    s = s - s.mean(1, keepdim=True)
    gens = [lambda: n_real(bank, rng, r, B, L), lambda: n_babble(bank, rng, r, B, L), lambda: n_talker(bank, rng, r, B, L),
            lambda: n_machine(r, B, L), lambda: n_alarm(r, B, L), lambda: n_wind_traffic(r, B, L), lambda: n_music(r, B, L),
            lambda: n_impact(r, B, L), lambda: n_color_hum(r, B, L, colored, hum, g)]
    ext = getattr(bank, "ext", None)
    n = torch.zeros(B, L, device=dev)
    for k, gen in enumerate(gens):
        sel = ci == k
        if sel.any():
            x = unit(gen())
            if ext is not None and ext.kinds_for(k):                         # 실제 녹음이 있는 종류는 절반을 실제 녹음으로
                e = torch.from_numpy(ext.noise(rng, B, L, ext.kinds_for(k))).to(dev)
                if k == 6:
                    e = torch.where((r.u() < 0.5)[:, None], peq(e, r, 3, 8.0, 6.0), e)
                x = torch.where((r.u() < 0.5)[:, None], unit(e + 1e-6 * r.n(B, L)), x)
            n = n + torch.where(sel[:, None], x, 0)
    extra = r.u() < 0.2                                                             # 20%는 다른 종류 하나를 작게 더(현실은 섞여 있음)
    n = n + torch.where(extra[:, None], unit(n_real(bank, rng, r, B, L)) * 10 ** (-r.rng(3, 12)[:, None] / 20), 0)

    # SNR(말소리 구간 기준). 옆 사람 말소리는 3dB 이상(더 크면 누가 고객인지 모름)
    if snr is None:
        snr_db = r.rng(-5, 25)
        snr_db = torch.where(ci == 2, snr_db.clamp_min(3), snr_db)
        none = r.u() < 0.05
    else:
        snr_db = torch.full((B,), float(snr), device=dev)
        none = torch.zeros(B, dtype=torch.bool, device=dev)
    n = n / rms(n)[:, None] * (active_rms(s) / 10 ** (snr_db / 20))[:, None]
    n = torch.where(none[:, None], 0, n)

    # 통화 경로(말소리·잡음이 같이 지나감). tgt = 정답
    tgt = s
    # 2 잔향: 말소리는 방 울림, 정답은 직접음+50ms. 잡음은 다른 자리 울림
    rv = hi == 2
    if rv.any():
        h, early = rir(r, B, r.rng(0.2, 1.2))
        if ext is not None:                                                  # 절반은 실제·모의 방 울림
            hr, er = ext.rirs(rng, B, h.shape[1], dev)
            use = (r.u() < 0.5)[:, None]
            h, early = torch.where(use, hr, h), torch.where(use, er, early)
        h2, _ = rir(r, B, r.rng(0.3, 1.2))
        s_rev, s_early, n_rev = fftconv(s, h), fftconv(s, early), fftconv(n, h2)
        s = torch.where(rv[:, None], s_rev, s)
        tgt = torch.where(rv[:, None], s_early, tgt)
        n = torch.where(rv[:, None], n_rev, n)
    # 4 블루투스·싼 마이크: 음색(정답도 같이), 8kHz 절반, 기기 잡음
    bt = hi == 4
    if bt.any():
        seed = int(r.u(1).item() * 1e9)
        gg = torch.Generator(dev).manual_seed(seed)
        r1 = R(gg, B, dev)
        s_eq = peq(s, r1, 4, 8.0, 6.0)
        t_eq = peq(tgt, R(torch.Generator(dev).manual_seed(seed), B, dev), 4, 8.0, 6.0)
        n_eq = peq(n, R(torch.Generator(dev).manual_seed(seed), B, dev), 4, 8.0, 6.0)
        nb = r.u() < 0.5
        s_eq, t_eq, n_eq = (torch.where(nb[:, None], to8k(v), v) for v in (s_eq, t_eq, n_eq))
        s, tgt, n = (torch.where(bt[:, None], a, b) for a, b in ((s_eq, s), (t_eq, tgt), (n_eq, n)))
        hiss = r.n(B, L) * (active_rms(s) * 10 ** (-r.rng(30, 50) / 20))[:, None]
        n = n + torch.where(bt[:, None], hiss, 0)
    # 1 전화 좁은 대역(8kHz + 200~350 ~ 3300~3800Hz)
    ph = hi == 1
    if ph.any():
        lo, hi_ = r.rng(200, 350), r.rng(3300, 3800)
        s_p, t_p, n_p = (bandpass(to8k(v), lo, hi_) for v in (s, tgt, n))
        s, tgt, n = (torch.where(ph[:, None], a, b) for a, b in ((s_p, s), (t_p, tgt), (n_p, n)))

    # 크기: 말소리 -48~-10dBFS
    gain = 10 ** (r.rng(-48, -10) / 20) / active_rms(s)
    s, tgt, n = s * gain[:, None], tgt * gain[:, None], n * gain[:, None]
    x = s + n
    pk = x.abs().amax(1)
    sc = torch.where(pk > 0.99, 0.99 / pk, torch.ones_like(pk))[:, None]
    x, tgt = x * sc, tgt * sc

    # 섞은 뒤에 생기는 손상
    if ph.any():                                                                    # 전화: 절반 G.711(μ/A-law)
        x = torch.where((ph & (r.u() < 0.5))[:, None], g711(x, r), x)
    cd = hi == 3
    if cd.any():                                                                    # 3 코덱 손상 + 패킷 손실(정답에서도 0)
        xc = codec_sim(x, r)
        x = torch.where(cd[:, None], xc, x)
        keep = packet_loss(r, B, L, r.rng(0.01, 0.12))
        x = torch.where(cd[:, None], x * keep, x)
        tgt = torch.where(cd[:, None], tgt * keep, tgt)
    if bt.any():                                                                    # 블루투스: 살짝 포화
        drive = r.rng(1, 6)[:, None]
        pkx = x.abs().amax(1, keepdim=True).clamp_min(1e-4)
        sat = torch.tanh(x / pkx * drive) / math.tanh(1) * pkx / drive * math.tanh(1)
        x = torch.where(bt[:, None], sat, x)
    ov = hi == 5
    if ov.any():                                                                    # 5 자동 음량(정답도 같이) + 찢어짐(정답은 안 찢어짐)
        gc = agc(x, r)
        x2, t2 = x * gc, tgt * gc
        pk2 = x2.abs().amax(1, keepdim=True).clamp_min(1e-6)
        x2, t2 = x2 / pk2 * 0.99, t2 / pk2 * 0.99
        clipv = r.rng(0.15, 0.7)[:, None]
        x2 = torch.where((r.u() < 0.6)[:, None], x2.clamp(-clipv, clipv), x2)
        x, tgt = torch.where(ov[:, None], x2, x), torch.where(ov[:, None], t2, tgt)
    return x.clamp(-1, 1), tgt, ci, hi
