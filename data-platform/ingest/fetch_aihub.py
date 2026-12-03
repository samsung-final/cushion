"""AI Hub 데이터를 받아서 바로 16kHz로 줄이고 원본은 지우는 스크립트.

흐름(파일 묶음 하나씩): 다운로드(tar) → tar 풀기 → 나뉜 조각(.partN) 합치기 → zip 안의 wav를 하나씩 읽어
16kHz mono 16bit로 저장(json 라벨은 그대로 복사) → zip·조각·tar 삭제.
원본 고음질 wav를 디스크에 풀지 않으므로, 가장 많이 쓰는 순간에도 "묶음 크기 × 2" 정도만 필요하다.

사용법: python fetch_aihub.py <datasetkey> <출력폴더> <fileSn,fileSn,...>
API 키는 같은 폴더의 상위 프로젝트 .env(AIHUB_APIKEY)에서 읽는다. 키는 출력하지 않는다.
"""
import io
import os
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

ROOT = Path(__file__).resolve().parents[2]          # 저장소 루트(.env 위치)
STAGING = Path(os.environ.get("CUSHION_DATA", ROOT / "data")) / "full" / "staging"
URL = "https://api.aihub.or.kr/down/0.6/{ds}.do?fileSn={keys}"


def api_key():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("AIHUB_APIKEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("AIHUB_APIKEY가 .env에 없습니다")


def download(ds, keys, tar_path):
    """curl로 이어받기(-C -) 지원. 실패하면 서버 메시지를 보여 주고 중단."""
    cmd = ["curl", "-sS", "-L", "-C", "-", "-o", str(tar_path), "-H", f"apikey:{api_key()}",
           "-w", "%{http_code}", URL.format(ds=ds, keys=keys)]
    code = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    if code not in ("200", "206") or not tarfile.is_tarfile(tar_path):
        msg = tar_path.read_text(encoding="utf-8", errors="ignore")[:300] if tar_path.exists() else ""
        tar_path.unlink(missing_ok=True)
        raise SystemExit(f"다운로드 실패 HTTP {code}: {msg}")


def merge_parts(folder):
    """aihubshell과 같은 방식: 이름.zip.part0, part1 ... 을 순서대로 이어 붙인다."""
    parts = {}
    for p in folder.rglob("*.part*"):
        m = re.match(r"(.*)\.part(\d+)$", p.name)
        if m:
            parts.setdefault(p.parent / m.group(1), []).append((int(m.group(2)), p))
    for target, ps in parts.items():
        with open(target, "wb") as out:
            for _, p in sorted(ps):
                with open(p, "rb") as f:
                    while chunk := f.read(1 << 24):
                        out.write(chunk)
                p.unlink()


def convert_zip(zip_path, out_dir):
    n = 0
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = info.filename
            try:                                   # 한글 파일명이 cp437로 깨진 경우 복원
                name = name.encode("cp437").decode("cp949")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
            # zip 안 경로를 믿지 않는다: 앞의 '/'·'..'·'.' 조각을 버려 출력 폴더 밖으로 못 나가게 한다
            safe = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
            if not safe:
                continue
            dest = out_dir.joinpath(zip_path.stem, *safe)
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = z.read(info)
            if name.lower().endswith(".wav"):
                x, sr = sf.read(io.BytesIO(data), dtype="float32")
                if x.ndim > 1:
                    x = x.mean(1)
                if sr != 16000:
                    x = AF.resample(torch.from_numpy(x), sr, 16000).numpy()
                sf.write(dest, np.clip(x, -1, 1), 16000, subtype="PCM_16")
                n += 1
            else:                                  # 라벨(json) 등은 그대로
                dest.write_bytes(data)
    return n


def main():
    ds, out_dir, keys = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    out_dir.mkdir(parents=True, exist_ok=True)
    # 동시에 도는 다른 실행과 같은 묶음을 두 번 받지 않도록, 먼저 "맡음" 표시를 만든다(이미 있으면 건너뜀)
    import hashlib
    claims = Path(__file__).resolve().parent / "claims"; claims.mkdir(exist_ok=True)
    claim = claims / f"{ds}_{hashlib.md5(keys.encode()).hexdigest()[:12]}"
    try:
        os.close(os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        print(f"[{ds}] 다른 실행이 이미 맡은 묶음이라 건너뜀", flush=True)
        return
    try:
        run(ds, out_dir, keys)
    except BaseException:
        claim.unlink(missing_ok=True)          # 실패하면 표시를 지워 재시도가 가능하게
        raise


def run(ds, out_dir, keys):
    work = STAGING / f"{ds}_{abs(hash(keys)) % 10**8}"
    work.mkdir(parents=True, exist_ok=True)
    tar_path = work / "download.tar"
    print(f"[{ds}] 다운로드 시작 (파일 {len(keys.split(','))}개)", flush=True)
    download(ds, keys, tar_path)
    print(f"[{ds}] 다운로드 완료 {tar_path.stat().st_size / 1e9:.1f}GB, 풀기", flush=True)
    with tarfile.open(tar_path) as t:
        t.extractall(work, filter="data")
    tar_path.unlink()
    merge_parts(work)
    total = 0
    for zp in sorted(work.rglob("*.zip")):
        total += convert_zip(zp, out_dir)
        zp.unlink()
        print(f"[{ds}] {zp.name} 변환 완료 (누적 wav {total}개)", flush=True)
    subprocess.run(["rm", "-rf", "--", str(work)], check=True)
    print(f"[{ds}] 끝: wav {total}개 → {out_dir}", flush=True)


if __name__ == "__main__":
    main()
