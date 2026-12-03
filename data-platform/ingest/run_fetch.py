"""두 데이터의 검증용 묶음을 순서대로 받는다. 묶음마다 디스크 여유를 확인하고, 실패하면 3번까지 다시 시도한다."""
import re, shutil, subprocess, sys, time
from pathlib import Path
import os
HERE = Path(__file__).resolve().parent; PY = sys.executable
OUTROOT = Path(os.environ.get("CUSHION_DATA", HERE.parents[1] / "data")) / "full"
TREE = os.environ.get("AIHUB_TREE_71349", str(OUTROOT / "tree_71349.txt"))   # aihubshell -mode l 71349 결과를 저장한 파일
def keys_71349(prefix):
    return [m.group(1) for l in open(TREE, encoding="utf-8")
            for m in [re.search(rf"{prefix}_\S+\.zip \| [\d.]+ \w+ \| (\d+)", l)] if m]
JOBS = [("466", "감성발화스타일별", ["32586"]),          # 라벨 VL1
        ("466", "감성발화스타일별", ["32587"])]          # 음성 VS1 (26GB)
vl, vs = keys_71349("VL"), keys_71349("VS")
JOBS += [("71349", "감성발화스타일동시", vl[i:i + 25]) for i in range(0, len(vl), 25)]
JOBS += [("71349", "감성발화스타일동시", vs[i:i + 10]) for i in range(0, len(vs), 10)]
if len(sys.argv) > 1:                                  # 예: python run_fetch.py 71349 → 그 데이터만
    JOBS = [j for j in JOBS if j[0] == sys.argv[1]]
def free_gb(): OUTROOT.mkdir(parents=True, exist_ok=True); return shutil.disk_usage(OUTROOT).free / 1e9
for n, (ds, name, ks) in enumerate(JOBS, 1):
    need = 60 if ks == ["32587"] else 10
    while free_gb() < need:
        print(f"C 드라이브 여유 {free_gb():.0f}GB < {need}GB, 대기", flush=True); time.sleep(300)
    for attempt in range(1, 4):
        print(f"\n=== [{n}/{len(JOBS)}] {name} 파일 {len(ks)}개 (시도 {attempt}) ===", flush=True)
        r = subprocess.run([PY, "-W", "ignore", str(HERE / "fetch_aihub.py"), ds, str(OUTROOT / name), ",".join(ks)])
        if r.returncode == 0: break
        time.sleep(60)
    else:
        print(f"!!! [{n}] 3번 실패, 다음으로 넘어감: {ks[:3]}...", flush=True)
print("\n전체 완료", flush=True)
