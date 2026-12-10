"""kNN-VC 보코더(HiFi-GAN, 영어 LibriSpeech로 학습)를 한국어 음성으로 미세 조정한다.

입력: WavLM-Large 6층 특징(발화 전체로 계산) → 출력: 16kHz 음성. 구조·크기는 그대로라 실시간 처리 속도도 같다.
공개된 체크포인트에는 생성기만 있어서, 판별기(MPD·MSD)는 새로 만들어
  1단계: 생성기를 고정하고 판별기만 WARM 단계 학습
  2단계: 둘을 함께 낮은 학습률로 미세 조정 (손실은 원 학습 코드와 같음: 멜 L1×45 + 특징 일치 + 적대 손실)
검증: 따로 떼어 둔 발화의 멜 L1(낮을수록 원음에 가까움). 0단계(영어 보코더 그대로) 값과 비교해 가장 좋은 것을 저장.
중간 저장(last.pt)이 있으면 이어서 학습한다(Colab 세션이 끊겨도 됨).

환경 변수: VOC_DATA(wav 폴더), VOC_OUT(저장 폴더), VOC_STEPS, VOC_WARM, VOC_EVAL, VOC_BATCH, VOC_MAXFILES(시험용)
  VOC_PHONE=1: 각 발화의 전화 음질 버전(8kHz·300~3400Hz·μ-law, eval_ko.py와 같은 처리)도 만들어 섞는다.
              입력은 전화 음질 음성의 특징, 목표도 전화 음질 음성 → 전화 입력을 뭉개지 않고 되살리게 한다.
  VOC_NSF=1: 음높이를 직접 입력받는 보코더(models/evc/nsf.py). 발화마다 pyworld로 F0를 뽑아 캐시에 더하고(f0),
            생성기에 (특징, F0)를 넣는다. 시작점 가중치는 그대로 이어받고 새로 붙인 음높이 경로만 0에서 시작.
  VOC_PSHIFT=1 (VOC_NSF와 함께): 발화마다 음높이를 ±1~4반음 옮긴 음성의 특징(fs)도 캐시하고, 학습 배치의 절반은 fs를 넣는다.
            목표 음성과 F0는 원래 것 → 특징 속 음높이가 틀려 있으니 F0 입력을 따라야 맞힌다(12/8: 그냥 학습하면
            음높이 경로 가중치가 다른 가중치의 1/40에 그쳐 F0를 바꿔 넣어도 출력 음높이가 안 바뀌었음).
  VOC_INIT: 생성기 시작점(예: CPU로 미세 조정한 g_ko_best.pt). 없으면 영어 보코더에서 시작.
  VOC_CONV: 변환 모델(converter_ko.pt). 주면 각 발화 특징을 변환 모델에 통과시킨 것(fc)도 저장하고,
            입력 = f + a·(fc − f), a는 0~1 무작위(검증은 실제 쓰는 0.8 고정) → 목표는 그 발화 원음.
            변환 모델이 내는 뭉개진 특징을 깨끗한 목소리로 내게 한다. VOC_DATA는 중립(차분한) 음성만 써야 한다
            (화난 음성을 목표로 두면 변환을 되돌리는 법을 배운다).
"""
import glob
import json
import os
import random
import sys
import time

import soundfile as sf
import torch
import torch.nn.functional as F
import torchaudio
import torchaudio.functional as AF

DEV = "cuda" if torch.cuda.is_available() else "cpu"
DATA, OUT = os.environ["VOC_DATA"], os.environ["VOC_OUT"]
STEPS, WARM = int(os.environ.get("VOC_STEPS", 30000)), int(os.environ.get("VOC_WARM", 2000))
EVAL, BATCH = int(os.environ.get("VOC_EVAL", 1000)), int(os.environ.get("VOC_BATCH", 16))
MAXFILES = int(os.environ.get("VOC_MAXFILES", 0))
MODE = os.environ.get("VOC_MODE", "gan")   # gan: 원 방식(GPU용) / mel: 판별기 없이 멜 L1 + 다해상도 STFT 손실(CPU용, 약 10배 빠름)
LR = float(os.environ.get("VOC_LR", 5e-5))
SEG_FR = 22                       # 원 설정 segment_size 7040 = 22프레임 × 320
HOP = 320
os.makedirs(OUT, exist_ok=True)
random.seed(0); torch.manual_seed(0)

knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device=DEV)
HUB = os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master")
sys.path.insert(0, HUB)
from hifigan.models import (Generator, MultiPeriodDiscriminator, MultiScaleDiscriminator,  # noqa: E402
                            discriminator_loss, feature_loss, generator_loss)
from hifigan.utils import AttrDict  # noqa: E402

h = AttrDict(json.load(open(os.path.join(HUB, "hifigan/config_v1_wavlm.json"))))
mel_fn = torchaudio.transforms.MelSpectrogram(sample_rate=16000, n_fft=h.n_fft, win_length=h.win_size, hop_length=HOP,
                                              center=False, power=1.0, norm="slaney", n_mels=h.num_mels,
                                              mel_scale="slaney", f_min=h.fmin, f_max=h.fmax).to(DEV)


def stft_loss(y, y_hat):
    """다해상도 STFT 손실(스펙트럼 수렴 + 로그 크기). 판별기 없이 학습할 때 소리가 뭉개지는 것을 줄인다."""
    tot = 0
    for n_fft, hop in ((512, 128), (1024, 256), (2048, 512)):
        w = torch.hann_window(n_fft, device=y.device)
        S = torch.stft(y, n_fft, hop, window=w, return_complex=True).abs().clamp(min=1e-7)
        Sh = torch.stft(y_hat, n_fft, hop, window=w, return_complex=True).abs().clamp(min=1e-7)
        tot += torch.norm(S - Sh, p="fro") / torch.norm(S, p="fro") + F.l1_loss(torch.log(S), torch.log(Sh))
    return tot / 3


def logmel(w):                    # 원 코드의 LogMelSpectrogram과 같음
    w = F.pad(w, ((h.n_fft - HOP) // 2, (h.n_fft - HOP) // 2), "reflect")
    return torch.log(torch.clamp(mel_fn(w), min=1e-5))


PHONE = bool(os.environ.get("VOC_PHONE"))


def phone(x):
    """전화 음질(8kHz·300~3400Hz·μ-law) 후 16kHz로 되돌림. eval_ko.py의 phone()과 같은 처리."""
    x = AF.resample(x, 16000, 8000)
    x = AF.lowpass_biquad(AF.highpass_biquad(x, 8000, 300.0), 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    return AF.resample(AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256), 8000, 16000)


NSF = bool(os.environ.get("VOC_NSF"))
PSHIFT = NSF and bool(os.environ.get("VOC_PSHIFT"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if NSF:
    from nsf import extract_f0, make_nsf_generator  # noqa: E402
CONV, VAL_ALPHA = None, 0.8
if os.environ.get("VOC_CONV"):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from train import Converter  # noqa: E402
    CONV = Converter().to(DEV)
    CONV.load_state_dict(torch.load(os.environ["VOC_CONV"], map_location=DEV)); CONV.eval()

def shifted_feat(x, n, key):
    """음높이를 ±1~4반음(파일마다 고정된 무작위) 옮긴 음성의 WavLM 특징, 길이 n."""
    st = random.Random(key).choice([-4, -3, -2, -1, 1, 2, 3, 4])
    with torch.inference_mode():
        xs = AF.pitch_shift(x[None].to(DEV), 16000, st)[0]
        fs = knn.get_features(xs)
    fs = fs[:n] if len(fs) >= n else torch.cat([fs, fs[-1:].expand(n - len(fs), -1)])
    return fs.cpu().half()


# ------------------------------------------------------------------ 특징 계산(한 번만, 로컬 디스크에 캐시)
wavs =sorted(glob.glob(os.path.join(DATA, "**/*.wav"), recursive=True))
if MAXFILES:
    wavs = random.Random(1).sample(wavs, MAXFILES)
FEAT = os.environ.get("VOC_FEAT", os.path.join(OUT if MAXFILES else "/content", "voc_feats"))
os.makedirs(FEAT, exist_ok=True)
items, t0 = [], time.time()
for i, p in enumerate(wavs):
    fp, pp = os.path.join(FEAT, f"{i:05d}.pt"), os.path.join(FEAT, f"{i:05d}_phone.pt")
    if NSF:                                                   # 예전 캐시에 F0가 없으면 더한다
        for path in (fp, pp) if PHONE else (fp,):
            if os.path.exists(path):
                d = torch.load(path)
                ch = False
                if "f0" not in d:
                    d["f0"] = extract_f0(d["x"].float().numpy(), len(d["f"])); ch = True
                if PSHIFT and "fs" not in d:
                    d["fs"] = shifted_feat(d["x"].float(), len(d["f"]), path); ch = True
                if ch:
                    torch.save(d, path)
    if not os.path.exists(fp) or (PHONE and not os.path.exists(pp)):
        x = torch.tensor(sf.read(p, dtype="float32")[0])
        if x.ndim > 1:
            x = x.mean(1)
        x = x[: 30 * 16000]                                   # 너무 긴 발화는 30초까지
        for path, w in ((fp, x), (pp, phone(x) if PHONE else None)):
            if w is None or os.path.exists(path):
                continue
            with torch.inference_mode():
                f = knn.get_features(w.to(DEV))
                d = {"f": f.cpu().half(), "x": w.half()}
                if CONV is not None:
                    d["fc"] = CONV(f[None].float())[0].cpu().half()
                if NSF:
                    d["f0"] = extract_f0(w.numpy(), len(f))
                if PSHIFT:
                    d["fs"] = shifted_feat(w, len(f), path)
            torch.save(d, path)
    items.append((fp, pp) if PHONE else (fp,))                # 같은 발화의 두 버전은 학습/검증 한쪽에만
    if i % 1000 == 0:
        print(f"특징 {i}/{len(wavs)} {time.time() - t0:.0f}s", flush=True)
random.Random(2).shuffle(items)
nval = max(2, len(items) // 50)
val = [f for g in items[:nval][:40] for f in g]           # PHONE이면 깨끗한 20쌍 + 전화 20쌍 꼴
train = [f for g in items[nval:] for f in g]
print(f"학습 {len(train)}개, 검증 {len(val)}개", flush=True)
del knn, CONV
torch.cuda.empty_cache() if DEV == "cuda" else None


def feat_in(d, a):
    """VOC_CONV로 만든 캐시면 변환 세기 a만큼 섞은 특징, 아니면 원래 특징."""
    f = d["f"].float()
    return f + a * (d["fc"].float() - f) if "fc" in d else f


def batch():
    X, Y, P = [], [], []
    while len(X) < BATCH:
        d = torch.load(random.choice(train))
        f, x = feat_in(d, random.random()), d["x"].float()
        if PSHIFT and random.random() < 0.5:
            f = d["fs"].float()
        T = min(len(f), len(x) // HOP)
        if T <= SEG_FR + 1:
            continue
        s = random.randint(0, T - SEG_FR - 1)
        X.append(f[s:s + SEG_FR]); Y.append(x[s * HOP:(s + SEG_FR) * HOP])
        if NSF:
            P.append(d["f0"][s:s + SEG_FR])
    f0 = torch.stack(P).to(DEV) if NSF else None
    return torch.stack(X).to(DEV), torch.stack(Y).to(DEV), f0


def gen(x, f0):
    return G(x, f0) if NSF else G(x)


# ------------------------------------------------------------------ 모델
G = (make_nsf_generator(Generator, h) if NSF else Generator(h)).to(DEV)
_strict = not NSF                                             # NSF: 음높이 경로(source·noise_convs)는 시작점에 없음
G.load_state_dict(torch.hub.load_state_dict_from_url(
    "https://github.com/bshall/knn-vc/releases/download/v0.1/prematch_g_02500000.pt", map_location=DEV)["generator"], strict=_strict)
if os.environ.get("VOC_INIT"):
    G.load_state_dict(torch.load(os.environ["VOC_INIT"], map_location=DEV)["generator"], strict=_strict)
    print("생성기 시작점:", os.environ["VOC_INIT"], flush=True)
mpd, msd = MultiPeriodDiscriminator().to(DEV), MultiScaleDiscriminator().to(DEV)
# VOC_NSF_LRX: 음높이 경로(source·noise_convs)만 학습률 배수(12/8: 1배로는 5000단계에도 가중치가 일반의 1/30, F0를 안 따름)
NSF_LRX = float(os.environ.get("VOC_NSF_LRX", 1))
_np = [p for n, p in G.named_parameters() if n.startswith(("source.", "noise_convs."))]
_bp = [p for n, p in G.named_parameters() if not n.startswith(("source.", "noise_convs."))]
opt_g = torch.optim.AdamW([{"params": _bp}, {"params": _np, "lr": LR * NSF_LRX}] if _np else G.parameters(), LR, betas=(h.adam_b1, h.adam_b2))
opt_d = torch.optim.AdamW(list(mpd.parameters()) + list(msd.parameters()), LR * 2, betas=(h.adam_b1, h.adam_b2))


@torch.no_grad()
def val_mel_l1():
    G.eval(); tot = n = 0
    for fp in val:
        d = torch.load(fp)
        f, x = feat_in(d, VAL_ALPHA).to(DEV), d["x"].float().to(DEV)
        f0 = d["f0"][None, : len(f)].to(DEV) if NSF else None
        y = gen(f[None], f0).squeeze(1)
        L = min(y.shape[-1], len(x))
        m1, m2 = logmel(y[:, :L]), logmel(x[None, :L])
        k = min(m1.shape[-1], m2.shape[-1])
        tot += F.l1_loss(m1[..., :k], m2[..., :k]).item(); n += 1
    G.train()
    return tot / n


last = os.path.join(OUT, "last.pt")
step, best, base = 0, float("inf"), None
if os.path.exists(last):
    ck = torch.load(last, map_location=DEV)
    G.load_state_dict(ck["G"]); mpd.load_state_dict(ck["mpd"]); msd.load_state_dict(ck["msd"])
    try:
        opt_g.load_state_dict(ck["opt_g"])
        if NSF_LRX != 1:
            opt_g.param_groups[1]["lr"] = LR * NSF_LRX
    except ValueError:                                         # 묶음 구성이 바뀐 예전 저장 → 생성기 최적화 상태만 새로 시작
        print("생성기 최적화 상태를 새로 시작(묶음 구성 바뀜)", flush=True)
    opt_d.load_state_dict(ck["opt_d"])
    step, best, base = ck["step"], ck["best"], ck["base"]
    print(f"이어서 학습: {step}단계부터 (시작점 {base:.4f}, 지금까지 최고 {best:.4f})", flush=True)
else:
    base = best = val_mel_l1()
    print(f"검증 멜 L1 — 시작점 그대로: {base:.4f}", flush=True)
    torch.save({"generator": G.state_dict()}, os.path.join(OUT, "g_ko_best.pt"))

G.train(); mpd.train(); msd.train()
t0 = time.time()
while step < STEPS:
    x, y, f0 = batch(); y = y[:, None]
    warm = step < WARM and MODE == "gan"
    if MODE == "mel":
        y_hat = gen(x, f0)
        loss_mel = F.l1_loss(logmel(y.squeeze(1)), logmel(y_hat.squeeze(1))) * 45
        loss_g = loss_mel + stft_loss(y.squeeze(1), y_hat.squeeze(1)) * 2
        opt_g.zero_grad(); loss_g.backward(); opt_g.step()
        loss_d = torch.zeros(())
    else:
        loss_d = None
    if MODE == "gan":
        with torch.set_grad_enabled(not warm):
            y_hat = gen(x, f0)
        # 판별기
        r_f, g_f, _, _ = mpd(y, y_hat.detach()); r_s, g_s, _, _ = msd(y, y_hat.detach())
        loss_d = discriminator_loss(r_f, g_f)[0] + discriminator_loss(r_s, g_s)[0]
        opt_d.zero_grad(); loss_d.backward(); opt_d.step()
    # 생성기(1단계에서는 고정)
    if MODE == "gan" and not warm:
        loss_mel = F.l1_loss(logmel(y.squeeze(1)), logmel(y_hat.squeeze(1))) * 45
        r_f, g_f, fm_fr, fm_fg = mpd(y, y_hat); r_s, g_s, fm_sr, fm_sg = msd(y, y_hat)
        loss_g = (generator_loss(g_f)[0] + generator_loss(g_s)[0] + feature_loss(fm_fr, fm_fg)
                  + feature_loss(fm_sr, fm_sg) + loss_mel)
        opt_g.zero_grad(); loss_g.backward(); opt_g.step()
    step += 1
    if step % int(os.environ.get("VOC_LOG", 100)) == 0:
        msg = "판별기 예열" if warm else f"멜 {loss_mel.item() / 45:.3f}"
        print(f"{step}/{STEPS} [{msg}] 판별기 손실 {loss_d.item():.3f} ({(time.time() - t0) / int(os.environ.get('VOC_LOG', 100)):.2f}s/단계)", flush=True)
        t0 = time.time()
    if step % EVAL == 0 or step == STEPS:
        v = val_mel_l1() if not warm else best
        mark = ""
        if not warm and v < best:
            best = v; mark = " ← 최고, 저장"
            torch.save({"generator": G.state_dict()}, os.path.join(OUT, "g_ko_best.pt"))
        torch.save({"G": G.state_dict(), "mpd": mpd.state_dict(), "msd": msd.state_dict(), "opt_g": opt_g.state_dict(),
                    "opt_d": opt_d.state_dict(), "step": step, "best": best, "base": base}, last)
        if not warm:
            print(f"== {step}단계 검증 멜 L1 {v:.4f} (시작점 {base:.4f}, {(base - v) / base:+.1%} 개선){mark}", flush=True)
print(f"끝. 최고 검증 멜 L1 {best:.4f} (시작점 {base:.4f}) → {os.path.join(OUT, 'g_ko_best.pt')}", flush=True)
