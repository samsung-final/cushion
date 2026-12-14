"""잡음 제거 모델 깊은 검토(평가가 맞는지, 모델이 어디서 약한지, 말소리 내용을 지키는지).

1. 합성 시험(evaluate.py와 같은 300개: test 화자·잡음, SNR -5~20dB, 6초)에서
   - 우리 모델 / 정답 마스크(같은 STFT, 크기 1 이하 복소 마스크 = 이 모델 방식의 상한) / 정답 크기 마스크(IRM)
   - 우리 마스크를 말소리와 잡음에 따로 씌워: 말소리 손상(SI-SDR) / 잡음 감쇠(dB)
   - DNSMOS: 원래 크기 그대로 vs -26dBFS로 맞춘 것(크기에 따라 점수가 흔들리는지)
   - 발음기호 인식(팩의 CTC 모델, 전화 음질로 바꿔 넣음)의 오류율: 깨끗한 음성에서 읽은 발음열이 기준
   - 목소리 변환 입력(WavLM 6층) 특징이 깨끗한 음성 특징과 얼마나 같은지(코사인), kNN 매칭 1등 조각이 같은 비율
2. 잡음 파일별 SI-SDR 개선(SNR 0·10dB, 파일마다 8개) + 합성 잡음(웅성거림·백색·분홍·갈색·웅 소리)
3. 학습/검증/시험 화자에서 같은 방법으로 SI-SDR 개선(덜 배웠는지 vs 외웠는지)
4. demo 원음(실제 녹음)을 얼마나 바꾸는지

실행: python -I -X utf8 review.py [--ckpt 경로] [--n 50]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PACK = os.environ.get("CUSHION_PACK", os.path.dirname(os.path.dirname(HERE)))   # 시연 팩 폴더(filter/·voice/·demo/). 저장소에서는 CUSHION_PACK=<팩>
sys.path.insert(0, HERE)
import evaluate as ev  # noqa: E402  (경로·환경 변수·DNSMOS)
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from pystoi import stoi  # noqa: E402

import denoise_stream as ds  # noqa: E402
import train as T  # noqa: E402

sys.path.insert(0, os.path.join(PACK, "filter", "ctc_kws_run3"))
import ctc_kws  # noqa: E402
from transformers import Wav2Vec2ForCTC  # noqa: E402

SR, DEV, SNRS = 16000, "cuda", (-5, 0, 5, 10, 15, 20)


def norm26(w):
    return w / (np.sqrt(np.mean(w ** 2)) + 1e-9) * 10 ** (-26 / 20)


def edit(a, b):
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return d[-1]


class Tools:
    def __init__(self, ckpt, model="ours", light=False):
        if model == "df3":                                   # 비교: DeepFilterNet3(마스크를 꺼낼 수 없어 말소리 손상·잡음 감쇠 나누기는 빠짐)
            from df3_client import DF3
            self.dn, self.enh = None, DF3()
        else:
            self.dn = ds.Denoiser(ckpt, device=DEV)
            self.enh = self.dn
        self.mos = ev.DNSMOS()
        self.w2v = None
        if light:                                            # GPU 큰 모델(발음기호 인식·WavLM) 없이: 말소리 내용 지표는 빠짐
            return
        self.w2v = Wav2Vec2ForCTC.from_pretrained(os.path.join(PACK, "filter/ctc_kws_run3/model")).to(DEV).eval().half()
        voc = json.load(open(os.path.join(PACK, "filter/ctc_kws_run3/vocab.json"), encoding="utf-8"))
        self.drop = {voc["[PAD]"], voc["|"]}
        self.knn = torch.hub.load(os.path.join(PACK, "voice/knnvc"), "knn_vc", source="local", prematched=True, pretrained=True, device=DEV)
        pool = torch.load(os.path.join(PACK, "voice/voices/choi.pt"), map_location="cpu").float()
        self.pool_n = F.normalize(pool, dim=-1).to(DEV).half()
        self.pool = pool.to(DEV).half()

    @torch.no_grad()
    def phones(self, x):
        q = ctc_kws.phone_quality(torch.as_tensor(np.asarray(x), dtype=torch.float32)).float()
        q = (q - q.mean()) / (q.std() + 1e-7)
        ids = self.w2v(q[None].to(DEV).half()).logits[0].argmax(-1).tolist()
        out, prev = [], None
        for i in ids:
            if i != prev and i not in self.drop:
                out.append(i)
            prev = i
        return out

    @torch.no_grad()
    def feats(self, x):
        f = self.knn.get_features(torch.as_tensor(np.asarray(x), dtype=torch.float32)).float()
        s = F.normalize(f, dim=-1).half() @ self.pool_n.T
        idx = s.topk(4, dim=-1).indices
        return f, self.pool[idx].float().mean(1), idx[:, 0]


def masks(tl, x, s):
    """→ 모델 출력, (우리 모델만) 마스크를 말소리·잡음에 따로 씌운 것, 정답 복소 마스크(크기 1 이하), 정답 크기 마스크."""
    n, L = x - s, x.shape[1]
    X, S, N = ds.stft(x), ds.stft(s), ds.stft(n)
    Mo = S * X.conj() / (X.abs() ** 2 + 1e-12)
    Mo = Mo * torch.clamp(1 / Mo.abs().clamp_min(1e-12), max=1.0)
    irm = torch.sqrt(S.abs() ** 2 / (S.abs() ** 2 + N.abs() ** 2 + 1e-12))
    o = dict(crm=ds.istft(Mo * X, L), irm=ds.istft(irm * X, L))
    if tl.dn is None:
        o["enh"] = tl.enh.batch(x)
        return o
    with torch.no_grad():
        Y = tl.dn.net(X)[0]
    M = Y * X.conj() / (X.abs() ** 2 + 1e-12)
    o.update(enh=ds.istft(Y, L), ys=ds.istft(M * S, L), yn=ds.istft(M * N, L))
    return o


def synthetic(tl, n):
    bank = T.Bank("test", min_snr=0)
    rng, g = np.random.default_rng(7), torch.Generator(DEV).manual_seed(7)
    rows = []
    for snr in SNRS:
        x, s = T.make_batch(bank, rng, g, n, 6 * SR, DEV, snr=[snr] * n)
        o = masks(tl, x, s)
        si = {k: T.si_sdr(v, s).cpu().numpy() for k, v in dict(noisy=x, **o).items() if k != "yn"}
        na = (10 * torch.log10((x - s).pow(2).sum(1) / o["yn"].pow(2).sum(1).clamp_min(1e-12))).cpu().numpy() if "yn" in o else np.full(n, np.nan)
        w = {k: v.cpu().numpy() for k, v in dict(clean=s, noisy=x, enh=o["enh"], crm=o["crm"]).items()}
        for i in range(n):
            r = dict(snr=snr, na=float(na[i]), si_ys=float("nan"))
            r.update({f"si_{k}": float(v[i]) for k, v in si.items()})
            for k in ("noisy", "enh", "crm"):
                r[f"estoi_{k}"] = float(stoi(w["clean"][i], w[k][i], SR, extended=True))
            for k in ("clean", "noisy", "enh", "crm"):
                r[f"mos26_{k}"] = [float(v) for v in tl.mos(norm26(w[k][i]))]
            for k in ("clean", "enh"):
                r[f"mosraw_{k}"] = [float(v) for v in tl.mos(w[k][i])]
            r["level_dbfs"] = float(20 * np.log10(np.sqrt(np.mean(w["clean"][i] ** 2)) + 1e-12))
            rows.append(r)
            if tl.w2v is None:
                continue
            ref = tl.phones(w["clean"][i])
            fc, mc, ic = tl.feats(w["clean"][i])
            r["n_ph"] = len(ref)
            for k in ("noisy", "enh", "crm"):
                r[f"per_{k}"] = edit(tl.phones(w[k][i]), ref) / max(1, len(ref))
                f, m, ix = tl.feats(w[k][i])
                L = min(len(f), len(fc))
                r[f"fcos_{k}"] = float(F.cosine_similarity(f[:L], fc[:L], dim=-1).mean())
                r[f"mcos_{k}"] = float(F.cosine_similarity(m[:L], mc[:L], dim=-1).mean())
                r[f"top1_{k}"] = float((ix[:L] == ic[:L]).float().mean())
        print(f"  합성 SNR {snr:+d}dB 끝", flush=True)
    return rows


def mix(s, nz, snr):
    """s, nz [B, L] torch. 말소리 구간 기준 SNR, 말소리 -26dBFS."""
    nz = nz - nz.mean(1, keepdim=True)
    a = T.active_rms(s)
    nz = nz / T.rms(nz)[:, None] * (a / 10 ** (snr / 20))[:, None]
    gain = 10 ** (-26 / 20) / a
    s, nz = s * gain[:, None], nz * gain[:, None]
    pk = (s + nz).abs().max(1).values
    sc = torch.where(pk > 0.99, 0.99 / pk, torch.ones_like(pk))[:, None]
    return (s + nz) * sc, s * sc


def per_noise(tl, B=8):
    bank = T.Bank("test", min_snr=0)
    names = json.load(open(os.path.join(T.DATA, "noise_test_names.json"), encoding="utf-8"))
    rng, g = np.random.default_rng(3), torch.Generator(DEV).manual_seed(3)
    L = 6 * SR
    srcs = []
    for fi, name in enumerate(names):
        st, ln = bank.nidx[fi]
        seg = bank.nz[st:st + ln].astype(np.float32) / 32768
        seg = np.tile(seg, L // len(seg) + 2)
        srcs.append((name, lambda seg=seg: np.stack([seg[o:o + L] for o in rng.integers(0, len(seg) - L, B)])))
    t = torch.arange(L, device=DEV)

    def shaped(beta):
        W = torch.fft.rfft(torch.randn(B, L, generator=g, device=DEV))
        f = torch.arange(1, W.shape[1] + 1, device=DEV)
        return torch.fft.irfft(W * f[None] ** (-beta / 2), L).cpu().numpy()
    srcs += [("합성:웅성거림(5명)", lambda: sum(bank.speech(rng, B, L) for _ in range(5))), ("합성:백색", lambda: shaped(0.0)),
             ("합성:분홍", lambda: shaped(1.0)), ("합성:갈색", lambda: shaped(2.0)), ("합성:웅 소리", lambda: T.hum(B, L, g, DEV).cpu().numpy())]
    out = []
    for name, get in srcs:
        r = dict(noise=name)
        for snr in (0, 10):
            s = torch.from_numpy(bank.speech(rng, B, L)).to(DEV)
            x, s = mix(s, torch.as_tensor(get(), device=DEV, dtype=torch.float32), snr)
            o = masks(tl, x, s)
            base = T.si_sdr(x, s)
            r[f"i{snr}"] = float((T.si_sdr(o["enh"], s) - base).mean())
            r[f"o{snr}"] = float((T.si_sdr(o["crm"], s) - base).mean())
            r[f"d{snr}"] = float(T.si_sdr(o["ys"], s).mean()) if "ys" in o else float("nan")
        out.append(r)
    return out


def split_fit(tl, n=50):
    """학습·검증·시험 화자에서 같은 방법(SNR 6단계 × n)으로 SI-SDR 개선. 학습 데이터는 메모리에 다 올리지 않고 디스크에서 읽음."""
    res = {}
    load = np.load
    for split in ("train", "val", "test"):
        np.load = lambda f, *a, **k: load(f, *a, mmap_mode="r", **k)
        try:
            bank = T.Bank(split, min_snr=35 if split != "test" else 0)
        finally:
            np.load = load
        rng, g = np.random.default_rng(5), torch.Generator(DEV).manual_seed(5)
        imp = []
        for snr in SNRS:
            x, s = T.make_batch(bank, rng, g, n, 6 * SR, DEV, snr=[snr] * n)
            with torch.no_grad():
                y = ds.istft(tl.dn.net(ds.stft(x))[0], x.shape[1])
            imp.append(float((T.si_sdr(y, s) - T.si_sdr(x, s)).mean()))
        res[split] = imp
        del bank
    return res


def demo(tl):
    out = []
    d = os.path.join(PACK, "demo")
    for f in sorted(x for x in os.listdir(d) if x.endswith(".wav")):
        x = sf.read(os.path.join(d, f), dtype="float32")[0]
        y = tl.enh.enhance(x)
        X = np.abs(np.fft.rfft(x)) ** 2
        fr = np.fft.rfftfreq(len(x), 1 / SR)
        per = float("nan")
        if tl.w2v is not None:
            ref = tl.phones(x)
            per = edit(tl.phones(y), ref) / max(1, len(ref))
        out.append(dict(file=f, sec=len(x) / SR, hf=float(X[fr > 4000].sum() / X.sum()),
                        si=float(T.si_sdr(torch.from_numpy(y)[None], torch.from_numpy(x)[None])[0]),
                        removed_db=float(10 * np.log10(np.sum(x ** 2) / max(np.sum(y ** 2), 1e-12))),
                        per=per,
                        mos_x=[float(v) for v in tl.mos(norm26(x))], mos_y=[float(v) for v in tl.mos(norm26(y))]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="D:/cushion_denoise/runs/run1/best.pt")
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--out", default="D:/cushion_denoise/review")
    ap.add_argument("--model", default="ours", choices=["ours", "df3"], help="df3 = DeepFilterNet3 비교(df3_client.py)")
    ap.add_argument("--kws", action="store_true", help="욕설 필터 영향도(evaluate.py와 같은 계산)")
    ap.add_argument("--light", action="store_true", help="GPU 큰 모델 없이(학습 중일 때): 발음기호·WavLM 지표 빠짐")
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "examples"), exist_ok=True)
    tl = Tools(a.ckpt, a.model, a.light)
    rep = {"ckpt": a.ckpt if a.model == "ours" else "DeepFilterNet3"}
    print("1. 합성 시험", flush=True)
    rep["synthetic"] = synthetic(tl, a.n)
    print("2. 잡음별", flush=True)
    rep["per_noise"] = per_noise(tl)
    if tl.dn is not None:
        print("3. 학습/검증/시험", flush=True)
        rep["split_fit"] = split_fit(tl, a.n)
    print("4. demo 원음", flush=True)
    rep["demo"] = demo(tl)
    if a.kws:
        print("5. 욕설 필터 영향", flush=True)
        rep["kws"], rep["kws_ref"] = ev.kws_part(tl.enh, a.out)
    json.dump(rep, open(os.path.join(a.out, "review.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    report(rep)


def report(rep):
    rows = rep["synthetic"]
    m = lambda rs, k, i=None: np.mean([r.get(k, np.nan) if i is None else r[k][i] for r in rs])  # noqa: E731
    print("\n[1] 합성 시험  SNR | SI-SDR 잡음 / 우리 / 정답복소 / 정답IRM | 말소리 손상 SI-SDR | 잡음 감쇠 dB | ESTOI 잡음/우리/정답")
    for snr in SNRS + ("전체",):
        rs = [r for r in rows if snr == "전체" or r["snr"] == snr]
        print(f"  {str(snr):>4} | {m(rs, 'si_noisy'):6.2f} / {m(rs, 'si_enh'):6.2f} / {m(rs, 'si_crm'):6.2f} / {m(rs, 'si_irm'):6.2f} | "
              f"{m(rs, 'si_ys'):6.2f} | {m(rs, 'na'):5.1f} | {m(rs, 'estoi_noisy'):.3f}/{m(rs, 'estoi_enh'):.3f}/{m(rs, 'estoi_crm'):.3f}")
    print("\n    DNSMOS OVRL(-26dBFS로 맞춤) 깨끗 / 잡음 / 우리 / 정답 | 원래 크기 깨끗 / 우리 | SIG 우리 | BAK 우리")
    for snr in SNRS + ("전체",):
        rs = [r for r in rows if snr == "전체" or r["snr"] == snr]
        print(f"  {str(snr):>4} | {m(rs, 'mos26_clean', 2):.2f} / {m(rs, 'mos26_noisy', 2):.2f} / {m(rs, 'mos26_enh', 2):.2f} / {m(rs, 'mos26_crm', 2):.2f} | "
              f"{m(rs, 'mosraw_clean', 2):.2f} / {m(rs, 'mosraw_enh', 2):.2f} | {m(rs, 'mos26_enh', 0):.2f} | {m(rs, 'mos26_enh', 1):.2f}")
    lv = np.array([r["level_dbfs"] for r in rows]); dc = np.array([r["mosraw_clean"][2] - r["mos26_clean"][2] for r in rows])
    print(f"    크기 영향: 깨끗한 음성 원래 크기 OVRL - 맞춘 OVRL, 크기 -35dBFS 미만 {dc[lv < -35].mean():+.2f} ({(lv < -35).sum()}개), "
          f"-25dBFS 이상 {dc[lv >= -25].mean():+.2f} ({(lv >= -25).sum()}개)")
    print("\n    말소리 내용: 발음기호 오류율(깨끗한 음성 인식 결과 기준) 잡음/우리/정답 | WavLM 6층 코사인 잡음/우리/정답 | kNN 1등 같은 비율 잡음/우리/정답")
    for snr in SNRS + ("전체",):
        rs = [r for r in rows if snr == "전체" or r["snr"] == snr]
        print(f"  {str(snr):>4} | {m(rs, 'per_noisy'):.3f}/{m(rs, 'per_enh'):.3f}/{m(rs, 'per_crm'):.3f} | "
              f"{m(rs, 'fcos_noisy'):.3f}/{m(rs, 'fcos_enh'):.3f}/{m(rs, 'fcos_crm'):.3f} | {m(rs, 'top1_noisy'):.3f}/{m(rs, 'top1_enh'):.3f}/{m(rs, 'top1_crm'):.3f}")
    print(f"    (발음열 평균 {m(rows, 'n_ph'):.0f}개)")
    print("\n[2] 잡음별 SI-SDR 개선(dB) 0dB: 우리 / 정답 | 10dB: 우리 / 정답 | 0dB 말소리 손상 SI-SDR  (우리 0dB 개선 낮은 순)")
    for r in sorted(rep["per_noise"], key=lambda r: r["i0"]):
        print(f"  {r['noise'][:40]:40s} {r['i0']:5.1f} / {r['o0']:5.1f} | {r['i10']:5.1f} / {r['o10']:5.1f} | {r['d0']:5.1f}")
    if "split_fit" in rep:
        print("\n[3] 같은 방법 SI-SDR 개선(dB) SNR " + " ".join(f"{s:+d}" for s in SNRS) + " | 평균")
        for k, v in rep["split_fit"].items():
            print(f"  {k:5s} " + " ".join(f"{x:5.1f}" for x in v) + f" | {np.mean(v):5.2f}")
    print("\n[4] demo 원음: 4kHz 위 에너지 비율 | 잡음 제거 후 SI-SDR(원음 기준) | 줄어든 에너지 dB | 발음기호 바뀐 비율 | OVRL 원음 → 제거")
    for r in rep["demo"]:
        print(f"  {r['file'][:22]:22s} {r['hf']:.4f} | {r['si']:6.1f} | {r['removed_db']:5.1f} | {r['per']:.3f} | {r['mos_x'][2]:.2f} → {r['mos_y'][2]:.2f}")
    if "kws" in rep:
        print("\n[5] 욕설 필터(rate=5): 기준 조각 가림 / 오가림 조각  (잡음 제거 없이 → 있게)")
        for cond, snr in (("원음", None), ("잡음", 10), ("잡음", 5), ("잡음", 0)):
            rs = [r for r in rep["kws"] if r["cond"] == cond and r["snr"] == snr]
            t = lambda k, f: sum(r[k][f] for r in rs)  # noqa: E731
            print(f"  {cond}{'' if snr is None else f' SNR {snr}dB'}: 가림 {t('raw', 'hit')}/{t('raw', 'ref')} → {t('dn', 'hit')}/{t('dn', 'ref')}, "
                  f"오가림 {t('raw', 'false')} → {t('dn', 'false')}  (시험 {len(rs)}개)")


if __name__ == "__main__":
    main()
