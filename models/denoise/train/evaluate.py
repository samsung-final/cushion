"""잡음 제거 모델 평가.

A. 합성 시험(학습에 안 쓴 화자·잡음): Zeroth test 10명 + test 잡음(DEMAND 끝 15%, MS-SNSD noise_test 절반),
   SNR -5·0·5·10·15·20dB × 50개(6초, 고정 시드). SI-SDR, ESTOI, DNSMOS(SIG 말소리 품질 / BAK 배경 조용함 / OVRL 전체).
   깨끗한 음성만 넣었을 때 얼마나 그대로 나오는지(SI-SDR)도 잰다(말소리를 망가뜨리지 않는지).
B. 욕설 필터에 주는 영향(demo 폴더 6개): 원음의 묵음 조각을 기준으로,
   원음·잡음 섞은 소리(test 잡음, SNR 0·5·10dB)를 잡음 제거 없이/있게 욕설 필터(rate=5, simulate)에 넣어
   기준 조각을 얼마나 가리는지(가림률)와 기준 밖(앞뒤 한 조각 여유)을 잘못 가리는지(오가림 조각 수)를 센다.
C. 속도: push 조각당 시간(GPU·CPU).

실행: python -I -X utf8 evaluate.py [--ckpt 경로] [--out 폴더] [--no-kws]
"""
import argparse
import json
import os
import sys
import time

DN = os.environ.get("DN_DATA", "D:/cushion_denoise")
KWS_RATE = int(os.environ.get("KWS_RATE", 5))
HERE = os.path.dirname(os.path.abspath(__file__))
PACK = os.environ.get("CUSHION_PACK", os.path.dirname(os.path.dirname(HERE)))   # 시연 팩 폴더(filter/·voice/·demo/). 저장소에서는 CUSHION_PACK=<팩>
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.append(os.path.join(DN, "pylib"))
os.environ.setdefault("TORCH_HOME", os.path.join(PACK, "torch_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
import numpy as np  # noqa: E402
import onnxruntime as ort  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402
from pystoi import stoi  # noqa: E402

import denoise_stream as ds  # noqa: E402
from train import Bank, make_batch, si_sdr  # noqa: E402

SR, SNRS = 16000, (-5, 0, 5, 10, 15, 20)


class DNSMOS:
    """Microsoft DNSMOS P.835(sig_bak_ovr.onnx), dnsmos_local.py와 같은 계산(9.01초 창, 1초 간격, 짧으면 반복)."""

    def __init__(self):
        self.s = ort.InferenceSession(os.path.join(DN, "dnsmos/sig_bak_ovr.onnx"), providers=["CPUExecutionProvider"])
        self.inp = self.s.get_inputs()[0].name
        self.p = [np.poly1d([-0.08397278, 1.22083953, 0.0052439]), np.poly1d([-0.13166888, 1.60915514, -0.39604546]),
                  np.poly1d([-0.06766283, 1.11546468, 0.04602535])]

    def __call__(self, x):
        L = int(9.01 * SR)
        x = np.asarray(x, np.float32)
        while len(x) < L:
            x = np.concatenate([x, x])
        out = []
        for i in range(int(np.floor(len(x) / SR) - 9.01) + 1):
            seg = x[i * SR:i * SR + L]
            if len(seg) < L:
                continue
            raw = self.s.run(None, {self.inp: seg[None]})[0][0]
            out.append([p(v) for p, v in zip(self.p, raw)])
        return np.mean(out, 0)                                   # SIG, BAK, OVRL


def synthetic(dn, mos, out, n=50):
    bank = Bank("test", min_snr=0)
    rng, g = np.random.default_rng(7), torch.Generator("cuda").manual_seed(7)
    rows, ex = [], {}
    for snr in SNRS:
        x, s = make_batch(bank, rng, g, n, 6 * SR, "cuda", snr=[snr] * n)
        with torch.no_grad():
            y = ds.istft(dn.net(ds.stft(x))[0], x.shape[1])
        si_n, si_y = si_sdr(x, s).cpu().numpy(), si_sdr(y, s).cpu().numpy()
        x, s, y = x.cpu().numpy(), s.cpu().numpy(), y.cpu().numpy()
        for i in range(n):
            rows.append(dict(snr=snr, si_noisy=float(si_n[i]), si_enh=float(si_y[i]),
                             estoi_noisy=stoi(s[i], x[i], SR, extended=True), estoi_enh=stoi(s[i], y[i], SR, extended=True),
                             **{f"{k}_noisy": float(v) for k, v in zip(("sig", "bak", "ovrl"), mos(x[i]))},
                             **{f"{k}_enh": float(v) for k, v in zip(("sig", "bak", "ovrl"), mos(y[i]))},
                             **{f"{k}_clean": float(v) for k, v in zip(("sig", "bak", "ovrl"), mos(s[i]))}))
        for i in range(3):                                       # 들어 볼 예시
            sc = 0.9 / max(np.abs(x[i]).max(), np.abs(y[i]).max())
            for tag, w in (("noisy", x[i]), ("enh", y[i]), ("clean", s[i])):
                sf.write(os.path.join(out, "examples", f"snr{snr:+d}_{i}_{tag}.wav"), w * sc, SR)
        print(f"  SNR {snr:+d}dB 끝", flush=True)
    # 깨끗한 음성만 넣었을 때
    s = torch.from_numpy(bank.speech(rng, 100, 6 * SR)).cuda()
    s = s * (10 ** ((-42 + 30 * torch.rand(100, generator=g, device="cuda")) / 20) / s.pow(2).mean(1).sqrt())[:, None]
    with torch.no_grad():
        y = ds.istft(dn.net(ds.stft(s))[0], s.shape[1])
    clean_pass = si_sdr(y, s).cpu().numpy()
    return rows, clean_pass


def kws_part(dn, out):
    sys.path.insert(0, os.path.join(PACK, "filter"))
    from kws_stream import KwsFilter
    kws = KwsFilter(rate=KWS_RATE)                                   # v4 필터는 팀 확정 10(KWS_RATE=10)
    bank = Bank("test", min_snr=0)
    demo = os.path.join(PACK, "demo")
    files = sorted(f for f in os.listdir(demo) if f.endswith(".wav"))
    rng = np.random.default_rng(11)
    res, spans = [], {}

    def muted(x):
        z, _, _ = kws.simulate(x)
        return z >= kws.th

    for f in files:
        x = sf.read(os.path.join(demo, f), dtype="float32")[0]
        ref = muted(x)
        near = np.convolve(ref.astype(float), np.ones(3), "same") > 0       # 기준 조각 앞뒤 한 조각까지는 오가림으로 안 셈
        spans[f] = np.flatnonzero(ref).tolist()

        def score(m):
            return dict(hit=int((m & ref).sum()), ref=int(ref.sum()), false=int((m & ~near).sum()))

        res.append(dict(file=f, cond="원음", snr=None, raw=score(ref), dn=score(muted(dn.enhance(x)))))
        for snr in (10, 5, 0):
            for k in range(4):                                  # 잡음 4종류(무작위 test 잡음)
                nz = bank.noise(rng, 1, len(x))[0]
                act = x[:len(x) // 320 * 320].reshape(-1, 320)
                e = (act ** 2).mean(1)
                lvl = np.sqrt(e[e >= e.max() * 1e-4].mean())
                xn = x + nz / (np.sqrt((nz ** 2).mean()) + 1e-9) * lvl / 10 ** (snr / 20)
                xn = xn / max(1.0, np.abs(xn).max() / 0.99)
                res.append(dict(file=f, cond="잡음", snr=snr, raw=score(muted(xn)), dn=score(muted(dn.enhance(xn)))))
                if k == 0:
                    sf.write(os.path.join(out, "examples", f"demo_{os.path.splitext(f)[0]}_snr{snr}_noisy.wav"), xn, SR)
                    sf.write(os.path.join(out, "examples", f"demo_{os.path.splitext(f)[0]}_snr{snr}_dn.wav"), dn.enhance(xn), SR)
        print(f"  {f}: 기준 묵음 조각 {spans[f]}", flush=True)
    return res, spans


def speed(ckpt):
    r = {}
    for dev in ("cuda", "cpu"):
        d = ds.Denoiser(ckpt, device=dev)
        c = d.new_call()
        x = (np.random.default_rng(0).standard_normal(3840) * 0.05).astype(np.float32)
        for _ in range(5):
            c.push(x)
        ts = []
        for _ in range(50):
            t = time.perf_counter(); c.push(x); ts.append(time.perf_counter() - t)
        r[dev] = float(np.median(ts) * 1000)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(os.path.dirname(HERE), "dn.pt"))
    ap.add_argument("--out", default=os.path.join(DN, "eval"))
    ap.add_argument("--no-kws", action="store_true")
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "examples"), exist_ok=True)
    dn = ds.Denoiser(a.ckpt, device="cuda")
    mos = DNSMOS()
    print("A. 합성 시험", flush=True)
    rows, clean_pass = synthetic(dn, mos, a.out)
    rep = {"ckpt": a.ckpt, "synthetic": rows, "clean_pass_sisdr": clean_pass.tolist(), "speed_ms": speed(a.ckpt)}
    if not a.no_kws:
        print("B. 욕설 필터 영향", flush=True)
        rep["kws"], rep["kws_ref"] = kws_part(dn, a.out)
    json.dump(rep, open(os.path.join(a.out, "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print("\n[A] 합성 시험 (평균)  SNR | SI-SDR 잡음→제거 | ESTOI | DNSMOS OVRL (깨끗한 원음) | SIG | BAK")
    for snr in SNRS + ("전체",):
        rs = [r for r in rows if snr == "전체" or r["snr"] == snr]
        m = lambda k: np.mean([r[k] for r in rs])  # noqa: E731
        print(f"  {str(snr):>4} | {m('si_noisy'):6.2f} → {m('si_enh'):6.2f} ({m('si_enh') - m('si_noisy'):+.2f}) | "
              f"{m('estoi_noisy'):.3f} → {m('estoi_enh'):.3f} | {m('ovrl_noisy'):.2f} → {m('ovrl_enh'):.2f} ({m('ovrl_clean'):.2f}) | "
              f"{m('sig_noisy'):.2f} → {m('sig_enh'):.2f} | {m('bak_noisy'):.2f} → {m('bak_enh'):.2f}")
    print(f"  깨끗한 음성만 넣었을 때 출력 SI-SDR: 중앙값 {np.median(clean_pass):.1f}dB, 하위 10% {np.percentile(clean_pass, 10):.1f}dB")
    print(f"[C] 속도 push 조각당: GPU {rep['speed_ms']['cuda']:.1f}ms, CPU {rep['speed_ms']['cpu']:.1f}ms")
    if "kws" in rep:
        print(f"\n[B] 욕설 필터(rate={os.environ.get('KWS_RATE', 5)}): 기준 조각 가림 / 오가림 조각  (잡음 제거 없이 → 있게)")
        for cond, snr in (("원음", None), ("잡음", 10), ("잡음", 5), ("잡음", 0)):
            rs = [r for r in rep["kws"] if r["cond"] == cond and r["snr"] == snr]
            t = lambda k, f: sum(r[k][f] for r in rs)  # noqa: E731
            print(f"  {cond}{'' if snr is None else f' SNR {snr}dB'}: 가림 {t('raw', 'hit')}/{t('raw', 'ref')} → {t('dn', 'hit')}/{t('dn', 'ref')}, "
                  f"오가림 {t('raw', 'false')} → {t('dn', 'false')}  (시험 {len(rs)}개)")


if __name__ == "__main__":
    main()
