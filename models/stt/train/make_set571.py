"""571 저음질 전화망 상담 통화 받아쓰기 시험 세트: Validation 통화 중 v4 목록(calls_571.txt의 val·test)에 없는 통화의 고객 발화.

- STT 학습은 571 Training(TS)으로 하므로 이 세트와 겹치지 않는다. v4 val·test 통화는 욕설 필터 평가용이라 뺀다.
- 뺌: 알아듣기 어려움 표시 "(())"나 u/ 가 든 발화, 0.5초 미만·15초 초과, 정리 뒤 빈 발화.
- 통화당 최대 2개, 그중 N개를 시드 0으로. 정답 ref = "철자본|발음본"(cer.refs571), has_num = 숫자·영어 든 발화.
- 음성은 571 발화 파일(8kHz) 그대로 D:/stt_cache/set571/wav/에 복사.
사용법: python -I -X utf8 make_set571.py
"""
import csv, glob, json, os, random, re, sys, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import refs571

L = "D:/aihub/571/val"
OUT = "D:/stt_cache/set571"
N, PER_CALL = 500, 2
v4 = {l.split()[1].split("/", 1)[1] for l in open("D:/aihub/bench/v4_share/bench_v4/calls_571.txt", encoding="utf-8") if l.strip()}
cand, ncall = [], 0
for zp in sorted(glob.glob(f"{L}/VL_*.zip")):
    z = zipfile.ZipFile(zp)
    for n in z.namelist():
        if not n.endswith(".json") or os.path.dirname(n) in v4:
            continue
        d = json.loads(z.read(n))["dataSet"]; ncall += 1
        role = {s["id"]: re.sub(r"\d", "", s["type"]) for s in d["typeInfo"]["speakers"]}
        us = [u for u in d["dialogs"] if role.get(u["speaker"]) == "고객" and 0.5 <= u["duration"] <= 15
              and "(())" not in u["text"] and "u/" not in u["text"] and all(refs571(u["text"]))]
        random.Random(n).shuffle(us)
        cand += [(zp, os.path.dirname(n), u) for u in us[:PER_CALL]]
print("v4 밖 통화", ncall, "후보", len(cand))
os.makedirs(f"{OUT}/wav", exist_ok=True)
rows, zs = [], {}
for zp, call, u in sorted(random.Random(0).sample(cand, N), key=lambda c: c[2]["audioPath"]):
    z = zs.setdefault(zp, zipfile.ZipFile(zp.replace("VL_", "VS_")))
    path = f"{OUT}/wav/{u['audioPath'].replace('/', '_')}"
    open(path, "wb").write(z.read(u["audioPath"]))
    t = u["text"].strip()
    rows.append({"path": path, "call": call, "idx": u["audioPath"], "sr": 8000, "dur": u["duration"],
                 "has_num": int(bool(re.search(r"[0-9A-Za-z]", re.sub(r"\b[a-z]/", "", t)))), "text": t, "ref": "|".join(dict.fromkeys(refs571(t)))})
with open(f"{OUT}/list.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
import soundfile as sf
print("세트", len(rows), "통화", len({r["call"] for r in rows}), "숫자·영어", sum(r["has_num"] for r in rows),
      "시간", round(sum(r["dur"] for r in rows) / 60, 1), "분", "표본율", {sf.info(r["path"]).samplerate for r in rows[:50]})
