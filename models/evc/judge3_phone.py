"""[예비 실험] 모든 음성을 같은 전화 음질(8kHz·300~3400Hz·μ-law)로 통일한 뒤 3단계 판별기 재학습·평가."""
import os, sys, glob, json, re, random, collections, numpy as np, torch, soundfile as sf
import torchaudio.functional as AF
sys.path.insert(0, os.path.dirname(__file__)); from judge import load_wavlm, embed
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)   # 특징값 캐시·결과 저장 폴더
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("CUSHION_DATA", os.path.join(REPO, "data"))
D, K = os.path.join(DATA, "aihub_samples"), os.path.join(DATA, "kesdy18"); random.seed(7); torch.manual_seed(3)
wavlm = load_wavlm()
def phone(x, sr):
    x = torch.as_tensor(x, dtype=torch.float32); x = x.mean(-1) if x.ndim > 1 else x
    if sr != 8000: x = AF.resample(x, sr, 8000)
    x = AF.highpass_biquad(x, 8000, 300.0); x = AF.lowpass_biquad(x, 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    x = AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256)
    return AF.resample(x, 8000, 16000).numpy()
emb = lambda x, sr: embed(wavlm, phone(x, sr))
def cached(name, fn):
    p = f"{OUT}/{name}.pt"
    if os.path.exists(p): return torch.load(p)
    r = fn(); torch.save(r, p); print("cached", name, flush=True); return r
# KESDy18
def f_kesdy():
    out = []
    for i, f in enumerate(sorted(glob.glob(f"{K}/*/*/*/*.wav"))):
        spk, _, emo, fn = f.split("/")[-4:]; x, sr = sf.read(f, dtype="float32")
        out.append((int(spk), emo, re.match(r"\d+_\w+_\w_(\d+)", fn).group(1), emb(x, sr)))
        if i % 500 == 0: print("kesdy", i, flush=True)
    return out
KE = cached("kesdy", f_kesdy)
# 286 (지난번과 같은 문장 번호)
nums = random.sample(range(1, 3001), 300); held = [n for n in random.sample(range(1, 3001), 400) if n not in nums][:60]
raw = lambda e, n: np.fromfile(f"{D}/286/{e}/raw/acriil_{e}_{n:08d}.raw", dtype="<i2").astype(np.float32) / 32768.0
def f_286():
    out = {}
    for i, n in enumerate(nums + held):
        for e in ("ang", "neu", "fea", "hap", "sur"): out[(e, n)] = emb(raw(e, n), 16000)
        if i % 60 == 0: print("286", i, flush=True)
    return out
E286 = cached("e286", f_286)
# 119 통화 (신고자 발화, 1초 이상)
def f_119():
    C = {}
    for f in sorted(glob.glob(f"{D}/71768/02.라벨링데이터/**/*.json", recursive=True)):
        j = json.load(open(f, encoding="utf-8-sig")); w = glob.glob(f"{D}/71768/01.원천데이터/**/{os.path.basename(f)[:-5]}.wav", recursive=True)
        if not w: continue
        x, sr = sf.read(w[0], dtype="float32")
        es = [emb(x[int(u["startAt"] * sr / 1000):int(u["endAt"] * sr / 1000)], sr) for u in j["utterances"] if u["speaker"] == 1 and u["endAt"] - u["startAt"] >= 1000]
        if len(es) >= 3: C[os.path.basename(f)] = (j["sentiment"], es)
    return C
C119 = cached("c119", f_119)
# 71349 말투별, 466 불안
def f_tests():
    S = {}
    for f in glob.glob(f"{D}/71349/02.라벨링데이터/*.json"):
        JJ = json.load(open(f, encoding="utf-8-sig")); JJ = JJ if isinstance(JJ, list) else [JJ]
        for j in JJ:
            for s in j["sentences"]:
                st = s.get("style") or {}; x, sr = sf.read(f"{D}/71349/01.원천데이터/{s['voice_piece']['filename'].split('/')[-1]}", dtype="float32")
                S.setdefault(f"71349 {st.get('style')} {st.get('emotion')}", []).append(emb(x, sr))
    S["466 불안"] = [emb(*sf.read(p, dtype="float32")) for p in random.Random(1).sample(sorted(glob.glob(f"{D}/466/원천데이터/**/*.wav", recursive=True)), 150)]
    return S
TESTS = cached("tests", f_tests)
# ---- 학습 (judge3.py와 같은 구성) ----
calls = sorted(C119); random.Random(3).shuffle(calls); tr_calls, te_calls = calls[:int(len(calls) * .7)], calls[int(len(calls) * .7):]
mean = lambda xs: torch.stack(xs).mean(0)
kn = {s: mean([e for sp, em, _, e in KE if sp == s and em == "neutral"]) for s in range(1, 31)}
n286 = mean([e for (em, n), e in E286.items() if em == "neu"])
def call_items(names):
    out = []
    for c in names:
        sent, es = C119[c]; base = mean(es[:2])
        if sent in ("불안/걱정", "당황/난처"): out += [(e, base, 1) for e in es[2:]]
    return out
LAB = {"angry": 0, "neutral": 2, "happy": 2, "sad": 2}; L286 = {"ang": 0, "fea": 1, "neu": 2, "hap": 2, "sur": 2}
train = [(e, kn[sp], LAB[em]) for sp, em, _, e in KE if sp <= 24] + [(e, n286, L286[em]) for (em, n), e in E286.items() if n in nums] + call_items(tr_calls)
print("학습 수", collections.Counter(l for *_, l in train))
def feats(items, mode): return torch.stack([torch.cat([e, e - b]) if mode == 2 else e for e, b, _ in items])
def fit(mode):
    X = feats(train, mode); y = torch.tensor([l for *_, l in train]); mu, sd = X.mean(0), X.std(0) + 1e-5
    lin = torch.nn.Linear(X.shape[1], 3); o = torch.optim.AdamW(lin.parameters(), lr=1e-2, weight_decay=1e-2)
    cnt = torch.bincount(y, minlength=3).float(); w = cnt.sum() / (3 * cnt)
    for _ in range(400):
        l = torch.nn.functional.cross_entropy(lin((X - mu) / sd), y, weight=w); o.zero_grad(); l.backward(); o.step()
    return (lambda Z: torch.softmax(lin((Z - mu) / sd), -1)), {"state": lin.state_dict(), "mu": mu, "sd": sd}
M = {m: fit(m) for m in (1, 2)}
tests = [(f"KESDy 처음 보는 6명 {em}", [(e, kn[sp], LAB[em]) for sp, emo, _, e in KE if sp >= 25 and emo == em]) for em in ("angry", "neutral", "happy", "sad")]
tests += [(f"286 처음 보는 문장 {e}", [(E286[(e, n)], n286, L286[e]) for n in held]) for e in ("ang", "fea", "hap")]
tests.append(("119 처음 보는 통화(당황·불안)", call_items(te_calls)))
for nm, es in TESTS.items():
    lab = 1 if "불안" in nm else (0 if "분노" in nm else 2)
    tests.append((nm, [(e, mean(es[:i] + es[i + 1:]), lab) for i, e in enumerate(es)]))
names = ["분노", "불안·당황", "그 외"]
print("\n%-30s %-6s %-26s %-26s" % ("시험 세트", "정답", "① 소리만 (분노/불안당황/그외)", "② +기준선"))
for nm, items in tests:
    if not items: continue
    row = []
    for m in (1, 2):
        with torch.no_grad(): p = M[m][0](feats(items, m)).argmax(-1)
        row.append(" / ".join(f"{v:.0%}" for v in torch.bincount(p, minlength=3).float() / len(p)))
    print("%-30s %-6s %-26s %-26s" % (f"{nm} (n={len(items)})", names[items[0][2]], row[0], row[1]))
torch.save({"model1": M[1][1], "model2": M[2][1], "classes": names, "phone": "8kHz,300-3400Hz,mu-law"}, f"{OUT}/judge3_phone.pt")
