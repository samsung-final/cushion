"""FSD50K(Zenodo 4060432, Freesound 실제 녹음 5만 1천 개, 200종 라벨)를 상황 라이브러리의 잡음 종류에 맞춰 배열로 만든다(run4, 12/14).

- 라이선스: 클립마다 적힌 것 중 CC0·CC BY만(비상업·Sampling+ 제외). 쓴 클립 목록(이름·올린 사람·라이선스)은 fsd50k_used.csv
- 사람 목소리(말·노래·고함·웃음 등)가 붙은 클립은 뺌. 단 군중(Crowd·Chatter·Cheering·Applause)은 웅성거림 종류로 씀
- 종류(우선순위 순): 경보·신호음 > 웅성거림 > 충격음 > 기계·공장 > 바람·교통 > 음악·TV > 생활(나머지)
- 나누기: dev의 train → train, dev의 val → val, eval → test. 클립마다 앞 10초, 종류마다 최대 --cap_h 시간(메모리)
- 출력(DN_DATA/data_ext): noise_fsd_{split}.npy int16, noise_fsd_{split}_idx.npy [파일, 3] = 시작, 길이, 종류(10 + scenes.CATS 번호)
- 조각난 zip(.z01~.zip)을 풀지 않고 필요한 wav만 바로 읽음(7-Zip 없이)
실행: python -I -X utf8 prepare_fsd50k.py --src D:/cushion_denoise/ext/fsd50k_dl [--cap_h 1.3]
"""
import argparse
import csv
import glob
import io
import json
import os
import struct
import zipfile
import zlib

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

DN = os.environ.get("DN_DATA", "D:/cushion_denoise")
SR = 16000
VOICE = {"Speech", "Male_speech_and_man_speaking", "Female_speech_and_woman_speaking", "Child_speech_and_kid_speaking",
         "Conversation", "Speech_synthesizer", "Human_voice", "Singing", "Male_singing", "Female_singing", "Shout", "Yell",
         "Screaming", "Laughter", "Giggle", "Chuckle_and_chortle", "Crying_and_sobbing", "Whispering", "Sigh", "Gasp"}
CROWD = {"Crowd", "Chatter", "Cheering", "Applause"}
RULES = [  # (scenes.CATS 번호, 라벨들) 우선순위 순
    (4, {"Alarm", "Siren", "Bell", "Bicycle_bell", "Church_bell", "Doorbell", "Telephone", "Ringtone", "Chime",
         "Vehicle_horn_and_car_horn_and_honking", "Buzz", "Cowbell", "Gong"}),
    (1, CROWD),
    (7, {"Knock", "Slam", "Door", "Sliding_door", "Thump_and_thud", "Crack", "Shatter", "Glass", "Chink_and_clink", "Explosion",
         "Boom", "Gunshot_and_gunfire", "Fireworks", "Coin_(dropping)", "Cupboard_open_or_close", "Drawer_open_or_close", "Wood",
         "Crushing", "Tap", "Dishes_and_pots_and_pans", "Cutlery_and_silverware"}),
    (3, {"Mechanisms", "Tools", "Power_tool", "Drill", "Sawing", "Hammer", "Ratchet_and_pawl", "Engine", "Engine_starting", "Idling",
         "Accelerating_and_revving_and_vroom", "Mechanical_fan", "Printer", "Typewriter", "Microwave_oven", "Scissors",
         "Packing_tape_and_duct_tape", "Zipper_(clothing)", "Camera"}),
    (5, {"Wind", "Rain", "Raindrop", "Thunder", "Thunderstorm", "Vehicle", "Motor_vehicle_(road)", "Car", "Car_passing_by", "Bus",
         "Truck", "Motorcycle", "Race_car_and_auto_racing", "Traffic_noise_and_roadway_noise", "Rail_transport", "Train",
         "Subway_and_metro_and_underground", "Aircraft", "Fixed-wing_aircraft_and_airplane", "Boat_and_Water_vehicle", "Bicycle",
         "Skateboard", "Ocean", "Waves_and_surf", "Stream"}),
    (6, {"Music", "Musical_instrument"}),
]
OK_LICENSE = ("publicdomain/zero", "licenses/by/")


class SplitZip:
    """Info-ZIP으로 나눈 zip(.z01 … .zip)에서 파일 하나씩 읽기. 오프셋은 조각(disk)마다 상대값."""

    def __init__(self, last_zip):
        base = last_zip[:-4]
        self.parts = sorted(glob.glob(base + ".z[0-9][0-9]")) + [last_zip]
        self.sizes = [os.path.getsize(p) for p in self.parts]
        self.start = np.concatenate([[0], np.cumsum(self.sizes)[:-1]]).astype(np.int64)
        self.fh = [open(p, "rb") for p in self.parts]
        tail = self._read_disk(len(self.parts) - 1, max(0, self.sizes[-1] - 70000), min(70000, self.sizes[-1]))
        e = tail.rfind(b"PK\x05\x06")
        _, disk, cd_disk, _, n_tot, cd_size, cd_off, _ = struct.unpack("<IHHHHIIH", tail[e:e + 22])
        if disk + 1 != len(self.parts):
            raise RuntimeError(f"{os.path.basename(last_zip)}: 분할 조각 {disk + 1}개가 필요한데 {len(self.parts)}개뿐(다 받았는지 확인)")
        if 0xFFFF in (cd_disk, n_tot) or 0xFFFFFFFF in (cd_size, cd_off):            # zip64
            l = tail.rfind(b"PK\x06\x07")
            _, z64_disk, z64_off, _ = struct.unpack("<IIQI", tail[l:l + 20])
            rec = self._read_disk(z64_disk, z64_off, 56)
            (_, _, _, _, _, cd_disk, _, n_tot, cd_size, cd_off) = struct.unpack("<IQHHIIQQQQ", rec)
        cd = self._read_abs(self.start[cd_disk] + cd_off, cd_size)
        self.ent, p = {}, 0
        for _ in range(n_tot):
            (sig, _, _, _, meth, _, _, _, csize, usize, nlen, xlen, clen, dstart, _, _, loff) = struct.unpack("<IHHHHHHIIIHHHHHII", cd[p:p + 46])
            assert sig == 0x02014B50
            name = cd[p + 46:p + 46 + nlen].decode("utf-8", "replace")
            extra = cd[p + 46 + nlen:p + 46 + nlen + xlen]
            q = 0
            while q + 4 <= len(extra):                                            # zip64 추가 정보(필요한 칸만 순서대로 있음)
                hid, hsz = struct.unpack("<HH", extra[q:q + 4])
                if hid == 1:
                    vals, r = [], q + 4
                    for cond, fmt, sz in ((usize == 0xFFFFFFFF, "<Q", 8), (csize == 0xFFFFFFFF, "<Q", 8),
                                          (loff == 0xFFFFFFFF, "<Q", 8), (dstart == 0xFFFF, "<I", 4)):
                        if cond:
                            vals.append(struct.unpack(fmt, extra[r:r + sz])[0]); r += sz
                        else:
                            vals.append(None)
                    usize = vals[0] if vals[0] is not None else usize
                    csize = vals[1] if vals[1] is not None else csize
                    loff = vals[2] if vals[2] is not None else loff
                    dstart = vals[3] if vals[3] is not None else dstart
                q += 4 + hsz
            self.ent[name] = (meth, csize, usize, int(self.start[dstart]) + loff)
            p += 46 + nlen + xlen + clen

    def _read_disk(self, d, off, n):
        self.fh[d].seek(off)
        return self.fh[d].read(n)

    def _read_abs(self, off, n):
        out, d = b"", int(np.searchsorted(self.start, off, side="right") - 1)
        off -= int(self.start[d])
        while n > 0:
            b = self._read_disk(d, off, n)
            out += b; n -= len(b); d += 1; off = 0
            if n > 0 and d >= len(self.parts):
                raise EOFError
        return out

    def read(self, name):
        meth, csize, usize, off = self.ent[name]
        h = self._read_abs(off, 30)
        assert h[:4] == b"PK\x03\x04", name
        nlen, xlen = struct.unpack("<HH", h[26:30])
        data = self._read_abs(off + 30 + nlen + xlen, csize)
        if meth == 0:
            return data
        if meth == 8:
            return zlib.decompress(data, -15)
        raise ValueError(f"압축 방식 {meth}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(DN, "ext", "fsd50k_dl"))
    ap.add_argument("--cap_h", type=float, default=1.3, help="종류마다 최대 시간(train). val·test는 그 1/8")
    ap.add_argument("--clip_s", type=float, default=10.0)
    ap.add_argument("--out", help="출력 폴더(기본 DN_DATA/data_ext). 학습 때 디스크에서 바로 읽으므로 SSD 권장")
    a = ap.parse_args()
    out = a.out or os.path.join(DN, "data_ext")
    os.makedirs(out, exist_ok=True)
    gt = zipfile.ZipFile(os.path.join(a.src, "FSD50K.ground_truth.zip"))
    md = zipfile.ZipFile(os.path.join(a.src, "FSD50K.metadata.zip"))
    rows = []
    for part in ("dev", "eval"):
        info = json.load(md.open(f"FSD50K.metadata/{part}_clips_info_FSD50K.json"))
        for r in csv.DictReader(io.TextIOWrapper(gt.open(f"FSD50K.ground_truth/{part}.csv"), "utf-8")):
            labels = set(r["labels"].split(","))
            meta = info.get(r["fname"], {})
            if not any(k in meta.get("license", "") for k in OK_LICENSE):
                continue
            cat = next((c for c, ls in RULES if labels & ls), 0)
            if cat != 1 and labels & VOICE:
                continue
            split = "test" if part == "eval" else ("val" if r.get("split") == "val" else "train")
            rows.append((part, r["fname"], cat, split, meta.get("uploader", ""), meta.get("license", "")))
    rng = np.random.default_rng(0)
    rng.shuffle(rows)
    zips = {p: SplitZip(os.path.join(a.src, f"FSD50K.{p}_audio.zip")) for p in ("dev", "eval")}
    cap = {"train": a.cap_h * 3600 * SR, "val": a.cap_h * 3600 * SR / 8, "test": a.cap_h * 3600 * SR / 8}
    used = {(s, c): 0 for s in cap for c in range(9)}
    idx, pos, credits = {s: [] for s in cap}, {s: 0 for s in cap}, []
    raw = {s: open(os.path.join(out, f"noise_fsd_{s}.raw"), "wb") for s in cap}   # 메모리에 모으지 않고 바로 씀(학습과 같이 돌아도 되게)
    for i, (part, fname, cat, split, up, lic) in enumerate(rows):
        if used[(split, cat)] >= cap[split]:
            continue
        x, sr = sf.read(io.BytesIO(zips[part].read(f"FSD50K.{part}_audio/{fname}.wav")), dtype="float32", always_2d=True)
        x = x[:int(a.clip_s * sr), 0]
        if sr != SR:
            x = AF.resample(torch.from_numpy(x), sr, SR).numpy()
        pk = np.abs(x).max() if len(x) else 0
        if len(x) < SR // 2 or pk < 1e-4 or not np.isfinite(x).all():
            continue
        q = np.round(x / pk * 0.9 * 32767).astype(np.int16)
        raw[split].write(q.tobytes()); idx[split].append((pos[split], len(q), 10 + cat)); pos[split] += len(q)
        used[(split, cat)] += len(q)
        credits.append((part, fname, split, cat, up, lic))
        if len(credits) % 500 == 0:
            print(f"{len(credits)}개 ({i}/{len(rows)} 살펴봄)", flush=True)
    for s in cap:
        raw[s].close()
        rp = os.path.join(out, f"noise_fsd_{s}.raw")
        mm = np.lib.format.open_memmap(os.path.join(out, f"noise_fsd_{s}.npy"), mode="w+", dtype=np.int16, shape=(pos[s],))
        if pos[s]:
            src = np.memmap(rp, dtype=np.int16, mode="r", shape=(pos[s],))
            for st in range(0, pos[s], 1 << 24):                 # 32MB씩 옮김
                mm[st:st + (1 << 24)] = src[st:st + (1 << 24)]
            del src
        mm.flush(); del mm
        os.remove(rp)
        k = np.array(idx[s], np.int64).reshape(-1, 3)
        np.save(os.path.join(out, f"noise_fsd_{s}_idx.npy"), k)
        print(f"{s}: {len(k)}개 {k[:, 1].sum() / SR / 3600:.1f}시간, 종류별 시간 "
              f"{[round(used[(s, c)] / SR / 3600, 2) for c in range(9)]}", flush=True)
    with open(os.path.join(out, "fsd50k_used.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["part", "fname", "split", "cat", "uploader", "license"])
        w.writerows(credits)


if __name__ == "__main__":
    main()
