"""r3 학습 목록: r2 best에서 이어서, 팀원 4명 녹음을 섞어 시연 목소리에 맞춘다. 팀 안에서만.

팀 녹음(대본이 곧 정답 글, 모두 phone=1 → 학습 때 8kHz로 깎음, 서버 받아 적기와 같게):
- 어투 4명 × 5어투 × 90문장(split_eotu.py → D:/stt_cache/team/eotu.csv)
- 차분한 100문장: 차희성·방현수(D:/aihub/run3/calm100_{hc,hs}/split.csv)
- 욕설 대본 2(36문장, 1~24 욕): 차희성·방현수(team_rec/{hc,hs}_rec_kit)
- 욕설 시험 20문장(1~15 욕): 방현수 1회, 차희성 화난·차분 2회(team_rec/team_rec_{hs,hc})
  (12/9 팀 합의: 팀 녹음은 전부 학습에 쓰고, 시험·시연은 다른 목소리로)
평가용(dev_team): 같은 문장 번호를 모든 사람에게서 뺀다. 어투·차분 100은 10의 배수, 대본 2는 6의 배수, 20문장은 5의 배수.
train3 = 팀 학습 ×REP + r2 목록(train2)에서 무작위 N2개(욕 비율 그대로). dev는 r2와 같은 dev.csv + dev_team.csv.
사용: python -I -X utf8 prep_train3.py
"""
import csv, os, random
from collections import Counter

T, OUT = "C:/final/team_rec", "D:/stt_cache/train"
REP, N2 = 3, 15000
rd = lambda p: list(csv.DictReader(open(p, encoding="utf-8-sig")))
team = []


def add(path, text, who, num, hold, kind):
    team.append(dict(path=path, sr=16000, text=text.strip(), src="팀", call=f"team/{who}", phone=1, kind=kind,
                     split="dev" if hold(num) else "train"))


for r in rd("D:/stt_cache/team/eotu.csv"):
    if r["split"] in ("train", "dev"):
        team.append(dict(path=r["path"], sr=16000, text=r["text"], src="팀", call=r["call"], phone=1, kind="어투_" + r["style"], split=r["split"]))
for who, d in (("차희성", "calm100_hc"), ("방현수", "calm100_hs")):
    for r in rd(f"D:/aihub/run3/{d}/split.csv"):
        add(r["경로"], r["문장"], who, int(r["번호"]), lambda n: n % 10 == 0, "차분100")
for who, d in (("차희성", "hc_rec_kit"), ("방현수", "hs_rec_kit")):
    for r in rd(f"{T}/{d}/rec2_대본.csv"):
        add(f"{T}/{d}/{r['상대경로']}", r["단어_또는_문장"], who, int(r["id"].split("_")[1]), lambda n: n % 6 == 0, "욕대본2")
for who, f in (("방현수", "team_rec_hs/all_hs.csv"), ("차희성", "team_rec_hc/all_hc.csv")):
    for r in rd(f"{T}/{f}"):
        add(f"{T}/{os.path.dirname(f)}/{r['상대경로']}", r["단어_또는_문장"], who, int(r["id"].split("_")[1]), lambda n: n % 5 == 0, "욕시험20")
miss = [r["path"] for r in team if not os.path.exists(r["path"])]
assert not miss, miss[:5]
import soundfile as sf
long_ = [r for r in team if sf.info(r["path"]).duration > 15]   # 학습 창 15초를 넘으면 글과 소리가 어긋나므로 뺌
print("15초 넘어 뺌", len(long_), [os.path.basename(r["path"]) for r in long_][:5])
team = [r for r in team if r not in long_]

tr = [r for r in team if r["split"] == "train"]
dv = [r for r in team if r["split"] == "dev"]
F = ["path", "sr", "text", "src", "call", "phone"]
base = rd(f"{OUT}/train2.csv")
out = [{k: r[k] for k in F} for r in tr] * REP + random.Random(2).sample(base, N2)
random.Random(3).shuffle(out)
for name, rows in (("train3", out), ("dev_team", [{k: r[k] for k in F} for r in dv])):
    with open(f"{OUT}/{name}.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=F); w.writeheader(); w.writerows(rows)
print("팀 학습", Counter((r["call"], r["kind"].split("_")[0]) for r in tr))
print("팀 평가", Counter(r["call"] for r in dv), len(dv))
print("train3", len(out), Counter(r["src"] for r in out))
