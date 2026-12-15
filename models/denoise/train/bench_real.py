"""실제 녹음 시험(run4, 12/14): 학습에 안 쓴 test 화자 + 실제 잡음·방 울림(prepare_ext.py의 test 몫).

잡음 3종(MUSAN 잡음, MUSAN 음악, 방 전체 잡음) × 울림(없음, 실제·모의 방 울림) × SNR 0·10dB × 8개(4초) = 96개.
(RIRS_NOISES 점 잡음은 MUSAN 잡음과 같은 녹음이라 prepare_ext.py에서 뺌)
울림이 있으면 말소리만 방 울림을 거치고 정답은 직접음+50ms(잡음은 이미 실제 방에서 녹음된 것). 칸마다 SI-SDR 개선.
세트는 처음 한 번 만들어 DN_DATA/bench/real_test.pt에 저장. 결과는 bench/real.jsonl.
실행: python -I -X utf8 bench_real.py --name run3 --ckpt <best.pt> [--ext D:/cushion_denoise/data_ext]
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

KINDS = ["MUSAN 잡음", "MUSAN 음악", "방 전체 잡음"]
KIND_IDS = [0, 1, 3]                                  # prepare_ext.py의 종류 번호
REVS = ["울림 없음", "실제·모의 방 울림"]
SNRS, N, L = (0, 10), 8, 4 * S.SR
SETS = os.path.join(T.DN, "bench", "real_test.pt")


def build(ext_dir):
    bank, ext = T.Bank("test", min_snr=0, mmap=True), S.ExtBank(ext_dir, "test")
    xs, ss = [], []
    for k in range(len(KINDS)):
        for v in range(len(REVS)):
            for j, snr in enumerate(SNRS):
                seed = 3000 + k * 100 + v * 10 + j
                rng = np.random.default_rng(seed)
                s = torch.from_numpy(bank.speech(rng, N, L))
                s = s - s.mean(1, keepdim=True)
                n = torch.from_numpy(ext.noise(rng, N, L, [KIND_IDS[k]]))
                tgt = s
                if v == 1:
                    h, early = ext.rirs(rng, N, 12000, "cpu")
                    s, tgt = S.fftconv(s, h), S.fftconv(s, early)
                n = S.unit(n + 1e-6 * torch.randn(N, L, generator=torch.Generator().manual_seed(seed)))
                n = n * (S.active_rms(s) / 10 ** (snr / 20))[:, None]
                gain = 10 ** (torch.from_numpy(rng.uniform(-35, -15, N)).float() / 20) / S.active_rms(s)
                x, tgt = (s + n) * gain[:, None], tgt * gain[:, None]
                pk = x.abs().amax(1)
                sc = torch.where(pk > 0.99, 0.99 / pk, torch.ones_like(pk))[:, None]
                xs.append(x * sc); ss.append(tgt * sc)
    sets = dict(x=torch.stack(xs), s=torch.stack(ss))
    os.makedirs(os.path.dirname(SETS), exist_ok=True)
    torch.save(sets, SETS)
    return sets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--step", type=int, default=-1)
    ap.add_argument("--ckpt")
    ap.add_argument("--df3", action="store_true")
    ap.add_argument("--ext", default=os.path.join(T.DN, "data_ext"))
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--out", default=os.path.join(T.DN, "bench", "real.jsonl"))
    a = ap.parse_args()
    sets = torch.load(SETS) if os.path.exists(SETS) else build(a.ext)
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
    M = np.zeros((len(KINDS), len(REVS), len(SNRS)))
    for i in range(sets["x"].shape[0]):
        x, s = sets["x"][i], sets["s"][i]
        imp = (T.si_sdr(enh(x).cpu(), s) - T.si_sdr(x, s)).mean().item()
        k, rest = divmod(i, len(REVS) * len(SNRS))
        v, j = divmod(rest, len(SNRS))
        M[k, v, j] = imp
    res = dict(name=a.name, step=a.step, time=time.strftime("%Y-%m-%d %H:%M"), overall=float(M.mean()),
               kinds=dict(zip(KINDS, map(float, M.mean((1, 2))))), revs=dict(zip(REVS, map(float, M.mean((0, 2))))),
               snr=dict(zip(map(str, SNRS), map(float, M.mean((0, 1))))), matrix=M.round(3).tolist(), sec=round(time.time() - t0, 1))
    with open(a.out, "a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    print(f"{a.name}: 실제 녹음 전체 {res['overall']:+.2f}dB | " + " | ".join(f"{k} {v:+.1f}" for k, v in res["kinds"].items())
          + " | " + " | ".join(f"{k} {v:+.1f}" for k, v in res["revs"].items()), flush=True)
    if a.df3:
        d.close()


if __name__ == "__main__":
    main()
