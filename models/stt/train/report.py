"""hyp_<이름>.csv 들을 정답과 맞춰 CER 표를 낸다.

열: 전체 500 / 숫자·영어 없는 발화(숫자 표기 차이를 빼고 보려고) / 통화 단위 bootstrap 95% / 길이별 /
    빈 출력 수 / 크게 덧붙임(받아쓴 글자가 정답의 2배+5자 초과: Whisper 환각 확인용) / 글자 수 비(받아쓴 것/정답) / 실시간 배율.
사용법: python -I -X utf8 report.py [--set=set571] whisper_turbo ...  (결과는 화면 + D:/stt_cache/<세트>/report.txt)
"""
import csv, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import cer, boot_call

SET = "D:/stt_cache/" + (sys.argv.pop(1)[6:] if len(sys.argv) > 1 and sys.argv[1].startswith("--set=") else "set119")
rows = list(csv.DictReader(open(f"{SET}/list.csv", encoding="utf-8-sig")))
lines = [f"{os.path.basename(SET)}: 발화 {len(rows)}개, 통화 {len({r['call'] for r in rows})}개, 숫자·영어 든 발화 {sum(r['has_num'] == '1' for r in rows)}개, "
         f"{sum(float(r['dur']) for r in rows) / 60:.1f}분"]
B = [(0, 1.5), (1.5, 4), (4, 99)]
lines.append("이름 | CER 전체 | [95%] | 숫자 없는 CER | 길이 ~1.5s / 1.5~4s / 4s~ | 빈 출력 | 크게 덧붙임 | 글자 수 비 | 실시간 배율")
for name in sys.argv[1:]:
    H = {h["path"]: h for h in csv.DictReader(open(f"{SET}/hyp_{name}.csv", encoding="utf-8-sig"))}
    R = [{**r, "hyp": H[r["path"]]["hyp"], "sec": float(H[r["path"]]["sec"])} for r in rows]
    allp = [(r["ref"], r["hyp"]) for r in R]
    lo, hi = boot_call(R, "hyp")
    nonum = [(r["ref"], r["hyp"]) for r in R if r["has_num"] == "0"]
    bk = " / ".join(f"{100 * cer([(r['ref'], r['hyp']) for r in R if a <= float(r['dur']) < b]):.1f}" for a, b in B)
    empty = sum(not r["hyp"] for r in R)
    L0 = lambda r: len(r["ref"].split("|")[0])
    big = sum(len(r["hyp"]) > 2 * L0(r) + 5 for r in R)
    ratio = sum(len(r["hyp"]) for r in R) / sum(L0(r) for r in R)
    rtf = sum(r["sec"] for r in R) / sum(float(r["dur"]) for r in R)
    lines.append(f"{name} | {100 * cer(allp):.1f}% | [{100 * lo:.1f}, {100 * hi:.1f}] | {100 * cer(nonum):.1f}% | {bk} | "
                 f"{empty} | {big} | {ratio:.2f} | {rtf:.3f}")
lines.append("길이별 발화 수: " + " / ".join(str(sum(a <= float(r["dur"]) < b for r in rows)) for a, b in B))
open(f"{SET}/report.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines))
