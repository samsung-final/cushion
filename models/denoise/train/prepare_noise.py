"""잡음 준비: DEMAND(17곳, 16kHz, 1번 마이크) + MS-SNSD(noise_train / noise_test) → int16 한 줄 배열 + 목록.

나누기(같은 녹음이 학습과 시험에 함께 들어가지 않게):
  DEMAND: 곳마다 시간으로 앞 75% train, 다음 10% val, 끝 15% test
  MS-SNSD: noise_train → train, noise_test → 파일 번갈아 val / test(학습에 안 쓴 파일)
파일마다 RMS -25dBFS로 맞춰 저장(섞을 때 SNR로 다시 맞춤). 최대값이 0.99를 넘으면 그만큼 낮춤.
출력(DN_DATA/data): noise_{train,val,test}.npy, noise_{split}_idx.npy [파일, 2] = 시작, 길이, noise_{split}_names.json
실행: python -I -X utf8 prepare_noise.py
"""
import json
import os
import sys
import zipfile

DN = os.environ.get("DN_DATA", "D:/cushion_denoise")
sys.path.append(os.path.join(DN, "pylib"))
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402
import torchaudio.functional as AF  # noqa: E402

RAW, OUT = os.path.join(DN, "raw"), os.path.join(DN, "data")


def norm(x):
    x = x - x.mean()
    x = x / (np.sqrt(np.mean(x ** 2)) + 1e-9) * 10 ** (-25 / 20)
    return x / max(1.0, np.abs(x).max() / 0.99)


def read(f):
    x, sr = sf.read(f, dtype="float32", always_2d=True)
    x = x[:, 0]
    if sr != 16000:
        x = AF.resample(torch.from_numpy(x), sr, 16000).numpy()
    return x


def main():
    os.makedirs(OUT, exist_ok=True)
    out = {"train": [], "val": [], "test": []}
    for z in sorted(f for f in os.listdir(os.path.join(RAW, "demand")) if f.endswith("_16k.zip")):
        env = z.split("_")[0]
        with zipfile.ZipFile(os.path.join(RAW, "demand", z)) as zf:
            name = next(n for n in zf.namelist() if n.endswith("ch01.wav"))
            with zf.open(name) as fh:
                x = read(fh)
        a, b = int(len(x) * 0.75), int(len(x) * 0.85)
        for sp, seg in (("train", x[:a]), ("val", x[a:b]), ("test", x[b:])):
            out[sp].append((f"demand/{env}", seg))
    d = os.path.join(RAW, "mssnsd")
    for f in sorted(os.listdir(os.path.join(d, "noise_train"))):
        if f.endswith(".wav"):
            out["train"].append((f"mssnsd/{f}", read(os.path.join(d, "noise_train", f))))
    for i, f in enumerate(sorted(f for f in os.listdir(os.path.join(d, "noise_test")) if f.endswith(".wav"))):
        out["val" if i % 2 == 0 else "test"].append((f"mssnsd_test/{f}", read(os.path.join(d, "noise_test", f))))
    for sp, rows in out.items():
        rows = [(n, norm(x)) for n, x in rows if len(x) >= 16000]
        lens = np.array([len(x) for _, x in rows])
        idx = np.stack([np.concatenate([[0], np.cumsum(lens)[:-1]]), lens], 1)
        np.save(os.path.join(OUT, f"noise_{sp}.npy"), np.concatenate([np.round(x * 32767).astype(np.int16) for _, x in rows]))
        np.save(os.path.join(OUT, f"noise_{sp}_idx.npy"), idx)
        json.dump([n for n, _ in rows], open(os.path.join(OUT, f"noise_{sp}_names.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        dem = sum(l for (n, _), l in zip(rows, lens) if n.startswith("demand")) / 16000 / 60
        print(f"{sp}: 파일 {len(rows)}개, {lens.sum() / 16000 / 60:.1f}분 (DEMAND {dem:.1f}분)", flush=True)


if __name__ == "__main__":
    main()
