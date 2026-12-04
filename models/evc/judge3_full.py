"""3단계 감정 판별기(분노 / 불안·당황 / 그 외) 정식 학습·평가.

원칙
- 화자(또는 통화) 단위로 학습·검증·시험을 나눈다. 한 사람은 한 세트에만 들어간다.
- 판정 기준은 검증 세트로만 고르고, 시험 세트는 마지막에 한 번만 본다.
- 기준선(그 사람의 평소 목소리)에는 평가하는 그 녹음을 넣지 않는다.
- 모든 음성은 같은 전화 음질(8kHz·300~3400Hz·μ-law)로 바꾼 뒤 WavLM 12층 평균을 특징으로 쓴다.

사용법: python evc/judge3_full.py <작업폴더(캐시·결과 저장)>
"""
import glob
import hashlib
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

sys.path.insert(0, os.path.dirname(__file__))
from judge import embed, load_wavlm  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("CUSHION_DATA", os.path.join(REPO, "data"))   # 데이터 폴더(저장소 밖에 두려면 환경 변수로 지정)
OUT = sys.argv[1]
OLD = os.environ.get("CUSHION_PHONE_CACHE", os.path.join(DATA, "models/judge3/cache"))   # judge3_phone.py가 만든 전화 음질 특징값(kesdy·e286·c119)
os.makedirs(OUT, exist_ok=True)
ANGER, DISTRESS, OTHER = 0, 1, 2
NAMES = ["분노", "불안·당황", "그 외"]
_wavlm = None


def wavlm():
    global _wavlm
    if _wavlm is None:
        _wavlm = load_wavlm()
    return _wavlm


def phone(x, sr):
    x = torch.as_tensor(x, dtype=torch.float32)
    x = x.mean(-1) if x.ndim > 1 else x
    if sr != 8000:
        x = AF.resample(x, sr, 8000)
    x = AF.lowpass_biquad(AF.highpass_biquad(x, 8000, 300.0), 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    x = AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256)
    return AF.resample(x, 8000, 16000).numpy()


def emb_file(path, start_ms=None, end_ms=None):
    x, sr = sf.read(path, dtype="float32")
    if start_ms is not None:
        x = x[int(start_ms * sr / 1000):int(end_ms * sr / 1000)]
    return embed(wavlm(), phone(x, sr))


def split_of(key, ratios=(0.7, 0.15)):
    """화자 이름으로 결정되는 고정 분할(실행할 때마다 같음)."""
    h = int(hashlib.md5(key.encode()).hexdigest(), 16) % 1000 / 1000
    return "train" if h < ratios[0] else ("val" if h < ratios[0] + ratios[1] else "test")


def cached(name, items_fn):
    """items_fn() → [(경로, 시작ms, 끝ms, 메타dict)] 를 특징값으로 바꿔 저장(중간 저장 포함)."""
    path = os.path.join(OUT, f"{name}.pt")
    done = torch.load(path) if os.path.exists(path) else []
    items = items_fn()
    for i, (p, a, b, meta) in enumerate(items[len(done):], start=len(done)):
        try:
            done.append(dict(meta, emb=emb_file(p, a, b)))
        except Exception as e:            # 깨진 파일은 건너뜀
            print("skip", p, e)
            done.append(dict(meta, emb=None))
        if (i + 1) % 500 == 0:
            torch.save(done, path)
            print(f"{name} {i + 1}/{len(items)}", flush=True)
    torch.save(done, path)
    return [d for d in done if d["emb"] is not None]


# ---------------------------------------------------------------- 데이터 목록
random.seed(11)
R = []          # 모든 표본: dict(src, spk, label, split, emb, [base_group])

# 1) ETRI 한국어 음성 감정 데이터(30명) — 이전 전화 음질 캐시 재사용
for spk, emo, sent, e in torch.load(os.path.join(OLD, "kesdy.pt")):
    lab = ANGER if emo == "angry" else OTHER
    sp = "train" if spk <= 20 else ("val" if spk <= 25 else "test")
    R.append(dict(src="ETRI", spk=f"etri{spk}", label=lab, split=sp, emb=e, emo=emo))

# 2) 감정 음성합성 데이터셋(1명) — 학습에만
L286 = {"ang": ANGER, "fea": DISTRESS, "neu": OTHER, "hap": OTHER, "sur": OTHER}
for (emo, n), e in torch.load(os.path.join(OLD, "e286.pt")).items():
    R.append(dict(src="감정음성합성", spk="acriil", label=L286[emo], split="train", emb=e, emo=emo))

# 3) 119 신고자(통화 단위 분할) — 이전 캐시, 기준선은 첫 두 발화
for call, (sent, es) in torch.load(os.path.join(OLD, "c119.pt")).items():
    if sent not in ("불안/걱정", "당황/난처"):
        continue
    sp = split_of("119" + call, (0.6, 0.2))
    base = torch.stack(es[:2]).mean(0)
    for e in es[2:]:
        R.append(dict(src="119", spk=call, label=DISTRESS, split=sp, emb=e, emo=sent, base=base))

# 4) 감성 및 발화 스타일별 음성합성 데이터 — 감정 7종(화자 수동 분할) + 발화 스타일
V466 = os.path.join(DATA, "full/감성발화스타일별/VS1")
E466 = {"1.기쁨": OTHER, "2.슬픔": OTHER, "3.분노": ANGER, "4.불안": DISTRESS, "5.상처": OTHER, "6.당황": DISTRESS, "7.중립": OTHER}
S466 = {"test": {"ASH", "HGW", "KTH", "KJE", "SJH"}, "val": {"CHY", "PSB", "JBR", "JYW", "KDD", "BJS", "GTE"}}


def items_466():
    out = []
    for emo, lab in E466.items():
        for d in sorted(glob.glob(f"{V466}/1.감정/{emo}/*")):
            spk = d.rsplit("_", 1)[-1]
            fs = sorted(glob.glob(f"{d}/*.wav"))
            for f in random.Random(spk + emo).sample(fs, min(150, len(fs))):
                out.append((f, None, None, dict(src="스타일별", spk=spk, label=lab, emo=emo[2:])))
    for d in sorted(glob.glob(f"{V466}/2.발화스타일/*/*")):
        spk = d.rsplit("_", 1)[-1]
        fs = sorted(glob.glob(f"{d}/*.wav"))
        for f in random.Random(spk + "style").sample(fs, min(60, len(fs))):
            out.append((f, None, None, dict(src="스타일별", spk=spk, label=OTHER, emo="발화스타일:" + d.split("/")[-2][2:])))
    return out


for r in cached("s466", items_466):
    r["split"] = "test" if r["spk"] in S466["test"] else ("val" if r["spk"] in S466["val"] else "train")
    R.append(r)

# 5) 감성 및 발화스타일 동시 고려 음성합성 데이터 — 낭독자 id로 분할
V713 = os.path.join(DATA, "full/감성발화스타일동시")


def items_71349():
    wav = {os.path.basename(p): p for p in glob.glob(f"{V713}/VS_*/*.wav")}
    groups = defaultdict(list)
    for f in glob.glob(f"{V713}/VL_*/*.json"):
        J = json.load(open(f, encoding="utf-8-sig"))
        for j in (J if isinstance(J, list) else [J]):
            rid = j["reciter"]["id"]
            for s in j["sentences"]:
                st = s.get("style") or s.get("styletag") or {}
                p = wav.get(s["voice_piece"]["filename"].split("/")[-1])
                if p:
                    groups[(rid, st.get("style"), st.get("emotion"))].append((p, st.get("intensity")))
    out = []
    for (rid, style, emo), ps in sorted(groups.items()):
        for p, inten in random.Random(f"{rid}{style}{emo}").sample(ps, min(15, len(ps))):
            out.append((p, None, None, dict(src="동시고려", spk=f"r{rid}", label=ANGER if emo == "분노" else OTHER,
                                            emo=f"{style}:{emo}", intensity=inten)))
    return out


for r in cached("s71349", items_71349):
    r["split"] = split_of("71349" + r["spk"])
    R.append(r)

# 6) 복지 분야 콜센터 상담(스마트폰 녹음, 평범한 상담 대화) — 그 외
V470 = os.path.join(DATA, "aihub_samples/470")


def items_470():
    wav = {os.path.basename(p): p for p in glob.glob(f"{V470}/원천데이터/**/*.wav", recursive=True)}
    by = defaultdict(list)
    for f in glob.glob(f"{V470}/라벨링데이터/**/*.json", recursive=True):
        j = json.load(open(f, encoding="utf-8-sig"))
        m = j["info"][0]["metadata"]
        p = wav.get(j["dialogs"][0]["audioPath"].replace("\\", "/").split("/")[-1])
        if p and float(m.get("sptime_all") or 0) >= 1.0:
            by[m["speaker_id"]].append((p, m["speaker_type"]))
    out = []
    for spk, ps in sorted(by.items()):
        for p, typ in random.Random(spk).sample(ps, min(20, len(ps))):
            out.append((p, None, None, dict(src="복지콜센터", spk=spk, label=OTHER, emo=typ)))
    return out


for r in cached("s470", items_470):
    r["split"] = split_of("470" + r["spk"])
    R.append(r)


# 7) 스타일별 학습용 묶음에서 건진 당황(화자 12명) — 고정 분할: 4명마다 시험1·검증1·학습2
TS466 = os.path.join(DATA, "full/감성발화스타일별/TS/TS2/1.감정/6.당황")
ts_spk = sorted({d.rsplit("_", 1)[-1] for d in glob.glob(f"{TS466}/*")})
TS_SPLIT = {sp: ("test" if i % 4 == 0 else "val" if i % 4 == 1 else "train") for i, sp in enumerate(ts_spk)}


def items_ts466():
    out = []
    for d in sorted(glob.glob(f"{TS466}/*")):
        spk = d.rsplit("_", 1)[-1]; fs = sorted(glob.glob(f"{d}/*.wav"))
        for p in random.Random(spk + "ts당황").sample(fs, min(150, len(fs))):
            out.append((p, None, None, dict(src="스타일별(학습묶음)", spk=spk, label=DISTRESS, emo="당황")))
    return out


for r in cached("s466ts", items_ts466):
    r["split"] = TS_SPLIT[r["spk"]]; R.append(r)

# 7-2) 스타일별 학습용 묶음의 당황×구연체·대화체 — 이미 다른 세트에 있는 화자는 같은 세트로, 새 화자는 말투별로 시험·검증·학습
TS4 = os.path.join(DATA, "full/감성발화스타일별/TS/TS4/4.감정X발화스타일")
_TS4_SEEN = {}
def split_ts4(spk, style_idx):
    if spk in _TS4_SEEN: return _TS4_SEEN[spk]          # 같은 사람은 말투가 달라도 같은 세트
    _TS4_SEEN[spk] = _split_ts4(spk, style_idx); return _TS4_SEEN[spk]
TS4_MANUAL = {"HSJ": "train", "LSW": "train", "HJH": "train", "PMK": "val", "LSJ": "test"}   # 대화체 당황을 학습에 넣기 위해 수동 지정
def _split_ts4(spk, style_idx):
    if spk in S466["test"]: return "test"
    if spk in S466["val"]: return "val"
    if spk in TS_SPLIT: return TS_SPLIT[spk]
    if spk in TS4_MANUAL: return TS4_MANUAL[spk]
    if spk in S466["val"]: return "val"
    if spk in TS_SPLIT: return TS_SPLIT[spk]
    return ("test", "val", "train")[style_idx % 3]
TS4_SPLIT = {}
for st in ("11.당황X구연체", "12.당황X대화체"):
    for i, d in enumerate(sorted(glob.glob(f"{TS4}/{st}/*"))):
        TS4_SPLIT[(st, d.rsplit("_", 1)[-1])] = split_ts4(d.rsplit("_", 1)[-1], i)
print("당황×말투 화자 분할:", TS4_SPLIT, flush=True)


def items_ts4():
    out = []
    for st in ("11.당황X구연체", "12.당황X대화체"):
        for d in sorted(glob.glob(f"{TS4}/{st}/*")):
            spk = d.rsplit("_", 1)[-1]; fs = sorted(glob.glob(f"{d}/*.wav"))
            for p in random.Random(spk + st).sample(fs, min(150, len(fs))):
                out.append((p, None, None, dict(src="스타일별(당황×말투)", spk=spk, label=DISTRESS, emo=st.split(".")[1])))
    return out


for r in cached("s466ts4", items_ts4):
    r["split"] = TS4_SPLIT[("11.당황X구연체" if "구연" in r["emo"] else "12.당황X대화체", r["spk"])]; R.append(r)

# 8) 문학작품 낭송·낭독 — 경로의 낭독자 번호(…/splitted/<장르>/<번호>/…)로 화자 분할
LIT = os.path.join(DATA, "full/문학낭송")
LMAP = {"분노": ANGER, "불안": DISTRESS, "당황": DISTRESS, "기쁨": OTHER, "슬픔": OTHER, "상처": OTHER, "무감정": OTHER}


def items_lit():
    wav = {os.path.basename(p): p for p in glob.glob(f"{LIT}/**/*.wav", recursive=True)}
    lab = json.load(open(glob.glob(os.path.join(DATA, "full/labels_new/485_34043/**/*.json"), recursive=True)[0], encoding="utf-8-sig"))
    groups = defaultdict(list)
    for it in lab:
        for snt in it.get("sentences", []):
            p = wav.get(snt["voice_piece"]["filename"].split("/")[-1]); emos = {st["emotion"] for st in snt.get("styles", [])}
            if p and len(emos) == 1 and (e := emos.pop()) in LMAP:
                groups[(p.split("/")[-2], e)].append(p)
    out = []
    for (spk, e), ps in sorted(groups.items()):
        for p in random.Random(spk + e).sample(ps, min(40, len(ps))):
            out.append((p, None, None, dict(src="문학낭송", spk=f"lit{spk}", label=LMAP[e], emo=e)))
    return out


for r in cached("slit", items_lit):
    r["split"] = split_of("lit" + r["spk"]); R.append(r)

# 9) 감정이 태깅된 자유대화(성인) — 평범한 통화 대화, '그 외'로만. 다운로드가 끝날 때까지 기다린다
FREE = os.path.join(DATA, "full/자유대화성인")
import time
while not re.search(r"끝:", open(os.path.join(DATA, "full/salvage_71631.log"), encoding="utf-8").read()):
    print("자유대화 다운로드 대기 중...", flush=True); time.sleep(300)


def items_free():
    out = []
    for d in sorted(glob.glob(f"{FREE}/spk*")):
        fs = sorted(glob.glob(f"{d}/*.wav"))
        for p in random.Random(d).sample(fs, min(12, len(fs))):
            out.append((p, None, None, dict(src="자유대화", spk=os.path.basename(d), label=OTHER, emo=p.rsplit("_", 1)[-1][:-4])))
    return out


for r in cached("sfree", items_free):
    r["split"] = split_of("free" + r["spk"]); R.append(r)

print("표본 수:", Counter((r["split"], NAMES[r["label"]]) for r in R))

# ---------------------------------------------------------------- 기준선(자기 자신 제외)
by_spk = defaultdict(list)
for i, r in enumerate(R):
    by_spk[(r["src"], r["spk"])].append(i)
for key, idx in by_spk.items():
    calm = [i for i in idx if R[i]["label"] == OTHER]
    sums_c = torch.stack([R[i]["emb"] for i in calm]).sum(0) if calm else None
    sums_a = torch.stack([R[i]["emb"] for i in idx]).sum(0)
    for i in idx:
        if "base" in R[i]:
            continue
        if calm and not (len(calm) == 1 and calm[0] == i):          # 같은 사람의 다른 차분한 발화
            s, n = sums_c - (R[i]["emb"] if R[i]["label"] == OTHER else 0), len(calm) - (R[i]["label"] == OTHER)
            R[i]["base"], R[i]["base_kind"] = s / n, "차분"
        elif len(idx) > 1:                                            # 차분한 발화가 없으면 다른 발화 평균(오염)
            R[i]["base"], R[i]["base_kind"] = (sums_a - R[i]["emb"]) / (len(idx) - 1), "오염"
        else:
            R[i]["base"], R[i]["base_kind"] = R[i]["emb"], "없음"


# ---------------------------------------------------------------- 학습
def X(rs, mode):
    return torch.stack([torch.cat([r["emb"], r["emb"] - r["base"]]) if mode == 2 else r["emb"] for r in rs])


def fit(mode, rs):
    x, y = X(rs, mode), torch.tensor([r["label"] for r in rs])
    mu, sd = x.mean(0), x.std(0) + 1e-5
    lin = torch.nn.Linear(x.shape[1], 3)
    opt = torch.optim.AdamW(lin.parameters(), lr=1e-2, weight_decay=1e-2)
    w = len(y) / (3 * torch.bincount(y, minlength=3).float())
    for _ in range(500):
        loss = torch.nn.functional.cross_entropy(lin((x - mu) / sd), y, weight=w)
        opt.zero_grad(); loss.backward(); opt.step()
    lin.eval()
    return lambda z: torch.softmax(lin((z - mu) / sd), -1).detach(), dict(state=lin.state_dict(), mu=mu, sd=sd)


split = {s: [r for r in R if r["split"] == s] for s in ("train", "val", "test")}
models = {m: fit(m, split["train"]) for m in (1, 2)}
if os.environ.get("USE_SAVED"):          # 확정 판별기(저장본) 그대로 분석: 다시 학습하면 수치가 1%p 안팎 흔들리므로
    _S = torch.load(os.path.join(OUT, "judge3_full.pt"))
    def _load(m):
        st = _S["model%d" % m]; lin = torch.nn.Linear(st["state"]["weight"].shape[1], 3); lin.load_state_dict(st["state"]); lin.eval()
        return (lambda z, lin=lin, st=st: torch.softmax(lin((z - st["mu"]) / st["sd"]), -1).detach()), st
    models = {m: _load(m) for m in (1, 2)}


def anger_rate(model, mode, rs, t):
    if not rs:
        return float("nan")
    return float((model(X(rs, mode))[:, ANGER] >= t).float().mean())


# ---------------------------------------------------------------- 검증 세트로 판정 기준 고르기
grid = [0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.93, 0.95, 0.97, 0.99]
chosen = {}
for m in (1, 2):
    f = models[m][0]
    va = split["val"]
    rows = []
    for t in grid:
        rec = anger_rate(f, m, [r for r in va if r["label"] == ANGER], t)
        fp_d = anger_rate(f, m, [r for r in va if r["label"] == DISTRESS], t)
        fp_o = anger_rate(f, m, [r for r in va if r["label"] == OTHER], t)
        rows.append((t, rec, fp_d, fp_o))
    ok = [x for x in rows if x[2] <= 0.10]
    best = max(ok, key=lambda x: x[1]) if ok else min(rows, key=lambda x: x[2])
    chosen[m] = best[0]
    print(f"\n[검증] 모델 {'①' if m == 1 else '②'} 기준별 (분노 검출 / 불안·당황→분노 / 그 외→분노)")
    for t, rec, fd, fo in rows:
        print(f"  {t:.2f}: {rec:.0%} / {fd:.0%} / {fo:.0%}{'  ← 선택' if t == best[0] else ''}")

# ---------------------------------------------------------------- 시험 세트(한 번만)
print("\n[시험] 선택한 기준으로 한 번만 평가")
groups = defaultdict(list)
for r in split["test"]:
    groups[f"{r['src']} {NAMES[r['label']]}"].append(r)
    groups[f"  └ {r['src']} {r['emo']}"].append(r) if r["src"] in ("동시고려", "스타일별") else None
print("%-36s %6s %14s %14s %14s" % ("시험 묶음", "n", "① 분노 판정", "② 분노 판정", "② 3분류 정답"))
for g in sorted(groups):
    rs = groups[g]
    if len(rs) < 10:
        continue
    with torch.no_grad():
        p2 = models[2][0](X(rs, 2)).argmax(-1)
    acc2 = float((p2 == torch.tensor([r["label"] for r in rs])).float().mean())
    print("%-36s %6d %14s %14s %14s" % (g[:36], len(rs), f"{anger_rate(models[1][0], 1, rs, chosen[1]):.0%}",
                                          f"{anger_rate(models[2][0], 2, rs, chosen[2]):.0%}", f"{acc2:.0%}"))
print("\n기준선 종류(시험):", Counter(r.get("base_kind", "첫 두 발화") for r in split["test"]))
if os.environ.get("USE_SAVED"):
    te = split["test"]
    def rates(m, rs, t):
        return tuple(anger_rate(models[m][0], m, [r for r in rs if r["label"] == L], t) for L in (ANGER, DISTRESS, OTHER))
    print("\n[추가 분석: 시험 세트] 분노 검출 / 불안·당황→분노 / 그 외→분노")
    a, b, c = rates(1, te, 0.9); print(f"  ① 소리만, 기준 0.9 (통화 초반용): {a:.0%} / {b:.1%} / {c:.1%}")
    for k in ("차분", "오염", "첫 두 발화"):
        rs = [r for r in te if r.get("base_kind", "첫 두 발화") == k]
        if not rs: continue
        n = Counter(NAMES[r["label"]] for r in rs)
        a, b, c = rates(2, rs, chosen[2]); a1, b1, c1 = rates(1, rs, 0.9)
        print(f"  기준선 '{k}' n={len(rs)} {dict(n)}\n     ② 0.5: {a:.0%} / {b:.1%} / {c:.1%}   |   ① 0.9: {a1:.0%} / {b1:.1%} / {c1:.1%}")
    # 처음부터 화난 통화 흉내: 분노 녹음의 기준선을 '같은 화자의 다른 분노 녹음 평균'으로 바꿔 ②가 얼마나 잡는지
    from collections import defaultdict as _dd
    g = _dd(list)
    for r in te:
        if r["label"] == ANGER: g[(r["src"], r["spk"])].append(r)
    sim = []
    for rs in g.values():
        if len(rs) < 2: continue
        tot = torch.stack([r["emb"] for r in rs]).sum(0)
        for r in rs:
            sim.append(dict(r, base=(tot - r["emb"]) / (len(rs) - 1)))
    if sim:
        rec2 = anger_rate(models[2][0], 2, sim, chosen[2]); rec1 = anger_rate(models[1][0], 1, sim, 0.9)
        both = float(((models[2][0](X(sim, 2))[:, ANGER] >= chosen[2]) | (models[1][0](X(sim, 1))[:, ANGER] >= 0.9)).float().mean())
        print(f"  [처음부터 화난 통화 흉내] 분노 {len(sim)}개(화자 {len(g)}명), 기준선=같은 화자의 다른 분노 녹음")
        print(f"     ② 0.5 분노 검출 {rec2:.0%} | ① 0.9 {rec1:.0%} | 둘 중 하나 {both:.0%}")
    raise SystemExit(0)
torch.save({"model1": models[1][1], "model2": models[2][1], "threshold": chosen, "classes": NAMES,
            "phone": "8kHz,300-3400Hz,mu-law", "feature": "WavLM-Large layer12 mean"}, os.path.join(OUT, "judge3_full.pt"))
print("저장:", os.path.join(OUT, "judge3_full.pt"))
