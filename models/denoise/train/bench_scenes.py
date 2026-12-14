"""상황별 시험표: 잡음 9종 × 통화 경로 6종 × SNR(0·10dB) × 6개(4초) = 648개. 칸마다 SI-SDR 개선(정답 = scenes.py 정답).

세트는 처음 한 번 test 화자·test 잡음으로 만들어 D:/cushion_denoise/bench/scenes_test.pt에 저장(모든 모델이 같은 소리).
결과는 bench/scenes.jsonl에 한 줄씩: matrix[잡음][경로][SNR], 종류별·경로별 평균, 전체, 가장 약한 칸.
실행: python -I -X utf8 bench_scenes.py --name run1 --ckpt ../dn.pt [--device cpu]
      python -I -X utf8 bench_scenes.py --name DF3 --df3
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import numpy as np  # noqa: E402
import torch  # noqa: E402

import denoise_stream as ds  # noqa: E402
import scenes as S  # noqa: E402
import train as T  # noqa: E402

SNRS, N = (0, 10), 6
SETS = os.path.join(T.DN, "bench", "scenes_test.pt")


def build():
    bank = T.Bank("test", min_snr=0, mmap=True)
    xs, ss = [], []
    for c in range(len(S.CATS)):
        for h in range(len(S.CHANS)):
            for k, snr in enumerate(SNRS):
                seed = 1000 + c * 100 + h * 10 + k
                rng, g = np.random.default_rng(seed), torch.Generator("cpu").manual_seed(seed)
                x, s, _, _ = S.make_scene_batch(bank, rng, g, N, 4 * S.SR, "cpu", T.colored, T.hum, cat=c, chan=h, snr=snr)
                xs.append(x); ss.append(s)
    sets = dict(x=torch.stack(xs), s=torch.stack(ss))          # [9*6*2, N, L]
    os.makedirs(os.path.dirname(SETS), exist_ok=True)
    torch.save(sets, SETS)
    return sets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--step", type=int, default=-1)
    ap.add_argument("--ckpt")
    ap.add_argument("--df3", action="store_true")
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--out", default=os.path.join(T.DN, "bench", "scenes.jsonl"))
    a = ap.parse_args()
    sets = torch.load(SETS) if os.path.exists(SETS) else build()
    t0 = time.time()
    if a.df3:
        from df3_client import DF3
        d = DF3()
        enh = d.batch
    else:
        dn = ds.Denoiser(a.ckpt, device=a.device)

        @torch.no_grad()
        def enh(x):
            return ds.istft(dn.net(ds.stft(x.to(a.device)))[0], x.shape[1]).cpu()
    nc, nh = len(S.CATS), len(S.CHANS)
    M = np.zeros((nc, nh, len(SNRS)))
    for i in range(sets["x"].shape[0]):
        x, s = sets["x"][i], sets["s"][i]
        y = enh(x).cpu()
        imp = (T.si_sdr(y, s) - T.si_sdr(x, s)).mean().item()
        c, rest = divmod(i, nh * len(SNRS))
        h, k = divmod(rest, len(SNRS))
        M[c, h, k] = imp
    cat_m, chan_m = M.mean((1, 2)), M.mean((0, 2))
    wc, wh, wk = np.unravel_index(M.argmin(), M.shape)
    res = dict(name=a.name, step=a.step, time=time.strftime("%Y-%m-%d %H:%M"), overall=float(M.mean()),
               cats=dict(zip(S.CATS, map(float, cat_m))), chans=dict(zip(S.CHANS, map(float, chan_m))),
               snr=dict(zip(map(str, SNRS), map(float, M.mean((0, 1))))),
               worst=dict(cat=S.CATS[wc], chan=S.CHANS[wh], snr=SNRS[wk], db=float(M[wc, wh, wk])),
               bottom10=float(np.sort(M.ravel())[:max(1, M.size // 10)].mean()),
               matrix=M.round(3).tolist(), sec=round(time.time() - t0, 1))
    with open(a.out, "a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    print(f"{a.name}: 전체 {res['overall']:+.2f}dB, 아래 10% 칸 {res['bottom10']:+.2f}dB, 가장 약한 칸 {res['worst']}", flush=True)
    print("  종류별 " + " | ".join(f"{k} {v:+.1f}" for k, v in res["cats"].items()), flush=True)
    print("  경로별 " + " | ".join(f"{k} {v:+.1f}" for k, v in res["chans"].items()), flush=True)
    if a.df3:
        d.close()


if __name__ == "__main__":
    main()
