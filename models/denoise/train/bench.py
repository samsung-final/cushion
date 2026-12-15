"""학습 중 체크포인트 빠른 벤치(매번 같은 고정 시험 세트, 1~2분). 결과는 jsonl에 한 줄씩 붙임.

세트(처음 한 번 만들어 D:/cushion_denoise/bench/sets.pt에 저장):
  syn    합성 300개 = evaluate.py·review.py와 같은 것(test 화자·잡음, SNR -5~20dB × 50, 6초)
  phone  전화 음질 120개(대역 200~350 ~ 3300~3800Hz, 절반 μ-law, SNR 6단계 × 20)
  speech 말소리 같은 잡음 0dB 96개(MS-SNSD test의 웅성거림·이웃 소리·안내 방송 10개 + 합성 웅성거림, 8개씩)
지표: SI-SDR 개선(syn SNR별·전체, phone, speech), syn 앞 20개씩(120개)의 ESTOI와 DNSMOS(-26dBFS로 맞춤).

실행: python -I -X utf8 bench.py --name run2 --step 12000 --ckpt last.pt [--out jsonl]
      python -I -X utf8 bench.py --name DF3 --df3
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evaluate as ev  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
from pystoi import stoi  # noqa: E402

import denoise_stream as ds  # noqa: E402
import train as T  # noqa: E402
from review import mix, norm26  # noqa: E402

SR, DEV, SNRS = 16000, "cuda", (-5, 0, 5, 10, 15, 20)
SETS = os.path.join(T.DN, "bench", "sets.pt")


def build():
    bank = T.Bank("test", min_snr=0)
    L = 6 * SR
    rng, g = np.random.default_rng(7), torch.Generator(DEV).manual_seed(7)       # evaluate.py와 같은 순서
    xs, ss = zip(*[T.make_batch(bank, rng, g, 50, L, DEV, snr=[snr] * 50) for snr in SNRS])
    rng, g = np.random.default_rng(21), torch.Generator(DEV).manual_seed(21)
    px, ps = zip(*[T.make_batch(bank, rng, g, 20, L, DEV, snr=[snr] * 20, aug=dict(babble=0.10, phone=1.0)) for snr in SNRS])
    names = json.load(open(os.path.join(T.DATA, "noise_test_names.json"), encoding="utf-8"))
    rng, g = np.random.default_rng(31), torch.Generator(DEV).manual_seed(31)
    bx, bs = [], []
    for fi, name in enumerate(names):
        if not any(k in name for k in ("Babble", "Neighbor", "AirportAnnouncements")):
            continue
        st, ln = bank.nidx[fi]
        seg = np.tile(bank.nz[st:st + ln].astype(np.float32) / 32768, L // ln + 2)
        nz = np.stack([seg[o:o + L] for o in rng.integers(0, len(seg) - L, 8)])
        x, s = mix(torch.from_numpy(bank.speech(rng, 8, L)).to(DEV), torch.from_numpy(nz).to(DEV), 0)
        bx.append(x); bs.append(s)
    x, s = mix(torch.from_numpy(bank.speech(rng, 8, L)).to(DEV), torch.from_numpy(sum(bank.speech(rng, 8, L) for _ in range(5))).to(DEV), 0)
    bx.append(x); bs.append(s)
    sets = {k: torch.cat(v).cpu() for k, v in dict(syn_x=xs, syn_s=ss, phone_x=px, phone_s=ps, speech_x=bx, speech_s=bs).items()}
    os.makedirs(os.path.dirname(SETS), exist_ok=True)
    torch.save(sets, SETS)
    return sets


def run(enh, x, bs=10):
    return torch.cat([enh(x[i:i + bs].to(DEV)).cpu() for i in range(0, len(x), bs)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--step", type=int, default=-1)
    ap.add_argument("--ckpt")
    ap.add_argument("--df3", action="store_true")
    ap.add_argument("--out", default=os.path.join(T.DN, "bench", "bench.jsonl"))
    a = ap.parse_args()
    sets = torch.load(SETS) if os.path.exists(SETS) else build()
    t0 = time.time()
    if a.df3:
        from df3_client import DF3
        d = DF3()
        enh = d.batch
    else:
        dn = ds.Denoiser(a.ckpt, device=DEV)

        @torch.no_grad()
        def enh(x):
            return ds.istft(dn.net(ds.stft(x))[0], x.shape[1])
    res = dict(name=a.name, step=a.step, time=time.strftime("%Y-%m-%d %H:%M"))
    for k in ("syn", "phone", "speech"):
        x, s = sets[f"{k}_x"], sets[f"{k}_s"]
        y = run(enh, x)
        imp = (T.si_sdr(y, s) - T.si_sdr(x, s)).numpy()
        res[k] = float(imp.mean())
        if k == "syn":
            res["syn_snr"] = {str(snr): float(imp[i * 50:(i + 1) * 50].mean()) for i, snr in enumerate(SNRS)}
            res["syn_out"] = float(T.si_sdr(y, s).mean())
            sub = [i * 50 + j for i in range(6) for j in range(20)]
            yy, ss = y.numpy(), s.numpy()
            res["estoi"] = float(np.mean([stoi(ss[i], yy[i], SR, extended=True) for i in sub]))
            mos = ev.DNSMOS()
            mm = np.mean([mos(norm26(yy[i])) for i in sub], 0)
            res["sig"], res["bak"], res["ovrl"] = (float(v) for v in mm)
    res["sec"] = round(time.time() - t0, 1)
    with open(a.out, "a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    print(json.dumps(res, ensure_ascii=False), flush=True)
    if a.df3:
        d.close()


if __name__ == "__main__":
    main()
