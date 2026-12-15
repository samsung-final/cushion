"""119 실제 신고 전화 받아쓰기 시험 세트: 욕 없는 600통화(neg119, v4·run4 학습과 겹치지 않음)의 신고자 발화.

- 신고자 = speaker 1 (현수 12/11 확인: 600통화 0번 = 접수자 97%).
- 뺌: [개인정보]·* 가림 발화(음성도 가려짐), 0.5초 미만·15초 초과.
- 통화당 최대 2개를 뽑고, 그중 N개를 시드 0으로 고름. 숫자·영어가 든 발화는 표시만 하고 남김(has_num).
- 음성은 원래 8kHz 그대로 잘라 D:/stt_cache/set119/wav/에 저장. 정답은 원문(text)과 정규화본(ref).
사용법: python -I -X utf8 make_set119.py
"""
import csv, io, json, os, random, re, sys, zipfile
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import norm

LAB, WAV = "D:/aihub/71768/labels", "D:/aihub/71768/wav_val"
OUT = "D:/stt_cache/set119"
N, PER_CALL = 500, 2

calls = {l.split()[0] for l in open("D:/kws_ctc_cache/bench/v119/neg_calls_119_600.txt", encoding="utf-8")
         if l.strip() and not l.startswith("#")}
cand = []
for vs in sorted(os.listdir(WAV)):
    zl = zipfile.ZipFile(f"{LAB}/{vs.replace('VS_', 'VL_')}")
    for m in zl.namelist():
        if not m.endswith(".json"):
            continue
        d = json.loads(zl.read(m).decode("utf-8-sig"))
        if d["_id"] not in calls:
            continue
        us = [(i, u) for i, u in enumerate(d.get("utterances") or [])
              if u.get("speaker") == 1 and "[개인정보]" not in u["text"] and "*" not in u["text"]
              and norm(u["text"]) and 0.5 <= (u["endAt"] - u["startAt"]) / 1000 <= 15]
        random.Random(d["_id"]).shuffle(us)
        cand += [(vs, d["_id"], i, u) for i, u in us[:PER_CALL]]
print("후보", len(cand), "통화", len({c[1] for c in cand}))
os.makedirs(f"{OUT}/wav", exist_ok=True)
rows, zs = [], {}
for vs, cid, i, u in sorted(random.Random(0).sample(cand, N), key=lambda c: (c[0], c[1], c[2])):
    z = zs.setdefault(vs, zipfile.ZipFile(f"{WAV}/{vs}"))
    name = next(n for n in z.namelist() if n.endswith(".wav") and n.rsplit("/", 1)[-1].startswith(cid))
    y, sr = sf.read(io.BytesIO(z.read(name)), dtype="float32", always_2d=True)
    x = y.mean(1)[int(u["startAt"] * sr / 1000):int(u["endAt"] * sr / 1000)]
    path = f"{OUT}/wav/{cid}_{i:03d}.wav"
    sf.write(path, x, sr, subtype="PCM_16")
    t = u["text"].strip()
    rows.append({"path": path, "call": cid, "idx": i, "sr": sr, "dur": round(len(x) / sr, 3),
                 "has_num": int(bool(re.search(r"[0-9A-Za-z]", t))), "text": t, "ref": norm(t)})
with open(f"{OUT}/list.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print("세트", len(rows), "통화", len({r["call"] for r in rows}), "숫자·영어", sum(r["has_num"] for r in rows),
      "시간", round(sum(r["dur"] for r in rows) / 60, 1), "분", "표본율", {r["sr"] for r in rows})
