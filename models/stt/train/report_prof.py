"""setprof 채점: 묵음 맥락 확인에 필요한 것 = 욕 낱말과 헷갈리는 일반 말을 맞게 받아 적는가.

- 욕 받아 적기율: 욕 클립의 v4 욕 낱말마다, 받아 적은 글에 그 낱말(아래 WORD 정규식, 띄어쓰기 지운 글 기준)이 있는 비율.
  존나는 묵음 대상이 아니라 뺀다.
- 일반 말 받아 적기율: 욕 없는 헷갈리는 말 클립에서, 받아 적은 글에 그 말("새끼", "꺼져" 등)이 있는 비율.
- CER: 욕 클립 / 일반 말 클립 따로(앞뒤 맥락까지 맞게 적는지).
사용법: python -I -X utf8 report_prof.py whisper_guard15 ft_best ...
"""
import csv, os, re, sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import cer, norm

SET = "D:/stt_cache/setprof"
WORD = {"씨발": "씨발|시발|씨빨|씨팔|시팔|씨바|시바|씨벌|씨부|쓰발|씨|시빨", "새끼": "새끼|새기|색기|쌔끼|섀끼", "지랄": "지랄",
        "병신": "병신|븅신|빙신|병싄", "미친놈류": "미친|미칀|미틴", "개소리": "개소리", "닥쳐": "닥쳐|닥치|닥처",
        "꺼져": "꺼져|꺼지|꺼저", "대가리(단독)": "대가리", "아가리·주둥이·대가리": "아가리|주둥이|대가리", "뒤져": "뒤져|뒈져|뒤지|디져",
        "개같다": "개같|개가튼", "또라이": "또라이|돌아이|똘아이"}
rows = list(csv.DictReader(open(f"{SET}/list.csv", encoding="utf-8-sig")))
print("이름 | 욕 받아 적기 | 낱말별 | 일반 말 받아 적기 | CER 욕 클립 / 일반 말 클립")
for name in sys.argv[1:]:
    H = {h["path"]: h["hyp"] for h in csv.DictReader(open(f"{SET}/hyp_{name}.csv", encoding="utf-8-sig"))}
    hit, tot = defaultdict(int), defaultdict(int)
    for r in rows:
        for w in filter(None, r["prof"].split(";")):
            if w == "존나" or w not in WORD:
                continue
            tot[w] += 1; hit[w] += bool(re.search(WORD[w], H[r["path"]]))
    conf = [r for r in rows if not r["prof"] and r["confusable"] in WORD]
    chit = sum(bool(re.search(WORD[r["confusable"]], H[r["path"]])) for r in conf)
    per = " ".join(f"{w} {hit[w]}/{tot[w]}" for w in sorted(tot, key=lambda w: -tot[w]))
    c1 = cer([(r["ref"], H[r["path"]]) for r in rows if r["prof"]])
    c2 = cer([(r["ref"], H[r["path"]]) for r in rows if not r["prof"]])
    print(f"{name} | {sum(hit.values())}/{sum(tot.values())} ({100 * sum(hit.values()) / sum(tot.values()):.1f}%) | {per} | "
          f"{chit}/{len(conf)} ({100 * chit / len(conf):.1f}%) | {100 * c1:.1f}% / {100 * c2:.1f}%")
