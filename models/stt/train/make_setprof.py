"""묵음 맥락 확인용 시험 세트(setprof): 욕설 필터 v4 val의 실제 전화 클립(119 164개 + 571 523개).

- 욕 클립(prof 있음)과, 욕처럼 들리는 일반 말 클립(confusable: "고양이 새끼", "꺼져" 등)이 섞여 있다.
- v4 val만 쓴다(test는 보지 않음). 이 통화들은 STT 학습 목록(prep_train.py)에서 모두 빠져 있다.
- 음성은 원래 위치를 그대로 가리킨다(복사 안 함). ref: 119는 norm(text), 571은 철자|발음(cer.refs571).
- 열 prof = v4 라벨의 욕 낱말(;로 이음), confusable = 헷갈리는 일반 말.
사용법: python -I -X utf8 make_setprof.py
"""
import csv, json, os, re, sys
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import norm, refs571

V4 = "D:/aihub/bench/v4_share"
ROOT = {"71768": f"{V4}/71768", "from_heesung/571": "C:/final/data/aihub/571"}
OUT = "D:/stt_cache/setprof"
rows = []
for l in open(f"{V4}/bench_v4/manifest_val.jsonl", encoding="utf-8"):
    r = json.loads(l)
    if r["source"] not in ("571", "71768"):
        continue
    path = f"{ROOT[r['file_root']]}/{r['file']}"
    t = r["text"].strip()
    ref = "|".join(dict.fromkeys(refs571(t))) if r["source"] == "571" else norm(t)
    rows.append({"path": path, "call": r["call"], "src": r["source"], "sr": sf.info(path).samplerate, "dur": r["dur"],
                 "has_num": int(bool(re.search(r"[0-9A-Za-z]", re.sub(r"\b[a-z]/", "", t)))), "text": t, "ref": ref,
                 "prof": ";".join(sorted({p[0] for p in r["prof"]})), "confusable": r.get("confusable") or ""})
os.makedirs(OUT, exist_ok=True)
with open(f"{OUT}/list.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
for s in ("71768", "571"):
    x = [r for r in rows if r["src"] == s]
    print(s, len(x), "욕", sum(bool(r["prof"]) for r in x), "헷갈리는 말만", sum(bool(r["confusable"]) and not r["prof"] for r in x),
          "표본율", {r["sr"] for r in x})
