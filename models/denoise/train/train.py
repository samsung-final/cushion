"""잡음 제거 모델(DnNet, denoise_stream.py) 학습: 깨끗한 음성 + 잡음을 그때그때 섞어(GPU) 깨끗한 음성을 맞히게 한다.

데이터(prepare_speech.py, prepare_noise.py가 DN_DATA/data에 만든 것)는 모두 메모리에 올림(int16, 약 6GB).
섞기(조각 4초, 매 걸음 새로):
  음성: Zeroth train 100명(추정 SNR 35dB 미만 발화는 뺌). 발화가 4초보다 짧으면 앞뒤가 조용한 조각이 됨.
  잡음: 실제 잡음 75%(DEMAND 곳 반, MS-SNSD 파일 반) / 색 잡음 10%(백색~갈색, 가끔 크기 출렁임) / 여러 사람 웅성거림 10% / 전원 웅 소리 5%.
        25%는 실제 잡음 하나를 더 섞음.
  SNR: -5~25dB 고르게(말소리 구간 기준). 7%는 잡음 없음(깨끗한 소리를 망가뜨리지 않게).
  대역: 25%는 저역 통과(3.4~7.5kHz, 전화·저품질 마이크), 25%는 고역 통과(50~300Hz). 음성과 잡음에 같이.
  크기: 말소리 -42~-12dBFS. 섞은 최대값이 0.99를 넘으면 함께 낮춤.
손실: 압축 스펙트럼(크기^0.3) 오차 = 0.3 × 복소 + 0.7 × 크기 (Braun & Tashev 2021).
검증: val 화자 5명 + val 잡음, SNR -5·0·5·10·15·20dB 고정 240개(6초), SI-SDR 개선량으로 best 저장.

실행: python -I -X utf8 train.py --name run1 [--steps 60000] [--bs 32]

run2(12/14, review.py 검토 결과로 바꾼 것. 옵션을 안 주면 run1과 똑같이 섞음):
  --ch 32,64,96,128 --hidden 512    모델 약 4배(5.6M). run1은 학습 데이터에서도 개선이 작아(덜 배움) 키움
  --phone 0.4                       전화 음질(대역 200~350 ~ 3300~3800Hz, 그중 절반 μ-law) 40%. demo·실제 통화가 이 대역
  --rumble 0.15                     300Hz 아래 큰 저음 잡음을 15%에 더 얹음(demo 녹음에 많음)
  --babble 0.17                     웅성거림 10 -> 17%(가장 약한 잡음 종류)
  --asym 2                          말소리를 깎은 쪽(출력 < 깨끗한 소리) 크기 오차 2배(말소리 손상 줄이기)
  --data <SSD 폴더> --mmap          학습 음성을 메모리에 다 올리지 않음(run1은 메모리 부족으로 35,000걸음에서 멈춤)
  검증 로그에 전화 음질 묶음(SNR 6단계 × 20개) 개선도 함께 적음(best 고르기는 run1과 같은 검증 묶음).

run3(12/14, 상황 라이브러리 scenes.py + 리밸런싱):
  --scenes 0.7      걸음의 70%는 scenes.py(잡음 9종 × 통화 경로 6종을 고르게), 나머지는 위의 섞기(run2 옵션 그대로)
  --rebalance       검증 때마다 상황 시험(val 화자·잡음, 잡음 9 × 경로 6 × SNR 0·10dB × 4개)에서 약한 종류·경로를 더 자주 뽑음
                    비율 = 절반은 고르게 + 절반은 약한 순(softmax), 한 종류가 고르게의 3배를 넘지 않게
  --init <ckpt>     모델 가중치만 가져와 시작(예: run2 4,000걸음)
  best는 상황 시험의 (평균 + 아래 10% 칸 평균) / 2로 고름(약한 칸을 버리지 않게). 종류·경로별 값은 runs/<name>/scenes_val.jsonl

run4(12/14 밤, 큰 모델 + 실제 녹음):
  --ext D:/cushion_denoise/data_ext   상황 라이브러리의 생활 잡음·음악 절반을 MUSAN·RIRS_NOISES 실제 녹음으로, 잔향 절반을 실제·모의 방 울림으로
                                      (prepare_ext.py로 만듦. 학습 묶음에만 쓰고 검증·시험은 ext 없이 만들어 run3과 비교됨)
"""
import argparse
import json
import math
import os
import sys
import time

DN = os.environ.get("DN_DATA", "D:/cushion_denoise")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import numpy as np  # noqa: E402
import torch  # noqa: E402
import torchaudio.functional as AF  # noqa: E402

import denoise_stream as ds  # noqa: E402
sys.path.insert(0, HERE)
import scenes as SC  # noqa: E402

SR = 16000
DATA = os.path.join(DN, "data")


class Bank:
    """메모리에 올린 int16 음성·잡음에서 무작위 조각을 꺼낸다."""

    def __init__(self, split, min_snr=35.0, data=None, mmap=False):
        data = data or DATA
        self.sp = np.load(os.path.join(data, f"speech_{split}.npy"), mmap_mode="r" if mmap else None)   # mmap: 메모리에 다 올리지 않고 디스크(SSD)에서 읽음
        self.sp_path = os.path.join(data, f"speech_{split}.npy") if mmap else None
        idx = np.load(os.path.join(data, f"speech_{split}_idx.npy"))
        keep = idx[:, 3] >= min_snr
        self.utt = idx[keep, :2].astype(np.int64)
        self.uw = self.utt[:, 1] / self.utt[:, 1].sum()
        self.nz = np.load(os.path.join(data, f"noise_{split}.npy"), mmap_mode="r" if mmap else None)
        self.nz_path = os.path.join(data, f"noise_{split}.npy") if mmap else None
        self.nidx = np.load(os.path.join(data, f"noise_{split}_idx.npy")).astype(np.int64)
        names = json.load(open(os.path.join(data, f"noise_{split}_names.json"), encoding="utf-8"))
        dem = np.array([n.startswith("demand") for n in names])
        self.nw = np.where(dem, 0.5 / max(1, dem.sum()), 0.5 / max(1, (~dem).sum()))
        self.nw /= self.nw.sum()
        print(f"{split}: 발화 {keep.sum()}/{len(idx)}개(SNR {min_snr}dB 이상), {self.utt[:, 1].sum() / SR / 3600:.1f}시간, "
              f"잡음 {len(names)}개 {self.nidx[:, 1].sum() / SR / 60:.0f}분", flush=True)

    def speech(self, rng, B, L):
        out = np.zeros((B, L), np.float32)
        for b, u in enumerate(rng.choice(len(self.utt), B, p=self.uw)):
            st, n = self.utt[u]
            if n >= L:
                o = rng.integers(0, n - L + 1)
                out[b] = self.sp[st + o:st + o + L]
            else:
                o = rng.integers(0, L - n + 1)
                out[b, o:o + n] = self.sp[st:st + n]
        return out / 32768

    def noise(self, rng, B, L):
        out = np.zeros((B, L), np.float32)
        for b, f in enumerate(rng.choice(len(self.nidx), B, p=self.nw)):
            st, n = self.nidx[f]
            seg = self.nz[st:st + n]
            if n < L:
                seg = np.tile(seg, L // n + 1)
                n = len(seg)
            o = rng.integers(0, n - L + 1)
            out[b] = seg[o:o + L]
        return out / 32768


def rms(x, dim=-1):
    return x.pow(2).mean(dim).add(1e-12).sqrt()


def active_rms(s):
    """말소리 구간 RMS: 20ms 프레임 중 가장 큰 프레임보다 40dB 이내인 프레임만."""
    fr = s[:, :s.shape[1] // 320 * 320].reshape(s.shape[0], -1, 320).pow(2).mean(2)
    act = fr >= fr.max(1, keepdim=True).values * 1e-4
    return ((fr * act).sum(1) / act.sum(1).clamp_min(1)).add(1e-12).sqrt()


def colored(B, L, g, dev):
    w = torch.randn(B, L, generator=g, device=dev)
    W = torch.fft.rfft(w)
    f = torch.linspace(1, L // 2 + 1, L // 2 + 1, device=dev)
    beta = torch.rand(B, 1, generator=g, device=dev) * 3.5 - 1.0            # -1(파란) ~ 2.5(갈색 쪽)
    n = torch.fft.irfft(W * f[None] ** (-beta / 2), L)
    mod = torch.rand(B, 1, generator=g, device=dev) < 0.3                   # 30%는 크기가 천천히 출렁임
    t = torch.arange(L, device=dev) / SR
    fm = 0.1 + torch.rand(B, 1, generator=g, device=dev) * 1.9
    env = 1 + 0.6 * torch.sin(2 * math.pi * fm * t + 6.28 * torch.rand(B, 1, generator=g, device=dev))
    return torch.where(mod, n * env, n)


def _brown(B, L, g, dev):
    W = torch.fft.rfft(torch.randn(B, L, generator=g, device=dev))
    return torch.fft.irfft(W / torch.arange(1, W.shape[1] + 1, device=dev)[None], L)


def hum(B, L, g, dev):
    t = torch.arange(L, device=dev) / SR
    f0 = torch.where(torch.rand(B, 1, generator=g, device=dev) < 0.5, 50.0, 60.0) * (1 + 0.01 * torch.randn(B, 1, generator=g, device=dev))
    out = torch.zeros(B, L, device=dev)
    decay = 0.3 + 0.6 * torch.rand(B, 1, generator=g, device=dev)
    for k in range(1, 16):
        ph = 6.28 * torch.rand(B, 1, generator=g, device=dev)
        out += decay ** (k - 1) * torch.sin(2 * math.pi * k * f0 * t + ph)
    return out / rms(out)[:, None] + 0.05 * torch.randn(B, L, generator=g, device=dev)


def band(x, lo, hi):
    """주파수 영역에서 부드럽게(1옥타브 정도) 자르는 고역·저역 통과. lo, hi [B] Hz(0이면 안 자름)."""
    X = torch.fft.rfft(x)
    f = torch.linspace(0, SR / 2, X.shape[1], device=x.device)[None]
    m = torch.ones_like(f).expand(x.shape[0], -1)
    m = m * torch.where(hi[:, None] > 0, torch.sigmoid((hi[:, None] - f) / (hi[:, None] * 0.04 + 1)), torch.ones_like(f))
    m = m * torch.where(lo[:, None] > 0, torch.sigmoid((f - lo[:, None]) / (lo[:, None] * 0.15 + 1)), torch.ones_like(f))
    return torch.fft.irfft(X * m, x.shape[1])


def release_cache(bank):
    """mmap으로 읽은 쪽이 프로세스 메모리에 쌓이지 않게 다시 연다(읽은 내용은 OS 캐시에 남아 느려지지 않음).
    12/14 run3가 이것 없이 작업 메모리 7GB까지 커져 메모리 부족으로 멈춤."""
    if getattr(bank, "sp_path", None):
        bank.sp = np.load(bank.sp_path, mmap_mode="r")
    if getattr(bank, "nz_path", None):
        bank.nz = np.load(bank.nz_path, mmap_mode="r")
    ext = getattr(bank, "ext", None)
    if ext is not None and hasattr(ext, "reopen"):
        ext.reopen()


def make_batch(bank, rng, g, B, L, dev, snr=None, aug=None):
    """→ noisy, clean [B, L] (GPU). snr를 주면(검증) 잡음 없는 경우를 빼고 그 SNR로.
    aug(run2부터, 없으면 run1과 똑같이 섞음 = 평가 세트가 바뀌지 않음):
      babble 웅성거림 비율(run1 0.10), rumble 강한 저음 잡음을 더 얹는 비율, phone 전화 음질(대역 200~350 ~ 3300~3800Hz, 절반은 μ-law) 비율."""
    s = torch.from_numpy(bank.speech(rng, B, L)).to(dev)
    s = s - s.mean(1, keepdim=True)
    u = lambda: torch.rand(B, generator=g, device=dev)       # noqa: E731
    real = torch.from_numpy(bank.noise(rng, B, L)).to(dev)
    real2 = torch.from_numpy(bank.noise(rng, B, L)).to(dev)
    bab = sum(torch.from_numpy(bank.speech(rng, B, L)).to(dev) * (10 ** ((u()[:, None] - 0.5) * 0.6)) for _ in range(5))
    kind = u()
    cb = 0.95 - (aug or {}).get("babble", 0.10)            # 웅성거림 시작. 실제 잡음 < cb-0.1 ≤ 색 잡음 < cb ≤ 웅성거림 < 0.95 ≤ 웅 소리(run1: 0.75/0.85/0.95)
    n = torch.where((kind < cb - 0.10)[:, None], real / rms(real)[:, None], 0)
    n = n + torch.where(((kind >= cb - 0.10) & (kind < cb))[:, None], (c := colored(B, L, g, dev)) / rms(c)[:, None], 0)
    n = n + torch.where(((kind >= cb) & (kind < 0.95))[:, None], bab / rms(bab)[:, None], 0)
    n = n + torch.where((kind >= 0.95)[:, None], hum(B, L, g, dev), 0)
    two = (u() < 0.25)[:, None]
    n = n + torch.where(two, real2 / rms(real2)[:, None] * 10 ** (-u()[:, None] * 10 / 20), 0)
    n = n - n.mean(1, keepdim=True)
    lo = torch.where(u() < 0.25, 50 + u() * 250, torch.zeros(B, device=dev))
    hi = torch.where(u() < 0.25, 3400 + u() * 4100, torch.zeros(B, device=dev))
    ph = torch.zeros(B, dtype=torch.bool, device=dev)
    if aug:
        if aug.get("rumble", 0) > 0:                        # 300Hz 아래 큰 저음(손 닿는 소리·바람·차 소리), 기존 잡음보다 -5~+10dB
            rb = band(_brown(B, L, g, dev), torch.zeros(B, device=dev), 80 + u() * 220)
            add = (u() < aug["rumble"])[:, None]
            n = n + torch.where(add, rb / rms(rb)[:, None] * rms(n)[:, None].clamp_min(1e-4) * 10 ** ((u()[:, None] * 15 - 5) / 20), 0)
        if aug.get("phone", 0) > 0:
            ph = u() < aug["phone"]
            lo = torch.where(ph, 200 + u() * 150, lo)
            hi = torch.where(ph, 3300 + u() * 500, hi)
    s, n = band(s, lo, hi), band(n, lo, hi)
    if snr is None:
        snr_db = -5 + 30 * u()
        none = u() < 0.07
    else:
        snr_db = torch.as_tensor(snr, device=dev, dtype=torch.float32)
        none = torch.zeros(B, dtype=torch.bool, device=dev)
    n = n / rms(n)[:, None] * (active_rms(s) / 10 ** (snr_db / 20))[:, None]
    n = torch.where(none[:, None], 0, n)
    gain = 10 ** ((-42 + 30 * u()) / 20) / active_rms(s)
    s, n = s * gain[:, None], n * gain[:, None]
    pk = (s + n).abs().max(1).values
    sc = torch.where(pk > 0.99, 0.99 / pk, torch.ones_like(pk))[:, None]
    s, n = s * sc, n * sc
    x = s + n
    if aug and aug.get("phone", 0) > 0:                       # 전화 음질 중 절반은 μ-law 8비트(그 양자화 잡음도 지우게)
        cod = (ph & (u() < 0.5))[:, None]
        pk = x.abs().max(1, keepdim=True).values.clamp_min(1e-4)
        q = AF.mu_law_decoding(AF.mu_law_encoding(x / pk * 0.9, 256), 256) * pk / 0.9
        x = torch.where(cod, q, x)
    return x, s


def spec_loss(Y, S, c=0.3, alpha=0.3, asym=1.0):
    """asym > 1이면 말소리를 깎은 쪽(출력 크기 < 깨끗한 크기) 오차를 그만큼 더 무겁게(말소리 손상 줄이기). run1은 1."""
    ym, sm = Y.abs().clamp_min(1e-8), S.abs().clamp_min(1e-8)
    yc, sc = ym ** c, sm ** c
    cplx = (Y * (yc / ym) - S * (sc / sm)).abs().pow(2).mean()
    d = yc - sc
    mag = (d.pow(2) * torch.where(d < 0, asym, 1.0)).mean()
    return alpha * cplx + (1 - alpha) * mag


def si_sdr(est, ref):
    ref = ref - ref.mean(-1, keepdim=True)
    est = est - est.mean(-1, keepdim=True)
    a = (est * ref).sum(-1, keepdim=True) / ref.pow(2).sum(-1, keepdim=True).clamp_min(1e-10)
    t = a * ref
    return 10 * torch.log10(t.pow(2).sum(-1).clamp_min(1e-10) / (est - t).pow(2).sum(-1).clamp_min(1e-10))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--steps", type=int, default=60000)
    ap.add_argument("--bs", type=int, default=32)
    ap.add_argument("--accum", type=int, default=1, help="배치를 이만큼 나눠 계산(Windows는 GPU 메모리가 시스템 commit에 잡혀 큰 모델이 메모리 부족으로 멈춤. run4는 2→4→8로 올려 끝까지 돎)")
    ap.add_argument("--sec", type=float, default=4.0)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--val_every", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--ch", default="16,32,32,64", help="합성곱 채널 4개(run2: 32,64,96,128)")
    ap.add_argument("--hidden", type=int, default=256, help="GRU 크기(run2: 512)")
    ap.add_argument("--babble", type=float, default=0.10, help="웅성거림 비율")
    ap.add_argument("--rumble", type=float, default=0.0, help="강한 저음 잡음을 더 얹는 비율")
    ap.add_argument("--phone", type=float, default=0.0, help="전화 음질 비율")
    ap.add_argument("--asym", type=float, default=1.0, help="말소리를 깎은 쪽 오차 가중")
    ap.add_argument("--amp", action="store_true", help="반정밀도(bf16) 학습")
    ap.add_argument("--data", default=DATA, help="데이터 폴더(SSD 복사본이면 --mmap과 함께)")
    ap.add_argument("--mmap", action="store_true", help="학습 음성을 메모리에 다 올리지 않음")
    ap.add_argument("--scenes", type=float, default=0.0, help="상황 라이브러리로 섞는 걸음 비율(run3: 0.7)")
    ap.add_argument("--rebalance", action="store_true", help="상황 시험에서 약한 종류·경로를 더 자주 뽑기")
    ap.add_argument("--init", help="모델 가중치만 가져올 체크포인트")
    ap.add_argument("--ext", help="실제 녹음 잡음·방 울림 폴더(prepare_ext.py 출력)")
    a = ap.parse_args()
    out = os.path.join(DN, "runs", a.name)
    os.makedirs(out, exist_ok=True)
    dev = "cuda"
    torch.manual_seed(a.seed)
    train, val = Bank("train", data=a.data, mmap=a.mmap), Bank("val", min_snr=0, data=a.data)
    if a.ext:
        train.ext = SC.ExtBank(a.ext, "train")
    aug = None if (a.babble == 0.10 and a.rumble == 0 and a.phone == 0) else dict(babble=a.babble, rumble=a.rumble, phone=a.phone)
    cfg = dict(ch=[int(c) for c in a.ch.split(",")], hidden=a.hidden)
    print(f"모델 {cfg}, 섞기 {aug}, 말소리 깎기 가중 {a.asym}, bf16 {a.amp}", flush=True)

    # 고정 검증 묶음: SNR 6가지 × 40개, 6초 (run1과 같은 것) + 전화 음질 묶음(기록만, SNR 6가지 × 20개)
    vr, vg = np.random.default_rng(123), torch.Generator(dev).manual_seed(123)
    VX, VS = [], []
    for snr in (-5, 0, 5, 10, 15, 20):
        x, s = make_batch(val, vr, vg, 40, 6 * SR, dev, snr=[snr] * 40)
        VX.append(x); VS.append(s)
    VX, VS = torch.cat(VX), torch.cat(VS)
    base = si_sdr(VX, VS)
    PX, PS = [], []
    for snr in (-5, 0, 5, 10, 15, 20):
        x, s = make_batch(val, vr, vg, 20, 6 * SR, dev, snr=[snr] * 20, aug=dict(babble=0.10, phone=1.0))
        PX.append(x); PS.append(s)
    PX, PS = torch.cat(PX), torch.cat(PS)
    pbase = si_sdr(PX, PS)

    # 상황 시험(val 화자·잡음): 잡음 9 × 경로 6 × SNR 0·10dB × 4개, 4초
    nc, nh = len(SC.CATS), len(SC.CHANS)
    SX, SS = [], []
    if a.scenes > 0:
        for c in range(nc):
            for h in range(nh):
                for k, snr in enumerate((0, 10)):
                    sd_ = 500 + c * 100 + h * 10 + k
                    x, s, _, _ = SC.make_scene_batch(val, np.random.default_rng(sd_), torch.Generator(dev).manual_seed(sd_), 4, 4 * SR, dev,
                                                     colored, hum, cat=c, chan=h, snr=snr)
                    SX.append(x); SS.append(s)
        SX, SS = torch.stack(SX), torch.stack(SS)                      # [108, 4, L]
        sbase = si_sdr(SX.flatten(0, 1), SS.flatten(0, 1)).view(SX.shape[:2])
        print(f"상황 시험 {SX.shape[0] * SX.shape[1]}개(잡음 {nc} × 경로 {nh} × SNR 2 × 4)", flush=True)
    weights = ([1.0] * nc, [1.0] * nh)

    net = ds.DnNet(**cfg).to(dev)
    if a.init and not os.path.exists(os.path.join(out, "last.pt")):
        net.load_state_dict(torch.load(a.init, map_location=dev, weights_only=False)["model"])
        print(f"가중치 가져옴: {a.init}", flush=True)
    print(f"파라미터 {sum(p.numel() for p in net.parameters()) / 1e6:.2f}M", flush=True)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=1e-4)
    warm = 1000
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda k: min(1, (k + 1) / warm) * (0.02 + 0.98 * 0.5 * (1 + math.cos(math.pi * min(1, k / a.steps)))))
    step, best = 0, -1e9
    ck = os.path.join(out, "last.pt")
    if os.path.exists(ck):                                   # 이어서 학습
        st = torch.load(ck, map_location=dev, weights_only=False)
        net.load_state_dict(st["model"]); opt.load_state_dict(st["opt"]); sched.load_state_dict(st["sched"])
        step, best = st["step"], st["best"]
        weights = st.get("weights", weights)
        print(f"이어서: {step}걸음, best {best:.2f}", flush=True)
    rng, g = np.random.default_rng(a.seed + step), torch.Generator(dev).manual_seed(a.seed + step)
    L = int(a.sec * SR)
    log = open(os.path.join(out, "log.tsv"), "a", encoding="utf-8")
    t0, run = time.time(), 0.0
    while step < a.steps:
        net.train()
        if a.scenes > 0 and rng.random() < a.scenes:
            x, s, _, _ = SC.make_scene_batch(train, rng, g, a.bs, L, dev, colored, hum, weights=weights)
        else:
            x, s = make_batch(train, rng, g, a.bs, L, dev, aug=aug)
        X, S = ds.stft(x), ds.stft(s)
        opt.zero_grad(set_to_none=True)
        loss = 0.0
        for Xc, Sc in zip(X.chunk(a.accum), S.chunk(a.accum)):    # --accum k: 배치를 k번에 나눠 계산(GPU 메모리 1/k, 결과는 같음)
            with torch.autocast("cuda", dtype=torch.bfloat16, enabled=a.amp):
                Yc, _ = net(Xc)
            lc = spec_loss(Yc, Sc, asym=a.asym) * (Xc.shape[0] / X.shape[0])
            lc.backward()
            loss = loss + lc.detach()
        gn = torch.nn.utils.clip_grad_norm_(net.parameters(), 3.0)
        if torch.isfinite(gn):
            opt.step()
        sched.step(); step += 1
        run = 0.98 * run + 0.02 * loss.item() if step > 1 else loss.item()
        if step % 25 == 0:
            release_cache(train)                                       # 25걸음(약 15초)마다: 쌓이는 양 0.3GB 안팎
        if step % 200 == 0:
            gm = f" GPU {torch.cuda.memory_allocated() / 2**30:.1f}/{torch.cuda.memory_reserved() / 2**30:.1f}GB" if torch.cuda.is_available() else ""
            print(f"{step} loss {run:.5f} lr {sched.get_last_lr()[0]:.2e} {(time.time() - t0) / 200 * 1000:.0f}ms/걸음{gm}", flush=True)
            t0 = time.time()
        if step % a.val_every == 0 or step == a.steps:
            net.eval()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()                               # Windows는 GPU에 잡아 둔 메모리도 시스템 commit에 잡힘(12/14 commit 97%로 멈춤)
            with torch.no_grad():
                ys, vl = [], 0.0
                VC = 10                                                # 검증 묶음 크기(40이면 큰 모델에서 GPU 순간 사용이 커져 commit 98%까지)
                for i in range(0, len(VX), VC):
                    Y, _ = net(ds.stft(VX[i:i + VC]))
                    vl += spec_loss(Y, ds.stft(VS[i:i + VC])).item() / (len(VX) // VC)
                    ys.append(ds.istft(Y, VX.shape[1]))
                imp = si_sdr(torch.cat(ys), VS) - base
                pys = [ds.istft(net(ds.stft(PX[i:i + VC]))[0], PX.shape[1]) for i in range(0, len(PX), VC)]
                pm = (si_sdr(torch.cat(pys), PS) - pbase).mean().item()
            per = " ".join(f"{snr}dB:{imp[k * 40:(k + 1) * 40].mean():+.1f}" for k, snr in enumerate((-5, 0, 5, 10, 15, 20)))
            m = imp.mean().item()
            sline, score = "", m
            if a.scenes > 0:
                with torch.no_grad():
                    simp = torch.stack([si_sdr(ds.istft(net(ds.stft(SX[i]))[0], SX.shape[2]), SS[i]) for i in range(SX.shape[0])]) - sbase
                M = simp.mean(1).view(nc, nh, 2).cpu().double().numpy()
                cm, hm = M.mean((1, 2)), M.mean((0, 2))
                smean, sbot = float(M.mean()), float(np.sort(M.ravel())[:max(1, M.size // 10)].mean())
                score = (smean + sbot) / 2
                if a.rebalance:
                    def rew(v, n):
                        z = (v - v.mean()) / (v.std() + 0.5)
                        w = 0.5 / n + 0.5 * np.exp(-z) / np.exp(-z).sum()
                        w = np.minimum(w, 3.0 / n)
                        return [round(float(v_), 3) for v_ in w / w.sum() * n]
                    weights = (rew(cm, nc), rew(hm, nh))
                sline = f" | 상황 시험 평균 {smean:+.2f} 아래10% {sbot:+.2f}dB"
                with open(os.path.join(out, "scenes_val.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(dict(step=step, mean=smean, bottom10=sbot, score=score,
                                            cats=dict(zip(SC.CATS, map(float, cm))), chans=dict(zip(SC.CHANS, map(float, hm))),
                                            weights=dict(cats=dict(zip(SC.CATS, weights[0])), chans=dict(zip(SC.CHANS, weights[1]))),
                                            matrix=M.round(3).tolist()), ensure_ascii=False) + "\n")
                print("  종류별 " + " ".join(f"{k}:{v:+.1f}" for k, v in zip(SC.CATS, cm)), flush=True)
                print("  경로별 " + " ".join(f"{k}:{v:+.1f}" for k, v in zip(SC.CHANS, hm)), flush=True)
                if a.rebalance:
                    print(f"  다음 뽑는 비율(고르게=1) 종류 {weights[0]} 경로 {weights[1]}", flush=True)
            print(f"[val {step}] loss {vl:.5f} SI-SDR 개선 {m:+.2f}dB ({per}) | 전화 음질 {pm:+.2f}dB{sline}", flush=True)
            log.write(f"{step}\t{run:.5f}\t{vl:.5f}\t{m:.3f}\t{per}\t{pm:.3f}" + (f"\t{smean:.3f}\t{sbot:.3f}" if a.scenes > 0 else "") + "\n"); log.flush()
            sd = {"model": net.state_dict(), "cfg": cfg, "step": step, "val_sisdri": m, "val_phone": pm, "score": score}
            m = score
            if m > best:
                best = m
                torch.save(sd, os.path.join(out, "best.pt"))
            torch.save({**sd, "opt": opt.state_dict(), "sched": sched.state_dict(), "best": best, "weights": weights}, ck)
            if torch.cuda.is_available():
                torch.cuda.empty_cache()                               # 검증 때 커진 GPU 예약을 놓음
    print(f"끝: best {'상황 점수' if a.scenes > 0 else 'SI-SDR 개선'} {best:+.2f}dB → {os.path.join(out, 'best.pt')}", flush=True)


if __name__ == "__main__":
    main()
