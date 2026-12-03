"""끝이 잘린 AI Hub tar(분할 zip 조각들)에서 받은 부분까지의 wav를 꺼내 16kHz로 저장한다.

zip은 파일마다 앞에 '로컬 헤더'(이름·압축 방식·크기)가 붙어 있어서, 맨 끝 목록(central directory)이 없어도
앞에서부터 차례로 읽을 수 있다. 조각들을 순서대로 이어 읽으며 헤더 → 데이터 → 헤더 ... 를 따라간다.
잘린 지점에서 마지막 파일이 덜 들어왔으면 그 파일만 버린다.

사용법: python salvage_stream.py <download.tar 또는 -> <출력폴더> [경로필터,경로필터...]
  - '-'를 주면 표준입력에서 읽는다(예: curl ... | python salvage_stream.py - out 6.당황). 원본을 디스크에 남기지 않는다
  - 경로필터를 주면 경로에 그 글자가 들어간 파일만 저장한다. 데이터 디스크립터(플래그 0x08)·zip64도 처리한다
"""
import io
import struct
import sys
import tarfile
import zlib
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

tar_path, out_dir = sys.argv[1], Path(sys.argv[2])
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
        if out_dir.joinpath(*name).exists():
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
            x, sr = sf.read(io.BytesIO(data), dtype="float32")
            if x.ndim > 1:
                x = x.mean(1)
            if sr != 16000:
                x = AF.resample(torch.from_numpy(x), sr, 16000).numpy()
            sf.write(dest, np.clip(x, -1, 1), 16000, subtype="PCM_16")
            n_wav += 1
            if n_wav % 2000 == 0:
                print(f"wav {n_wav}개 ({'/'.join(name[-3:])})", flush=True)
        else:
            dest.write_bytes(data); n_other += 1
    print(f"끝: wav {n_wav}개, 기타 {n_other}개 → {out_dir}", flush=True)


if __name__ == "__main__":
    main()
