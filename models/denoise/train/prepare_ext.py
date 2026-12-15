"""실제 녹음 잡음·방 울림(공개 데이터)을 학습용 배열로 만든다(run4, 12/14).

입력(풀어 둔 폴더):
  MUSAN (openslr.org/17, CC BY 4.0): musan/noise/**.wav(잡음 약 6시간), musan/music/**.wav(음악, jamendo 제외, 곡마다 앞 60초·최대 --music_h시간)
  RIRS_NOISES (openslr.org/28, Apache 2.0): real_rirs_isotropic_noises(rir_list의 실제 방 울림 + noise_list의 방 전체 잡음),
      simulated_rirs/*room/Room*/*.wav(모의 방 울림 6만 개). pointsource_noises는 MUSAN 잡음의 일부와 같은 녹음이라 안 씀(종류 2 비움)
출력(DN_DATA/data_ext):
  noise_ext_{split}.npy int16 이어 붙임, noise_ext_{split}_idx.npy [파일, 3] = 시작, 길이, 종류
      종류 0 MUSAN 잡음, 1 MUSAN 음악, 2 점 잡음, 3 방 전체 잡음
  rir_{split}.npy float16 [N, 16000] (직접음 2ms 앞에서 시작, 1초, 에너지 1), rir_{split}_kind.npy (0 실제, 1 모의)
  나누기: 파일 이름(경로 없이) 해시로 train 80% / val 10% / test 10%(같은 녹음은 한 곳에만)
실행: python -I -X utf8 prepare_ext.py --musan <musan 폴더> --rirs <RIRS_NOISES 폴더> [--music_h 12] [--sim_n 8000]
"""
import argparse
import glob
import hashlib
import json
import os

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

DN = os.environ.get("DN_DATA", "D:/cushion_denoise")
SR = 16000


def split_of(name):
    h = int(hashlib.md5(name.encode("utf-8")).hexdigest()[:8], 16) % 10
    return "train" if h < 8 else ("val" if h == 8 else "test")


def load(p, max_sec=None):
    x, sr = sf.read(p, dtype="float32", always_2d=True, frames=-1 if max_sec is None else int(max_sec * 48000))
    x = x[:, 0]
    if sr != SR:
        x = AF.resample(torch.from_numpy(x), sr, SR).numpy()
    if max_sec is not None:
        x = x[:int(max_sec * SR)]
    return x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--musan", required=True)
    ap.add_argument("--rirs", required=True)
    ap.add_argument("--music_h", type=float, default=4.0, help="음악은 이 시간만(메모리: D는 HDD라 학습 중 디스크에서 읽지 않고 메모리에 올림)")
    ap.add_argument("--sim_n", type=int, default=8000, help="모의 방 울림 개수")
    ap.add_argument("--out", help="출력 폴더(기본 DN_DATA/data_ext). 학습 때 디스크에서 바로 읽으므로 SSD 권장")
    a = ap.parse_args()
    out = a.out or os.path.join(DN, "data_ext")
    os.makedirs(out, exist_ok=True)
    rng = np.random.default_rng(0)

    # ---- 잡음
    items = [(p, 0) for p in sorted(glob.glob(os.path.join(a.musan, "noise", "**", "*.wav"), recursive=True))]
    music = sorted(p for p in glob.glob(os.path.join(a.musan, "music", "**", "*.wav"), recursive=True)
                   if "jamendo" not in p)                            # jamendo에는 변형 금지(CC BY-ND) 곡이 섞여 있어 통째로 뺌
    rng.shuffle(music)
    root = os.path.dirname(os.path.normpath(a.rirs))                       # 목록의 경로는 RIRS_NOISES/...로 시작

    def from_list(name, flag):
        out = []
        for line in open(os.path.join(a.rirs, "real_rirs_isotropic_noises", name), encoding="utf-8"):
            f = line.split()[-1]
            if flag in line or flag == "":
                out.append(os.path.join(root, f))
        return [f for f in out if os.path.exists(f)]
    items += [(p, 3) for p in from_list("noise_list", "isotropic")]
    bufs = {s: [] for s in ("train", "val", "test")}
    idx = {s: [] for s in bufs}
    names = {s: [] for s in bufs}
    pos = {s: 0 for s in bufs}
    music_left = a.music_h * 3600 * SR

    def add(p, kind, x):
        s = split_of(os.path.basename(p))
        if len(x) < SR // 2 or not np.isfinite(x).all():
            return
        pk = np.abs(x).max()
        if pk < 1e-4:
            return
        q = np.round(x / pk * 0.9 * 32767).astype(np.int16)   # 크기는 학습 때 맞추므로 정규화
        bufs[s].append(q); idx[s].append((pos[s], len(q), kind)); names[s].append(os.path.basename(p)); pos[s] += len(q)

    for i, (p, kind) in enumerate(items):
        add(p, kind, load(p))
        if i % 200 == 0:
            print(f"잡음 {i}/{len(items)}", flush=True)
    for p in music:
        if music_left <= 0:
            break
        x = load(p, max_sec=60)                                   # 곡마다 앞 60초만(곡 수를 늘림)
        add(p, 1, x)
        music_left -= len(x)
    for s in bufs:
        mm = np.lib.format.open_memmap(os.path.join(out, f"noise_ext_{s}.npy"), mode="w+", dtype=np.int16, shape=(pos[s],))
        for (st, n, _), q in zip(idx[s], bufs[s]):              # 합치지 않고 파일에 바로 씀(메모리 두 배 안 씀)
            mm[st:st + n] = q
        mm.flush(); del mm; bufs[s] = []
        np.save(os.path.join(out, f"noise_ext_{s}_idx.npy"), np.array(idx[s], np.int64).reshape(-1, 3))
        json.dump(names[s], open(os.path.join(out, f"noise_ext_{s}_names.json"), "w", encoding="utf-8"), ensure_ascii=False)
        k = np.array(idx[s], np.int64).reshape(-1, 3)
        print(f"{s}: 잡음 {len(k)}개 {k[:, 1].sum() / SR / 3600:.1f}시간, 종류별 개수 {np.bincount(k[:, 2], minlength=4).tolist()}", flush=True)

    # ---- 방 울림
    real = from_list("rir_list", "")
    sim = sorted(glob.glob(os.path.join(a.rirs, "simulated_rirs", "*room", "Room*", "*.wav")))
    rng.shuffle(sim)
    rirs = {s: [] for s in bufs}
    kinds = {s: [] for s in bufs}
    for kind, lst in ((0, real), (1, sim[:a.sim_n])):
        for p in lst:
            h = load(p)
            if len(h) < 64 or not np.isfinite(h).all():
                continue
            st = max(0, int(np.argmax(np.abs(h))) - 32)          # 직접음 2ms 앞에서 시작
            h = h[st:st + SR]
            h = np.pad(h, (0, SR - len(h)))
            e = np.sqrt((h ** 2).sum())
            if e < 1e-6:
                continue
            s = split_of(os.path.basename(p) if kind == 0 else os.path.relpath(p, a.rirs))
            rirs[s].append((h / e).astype(np.float16)); kinds[s].append(kind)
    for s in rirs:
        np.save(os.path.join(out, f"rir_{s}.npy"), np.stack(rirs[s]) if rirs[s] else np.zeros((0, SR), np.float16))
        np.save(os.path.join(out, f"rir_{s}_kind.npy"), np.array(kinds[s], np.int64))
        print(f"{s}: 방 울림 {len(rirs[s])}개 (실제 {sum(1 for k in kinds[s] if k == 0)}, 모의 {sum(1 for k in kinds[s] if k == 1)})", flush=True)


if __name__ == "__main__":
    main()
