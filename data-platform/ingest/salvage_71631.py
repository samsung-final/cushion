"""AI Hub 자유대화 음성(성인) tar를 스트리밍으로 읽어, 스테레오 대화를 화자 채널별 발화로 잘라 16kHz로 저장한다.

라벨(json)의 발화 구간·감정을 써서 대화 하나에서 화자·감정별로 최대 PER개만 저장한다(화남·두려움 제외, 1.5초 미만 제외).
판별기의 "그 외"(평범한 통화 목소리) 표본으로 쓴다. 읽는 방식은 salvage_stream.py와 같다.

사용법: python salvage_71631.py <download.tar 또는 -> <출력폴더> <경로필터,...> <라벨폴더>
"""
import io
import struct
import sys
import tarfile
import zlib
import json
import random
import glob
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

tar_path, out_dir = sys.argv[1], Path(sys.argv[2])
PER = 6   # 대화 하나에서 화자·감정별로 저장할 발화 수
LABELS = {}
for _f in glob.glob(sys.argv[4] + "/**/*.json", recursive=True):
    _j = json.load(open(_f, encoding="utf-8-sig")); LABELS[_j["File"]["FileName"]] = _j
KEEP = [k for k in (sys.argv[3].split(",") if len(sys.argv) > 3 else []) if k]   # 경로에 이 글자가 있는 것만 저장


def part_stream():
    """tar 안의 .partN 조각을 순서대로 이어 읽는 바이트 스트림(잘린 곳에서 멈춤)."""
    src = sys.stdin.buffer if tar_path == "-" else open(tar_path, "rb")
    with tarfile.open(fileobj=src, mode="r|") as t:
        try:
            for m in t:
                f = t.extractfile(m)
                while True:
                    try:
                        b = f.read(1 << 22)
                    except (tarfile.ReadError, EOFError, OSError):
                        return
                    if not b:
                        break
                    yield b
        except (tarfile.ReadError, EOFError):
            return


class Reader:
    def __init__(self, gen):
        self.gen, self.buf = gen, bytearray()

    def read(self, n):
        while len(self.buf) < n:
            try:
                self.buf += next(self.gen)
            except StopIteration:
                break
        out = bytes(self.buf[:n]); del self.buf[:n]
        return out

    def unread(self, b):
        self.buf[:0] = b


def safe_name(raw, flags):
    try:
        name = raw.decode("utf-8") if flags & 0x800 else raw.decode("cp949")
    except UnicodeDecodeError:
        name = raw.decode("utf-8", errors="replace")
    is_dir = name.endswith("/") or name.endswith("\\")
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    return parts, is_dir


def main():
    r = Reader(part_stream())
    n_wav = n_other = 0
    while True:
        sig = r.read(4)
        if sig != b"PK\x03\x04":                # 로컬 헤더가 끝나면(목록 시작 또는 잘림) 종료
            break
        hdr = r.read(26)
        if len(hdr) < 26:
            break
        _, flags, method, _, _, _, csize, usize, nlen, elen = struct.unpack("<HHHHHIIIHH", hdr)
        name, is_dir = safe_name(r.read(nlen), flags)
        extra = r.read(elen)
        inflated = None
        if flags & 0x08:                         # 크기가 데이터 뒤에 오는 방식: 압축 스트림 끝까지 풀어서 읽는다
            if method != 8:
                print("디스크립터+비압축은 지원 안 함:", "/".join(name)); break
            d = zlib.decompressobj(-15); chunks = []
            while not d.eof:
                c = r.read(1 << 16)
                if not c:
                    break
                chunks.append(d.decompress(c))
            if not d.eof:
                print("잘린 마지막 파일은 버림:", "/".join(name)); break
            r.unread(d.unused_data)
            inflated = b"".join(chunks)
            sig2 = r.read(4)
            if sig2 != b"PK\x07\x08":
                r.unread(sig2)
            desc = r.read(12)                    # crc + 압축크기 + 원래크기(4바이트씩)
            nxt = r.read(4)
            if nxt[:2] != b"PK":                 # zip64면 크기가 8바이트씩
                r.unread(desc[4:] + nxt); r.read(16)
            else:
                r.unread(nxt)
            csize = 0
        if csize == 0xFFFFFFFF:                  # zip64: extra에서 실제 크기
            i = 0
            while i + 4 <= len(extra):
                hid, hlen = struct.unpack("<HH", extra[i:i + 4])
                if hid == 1:
                    usize, csize = struct.unpack("<QQ", extra[i + 4:i + 20])
                i += 4 + hlen
        data = r.read(csize) if inflated is None else b""
        if inflated is None and len(data) < csize:
            print("잘린 마지막 파일은 버림:", "/".join(name)); break
        if not name or is_dir:
            continue
        joined = "/".join(name)
        if KEEP and not any(k in joined for k in KEEP):
            continue
        if inflated is not None:
            data = inflated
        elif method == 8:
            data = zlib.decompress(data, -15)
        elif method != 0:
            print("지원하지 않는 압축 방식", method, "/".join(name)); continue
        dest = out_dir.joinpath(*name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if name[-1].lower().endswith(".wav"):
            stem = name[-1][:-4]
            lab = LABELS.get(stem)
            if lab is None:
                continue
            x, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
            per = {}
            for u in lab["Conversation"]:
                emo = u.get("VerifyEmotionTarget")
                st, en = float(str(u["StartTime"]).replace(",", "")), float(str(u["EndTime"]).replace(",", ""))
                if emo in ("화남", "두려움") or en - st < 1.5:
                    continue
                ch = 0 if u["SpeakerNo"] == "Speaker1" else 1
                per.setdefault((ch, emo), []).append((st, en, u["TextNo"]))
            for (ch, emo), segs in per.items():
                spk = lab["Speaker1" if ch == 0 else "Speaker2"]["ID"]
                for st, en, no in random.Random(f"{stem}{ch}{emo}").sample(segs, min(PER, len(segs))):
                    seg = x[int(st * sr):int(en * sr), min(ch, x.shape[1] - 1)]
                    seg = AF.resample(torch.from_numpy(seg.copy()), sr, 16000).numpy()
                    d = out_dir / f"spk{spk}" / f"{stem}_{no}_{emo}.wav"
                    d.parent.mkdir(parents=True, exist_ok=True)
                    sf.write(d, np.clip(seg, -1, 1), 16000, subtype="PCM_16")
                    n_wav += 1
            print(f"대화 {stem} 처리 (누적 발화 {n_wav}개)", flush=True)
        else:
            dest.write_bytes(data); n_other += 1
    print(f"끝: wav {n_wav}개, 기타 {n_other}개 → {out_dir}", flush=True)


if __name__ == "__main__":
    main()
