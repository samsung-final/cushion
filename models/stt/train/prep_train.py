"""Whisper 미세조정 학습 목록: D:/stt_cache/train/{train,dev}.csv (열: path, sr, text, src, call).

- 119: run4 CTC 학습 목록(D:/aihub/run4/manifest.csv의 119VL·119TL, 16kHz로 잘라 둔 발화). 이 목록은 이미
  v4 val·test 통화, 600통화(set119 출처), 내 119 측정·협박 시험 통화를 뺀 것이다. 숫자·영어·[개인정보] 발화도 빠져 있다.
- 571: Training TS_D02 발화(상담사·고객 모두). v4 목록 771통화는 모두 Training에 있어 뺀다(욕설 필터 평가 오염 방지).
  set571은 Validation이라 겹치지 않는다. 정답은 철자본(cer.refs571과 같은 정리, 문장부호는 남김).
- dev: 출처마다 학습에 안 쓰는 60통화를 떼어 300발화. 최종 평가(set119·set571)는 학습 뒤 한 번만 쓴다.
- 길이 0.4~15초(15초 입력 창). 571 음성은 zip에서 꺼내 D:/stt_cache/train/wav571/에 8kHz 그대로 저장.
사용법: python -I -X utf8 prep_train.py [발화 수(출처당), 기본 25000]
"""
import csv, json, os, random, re, sys, zipfile
from collections import defaultdict

OUT = "D:/stt_cache/train"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 25000
DEV_CALLS, DEV_N = 60, 300
TL = "C:/final/data/aihub/571/007.저음질 전화망 음성인식 데이터/01.데이터/1.Training/라벨링데이터_230316/TL_D02.zip"
TS = "D:/aihub/571/train/TS_D02.zip"
rnd = random.Random(0)


def text571(t):
    t = re.sub(r"\(([^()]*)\)\s*/\s*\(([^()]*)\)", r"\1", t)
    t = re.sub(r"\b[a-z]/", " ", t).replace("(())", " ")
    return re.sub(r"\s+", " ", t).strip()


def split(rows):
    by = defaultdict(list)
    for r in rows:
        by[r["call"]].append(r)
    calls = sorted(by); rnd.shuffle(calls)
    dev = [r for c in calls[:DEV_CALLS] for r in by[c]]
    tr = [r for c in calls[DEV_CALLS:] for r in by[c]]
    return rnd.sample(tr, min(N, len(tr))), rnd.sample(dev, min(DEV_N, len(dev)))


# 119
set119 = {l.split()[0] for l in open("D:/kws_ctc_cache/bench/v119/neg_calls_119_600.txt", encoding="utf-8") if l.strip() and not l.startswith("#")}
r119 = []
for r in csv.DictReader(open("D:/aihub/run4/manifest.csv", encoding="utf-8-sig")):
    if r["src"].startswith("119") and 0.4 <= float(r["dur"]) <= 15:
        call = r["spk"].split("/")[1]
        r119.append({"path": r["path"], "sr": 16000, "text": r["text"].strip(), "src": "119", "call": call})
assert not {r["call"] for r in r119} & set119, "set119 통화가 학습 목록에 있음"
tr119, dev119 = split(r119)
print("119 후보", len(r119), "학습", len(tr119), "dev", len(dev119))

# 571
v4 = {l.split()[1].split("/", 1)[1] for l in open("D:/aihub/bench/v4_share/bench_v4/calls_571.txt", encoding="utf-8") if l.strip()}
z = zipfile.ZipFile(TL)
r571 = []
for n in z.namelist():
    if not n.endswith(".json") or os.path.dirname(n) in v4:
        continue
    for u in json.loads(z.read(n))["dataSet"]["dialogs"]:
        t = u["text"]
        if "(())" in t or "u/" in t or not 0.4 <= u["duration"] <= 15 or not re.search(r"[가-힣]", text571(t)):
            continue
        r571.append({"path": u["audioPath"], "sr": 8000, "text": text571(t), "src": "571", "call": os.path.dirname(n)})
tr571, dev571 = split(r571)
print("571 후보", len(r571), "학습", len(tr571), "dev", len(dev571))
os.makedirs(f"{OUT}/wav571", exist_ok=True)
zs = zipfile.ZipFile(TS)
info = {i.filename: i for i in zs.infolist()}
# zip 안 저장 순서대로 꺼낸다(하드디스크에서 무작위 순서로 읽으면 수십 배 느림). 크기가 다른 파일(중간에 끊긴 것)은 다시 꺼냄.
for r in sorted(tr571 + dev571, key=lambda r: info[r["path"]].header_offset):
    p = f"{OUT}/wav571/{r['path'].replace('/', '_')}"
    if not os.path.exists(p) or os.path.getsize(p) != info[r["path"]].file_size:
        open(p, "wb").write(zs.read(r["path"]))
    r["path"] = p

for name, rows in (("train", tr119 + tr571), ("dev", dev119 + dev571)):
    rnd.shuffle(rows)
    with open(f"{OUT}/{name}.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["path", "sr", "text", "src", "call"]); w.writeheader(); w.writerows(rows)
    print(name, len(rows))
