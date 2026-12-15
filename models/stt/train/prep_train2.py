"""r2 학습 목록(D:/stt_cache/train/train2.csv): 욕을 그대로 받아 적게 하려고 욕 발화를 크게 늘린다.

r1 목록(train.csv)에는 욕 발화가 1% 미만이라 Whisper가 욕을 빼고 적는 버릇(setprof 욕 받아 적기 53%)이 남는다.
- 119 욕: run4 목록의 group=욕설(119VL·119TL) 전부, REP번 반복. (v4 val·test·600통화는 이미 빠진 목록)
- 571 욕: Training TL_D01·D02·D04 전사에서 팀 욕설 정규식(build_confusable_test.PROF)에 걸리는 발화 전부, REP번 반복.
  v4 771통화와 dev 통화는 뺀다. D03은 음성을 안 받아 뺀다.
- 71320 은어·속어(run4 목록 src=71320, 모두 학습 화자): 전부 1번. 넓은 대역 녹음이라 phone=1(학습 때 8kHz로 깎음).
- 나머지는 r1 목록(train.csv)의 119·571 일반 발화로 채워 총 N개(기본 50000). dev는 r1과 같은 dev.csv.
사용법: python -I -X utf8 prep_train2.py
"""
import csv, glob, json, os, random, re, sys, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def text571(t):  # prep_train.py와 같은 정리(철자본, 문장부호 남김). prep_train은 불러오면 목록을 다시 만들어서 복사해 둠
    t = re.sub(r"\(([^()]*)\)\s*/\s*\(([^()]*)\)", r"\1", t)
    t = re.sub(r"\b[a-z]/", " ", t).replace("(())", " ")
    return re.sub(r"\s+", " ", t).strip()


OUT = "D:/stt_cache/train"
N, REP = 50000, 4
TLD = "C:/final/data/aihub/571/007.저음질 전화망 음성인식 데이터/01.데이터/1.Training/라벨링데이터_230316"
rnd = random.Random(1)
src = open("C:/final/kws_ctc/build_confusable_test.py", encoding="utf-8").read()
ns = {"__file__": "C:/final/kws_ctc/build_confusable_test.py"}
cwd = os.getcwd(); os.chdir("C:/final/kws_ctc")
exec(src[:src.index("# ---- ")], ns)
os.chdir(cwd)
PROF = list(ns["PROF"].values()) + [ns["EXTRA_PROF"]]
is_prof = lambda t: any(p.search(t) for p in PROF)

rows = lambda n: list(csv.DictReader(open(f"{OUT}/{n}.csv", encoding="utf-8-sig")))
dev_calls = {r["call"] for r in rows("dev")}
base = rows("train")
man = list(csv.DictReader(open("D:/aihub/run4/manifest.csv", encoding="utf-8-sig")))

p119 = [{"path": r["path"], "sr": 16000, "text": r["text"].strip(), "src": "119욕", "call": r["spk"].split("/")[1], "phone": 0}
        for r in man if r["src"].startswith("119") and r["group"] == "욕설" and 0.4 <= float(r["dur"]) <= 15]
p119 = [r for r in p119 if r["call"] not in dev_calls]
w71320 = [{"path": r["path"], "sr": 16000, "text": r["text"].strip(), "src": "71320", "call": r["spk"], "phone": 1}
          for r in man if r["src"] == "71320" and 0.4 <= float(r["dur"]) <= 15]

v4 = {l.split()[1].split("/", 1)[1] for l in open("D:/aihub/bench/v4_share/bench_v4/calls_571.txt", encoding="utf-8") if l.strip()}
p571 = []
for d in ("D01", "D02", "D04"):
    z = zipfile.ZipFile(f"{TLD}/TL_{d}.zip")
    for n in z.namelist():
        call = os.path.dirname(n)
        if not n.endswith(".json") or call in v4 or call in dev_calls:
            continue
        for u in json.loads(z.read(n))["dataSet"]["dialogs"]:
            t = u["text"]
            if "(())" in t or "u/" in t or not 0.4 <= u["duration"] <= 15 or not is_prof(t):
                continue
            p571.append({"path": u["audioPath"], "sr": 8000, "text": text571(t), "src": "571욕", "call": call, "phone": 0})
print("119 욕", len(p119), "571 욕", len(p571), "71320", len(w71320))

os.makedirs(f"{OUT}/wav571", exist_ok=True)
for d in ("D01", "D02", "D04"):
    sel = [r for r in p571 if r["path"].startswith(d + "/")]
    zs = zipfile.ZipFile(f"D:/aihub/571/train/TS_{d}.zip")
    info = {i.filename: i for i in zs.infolist()}
    for r in sorted(sel, key=lambda r: info[r["path"]].header_offset):  # zip 저장 순서대로(하드디스크 순차 읽기)
        p = f"{OUT}/wav571/{r['path'].replace('/', '_')}"
        if not os.path.exists(p) or os.path.getsize(p) != info[r["path"]].file_size:
            open(p, "wb").write(zs.read(r["path"]))
        r["path"] = p

special = p119 * REP + p571 * REP + w71320
fill = [dict(r, phone=0) for r in rnd.sample(base, N - len(special))]
out = special + fill
rnd.shuffle(out)
with open(f"{OUT}/train2.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["path", "sr", "text", "src", "call", "phone"]); w.writeheader(); w.writerows(out)
from collections import Counter
print("train2", len(out), Counter(r["src"] for r in out))
