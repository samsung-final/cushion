"""학습 중 검증이 끝날 때마다(log.tsv에 새 줄) last.pt를 떼어 두고 bench.py로 잰다. 학습이 끝나면(마지막 걸음) 멈춤.

실행: python -I -X utf8 bench_watch.py run2 40000
"""
import json
import os
import subprocess
import sys
import time

import torch

HERE = os.path.dirname(os.path.abspath(__file__))
DN = os.environ.get("DN_DATA", "D:/cushion_denoise")
name, last_step = sys.argv[1], int(sys.argv[2])
run_dir = os.path.join(DN, "runs", name)
out = os.path.join(DN, "bench", "bench.jsonl")
ck_dir = os.path.join(DN, "bench", "ckpt"); os.makedirs(ck_dir, exist_ok=True)


def done_steps():
    if not os.path.exists(out):
        return set()
    return {r["step"] for r in map(json.loads, open(out, encoding="utf-8")) if r["name"] == name}


while True:
    log = os.path.join(run_dir, "log.tsv")
    steps = [int(l.split("\t")[0]) for l in open(log, encoding="utf-8")] if os.path.exists(log) else []
    todo = [s for s in steps if s not in done_steps()]
    for s in todo[-1:]:                                    # 밀렸으면 가장 최근 것만
        time.sleep(30)                                     # last.pt 저장이 끝나게
        st = torch.load(os.path.join(run_dir, "last.pt"), map_location="cpu", weights_only=False)
        p = os.path.join(ck_dir, f"{name}_{st['step']}.pt")
        torch.save({"model": st["model"], "cfg": st["cfg"], "step": st["step"]}, p)
        del st
        r = subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "bench.py"), "--name", name, "--step", str(s), "--ckpt", p],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(f"{time.strftime('%H:%M')} {name} {s}: " + (r.stdout.strip().splitlines()[-1] if r.returncode == 0 else "실패 " + r.stderr[-300:]), flush=True)
    if steps and steps[-1] >= last_step and not [s for s in steps if s not in done_steps()]:
        print("끝", flush=True)
        break
    time.sleep(60)
