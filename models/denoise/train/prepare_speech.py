"""깨끗한 음성 준비: Zeroth-Korean(HF parquet, FLAC) → int16 한 줄 배열 + 발화 목록.

출력(DN_DATA/data):
  speech_{train,val,test}.npy        int16, 발화를 이어 붙인 것(16kHz)
  speech_{train,val,test}_idx.npy    [발화, 4] = 시작, 길이, 화자, 추정 SNR(dB, 조용한 프레임 대비 말소리 프레임)
train/val은 Zeroth train 105명을 화자로 나눔(val 5명), test는 Zeroth test 10명(학습에 안 쓴 화자).
실행: python -I -X utf8 prepare_speech.py
"""
import io
import os
import sys

DN = os.environ.get("DN_DATA", "D:/cushion_denoise")
sys.path.append(os.path.join(DN, "pylib"))
import numpy as np  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import soundfile as sf  # noqa: E402

RAW, OUT = os.path.join(DN, "raw/zeroth"), os.path.join(DN, "data")
VAL_SPK = 5


def est_snr(x):
    """20ms 프레임 RMS의 95백분위 - 5백분위(dB). 녹음 바닥 잡음이 클수록 작다."""
    n = len(x) // 320
    r = 10 * np.log10(np.mean(x[:n * 320].reshape(n, 320) ** 2, 1) + 1e-10)
    return float(np.percentile(r, 95) - np.percentile(r, 5))


def load(files):
    rows = []
    for f in files:
        t = pq.read_table(os.path.join(RAW, f), columns=["speaker_id", "audio"])
        spk = t.column("speaker_id").to_pylist()
        for s, a in zip(spk, t.column("audio").to_pylist()):
            x, sr = sf.read(io.BytesIO(a["bytes"]), dtype="int16")   # 메모리 절약: 51시간을 float32로 들면 12GB
            assert sr == 16000 and x.ndim == 1
            rows.append((s, x, est_snr(x.astype(np.float32) / 32768)))
        print(f, len(rows), flush=True)
    return rows


def save(name, rows):
    lens = np.array([len(x) for _, x, _ in rows])
    starts = np.concatenate([[0], np.cumsum(lens)[:-1]])
    idx = np.array([[st, n, s, q] for st, n, (s, _, q) in zip(starts, lens, rows)], dtype=np.float64)
    pcm = np.concatenate([x for _, x, _ in rows])
    np.save(os.path.join(OUT, f"speech_{name}.npy"), pcm)
    np.save(os.path.join(OUT, f"speech_{name}_idx.npy"), idx)
    print(f"{name}: 발화 {len(rows)}개, 화자 {len(set(idx[:, 2]))}명, {lens.sum() / 16000 / 3600:.1f}시간, "
          f"추정 SNR 중앙값 {np.median(idx[:, 3]):.1f}dB (10% {np.percentile(idx[:, 3], 10):.1f}, 90% {np.percentile(idx[:, 3], 90):.1f})", flush=True)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    save("test", load(["test-00000-of-00001.parquet"]))
    rows = load(sorted(f for f in os.listdir(RAW) if f.startswith("train")))
    spk = sorted(set(r[0] for r in rows))
    val = set(np.random.default_rng(0).choice(spk, VAL_SPK, replace=False).tolist())
    save("val", [r for r in rows if r[0] in val])
    save("train", [r for r in rows if r[0] not in val])
