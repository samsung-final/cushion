"""review.py 결과(review.json) 여러 개를 나란히 비교.

실행: python -I -X utf8 compare.py 이름=review.json [이름=review.json ...]
  예: compare.py run1=D:/cushion_denoise/review/review.json DF3=D:/cushion_denoise/review_df3/review.json
욕설 필터 결과는 review.json에 kws가 있으면 쓰고, 없으면 같은 폴더의 report.json(evaluate.py)에서 찾는다.
"""
import collections
import json
import os
import re
import sys

import numpy as np

SNRS = (-5, 0, 5, 10, 15, 20)


def load(p):
    r = json.load(open(p, encoding="utf-8"))
    if "kws" not in r:
        for q in (os.path.join(os.path.dirname(p), "report.json"),):
            if os.path.exists(q):
                k = json.load(open(q, encoding="utf-8"))
                if "kws" in k:
                    r["kws"] = k["kws"]
    return r


def group(name):
    if name.startswith("demand/"):
        return "DEMAND 17곳"
    if name.startswith("합성:"):
        return name[3:]
    b = re.sub(r"_\d+\.wav$", "", name.split("/")[-1])
    return {"Babble": "웅성거림(MS-SNSD)", "Neighbor": "이웃 소리", "AirportAnnouncements": "안내 방송", "AirConditioner": "에어컨",
            "CopyMachine": "복사기", "Typing": "타자", "ShuttingDoor": "문 닫힘", "Munching": "먹는 소리"}.get(b, b)


def main():
    runs = collections.OrderedDict(a.split("=", 1) for a in sys.argv[1:])
    R = {k: load(v) for k, v in runs.items()}
    names = list(R)
    col = lambda vals, f="{:7.2f}": " ".join((f.format(v) if np.isfinite(v) else "      -") for v in vals)  # noqa: E731
    head = " ".join(f"{n[:7]:>7s}" for n in names)

    def m(r, k, snr=None, i=None):
        rs = [x for x in r["synthetic"] if snr is None or x["snr"] == snr]
        v = [x.get(k, np.nan) if i is None else x[k][i] for x in rs]
        return float(np.mean(v))

    print(f"[합성 시험 300개] SI-SDR(dB)            잡음 | {head}")
    for snr in SNRS + (None,):
        print(f"  SNR {str(snr) if snr is not None else '전체':>4}                     {m(R[names[0]], 'si_noisy', snr):6.2f} | "
              + col([m(R[n], 'si_enh', snr) for n in names]))
    print(f"  정답 복소 마스크(상한, 전체) {m(R[names[0]], 'si_crm'):6.2f}")
    for lab, k, i in (("ESTOI", "estoi_enh", None), ("DNSMOS OVRL(-26dBFS)", "mos26_enh", 2), ("DNSMOS SIG", "mos26_enh", 0), ("DNSMOS BAK", "mos26_enh", 1)):
        base = m(R[names[0]], "estoi_noisy") if k == "estoi_enh" else m(R[names[0]], "mos26_noisy", i=i)
        clean = "" if k == "estoi_enh" else f" (깨끗 {m(R[names[0]], 'mos26_clean', i=i):.2f})"
        print(f"  {lab:24s} 잡음 {base:5.2f}{clean:12s} | " + col([m(R[n], k, i=i) for n in names]))
    for lab, k in (("말소리 손상 SI-SDR(마스크)", "si_ys"), ("잡음 감쇠 dB", "na")):
        print(f"  {lab:34s} | " + col([m(R[n], k) for n in names]))
    if any("per_enh" in R[n]["synthetic"][0] for n in names):
        r0 = next(R[n] for n in names if "per_enh" in R[n]["synthetic"][0])
        print(f"\n[말소리 내용, 전체]                      잡음 | {head}")
        for lab, k, kn in (("발음기호 오류율(낮을수록 좋음)", "per_enh", "per_noisy"), ("WavLM 6층 코사인", "fcos_enh", "fcos_noisy"),
                           ("kNN 1등 같은 비율", "top1_enh", "top1_noisy")):
            print(f"  {lab:32s} {m(r0, kn):6.3f} | " + col([m(R[n], k) for n in names], "{:7.3f}"))
        for snr in (-5, 0, 5):
            print(f"  발음기호 오류율 SNR {snr:+d}dB             {m(r0, 'per_noisy', snr):6.3f} | " + col([m(R[n], 'per_enh', snr) for n in names], "{:7.3f}"))

    print(f"\n[잡음 종류별, SNR 0dB SI-SDR 개선]  정답 | {head}")
    gs = collections.OrderedDict()
    for x in R[names[0]]["per_noise"]:
        gs.setdefault(group(x["noise"]), []).append(x["noise"])
    order = sorted(gs, key=lambda g: np.mean([x["i0"] for x in R[names[0]]["per_noise"] if group(x["noise"]) == g]))
    for g in order:
        o = np.mean([x["o0"] for x in R[names[0]]["per_noise"] if group(x["noise"]) == g])
        vals = [np.mean([x["i0"] for x in R[n]["per_noise"] if group(x["noise"]) == g]) for n in names]
        print(f"  {g[:18]:18s} ({len(gs[g]):2d}개)   {o:5.1f} | " + col(vals, "{:7.1f}"))

    print(f"\n[demo 원음을 얼마나 바꾸나] 원음 기준 SI-SDR(높을수록 덜 바꿈) / 발음기호 바뀐 비율 | {head}")
    for i, d in enumerate(R[names[0]]["demo"]):
        print(f"  {d['file'][:20]:20s} SI-SDR " + col([R[n]["demo"][i]["si"] for n in names], "{:7.1f}")
              + " | 바뀐 비율 " + col([R[n]["demo"][i]["per"] for n in names], "{:7.3f}")
              + " | OVRL " + f"{d['mos_x'][2]:.2f}→ " + col([R[n]["demo"][i]["mos_y"][2] for n in names]))

    if any("kws" in R[n] for n in names):
        print(f"\n[욕설 필터 rate=5, demo 6개] 기준 조각 가림 / 오가림 (잡음 제거 없이 → 있게) | {head}")
        for cond, snr in (("원음", None), ("잡음", 10), ("잡음", 5), ("잡음", 0)):
            cells, raw = [], None
            for n in names:
                if "kws" not in R[n]:
                    cells.append("      -"); continue
                rs = [x for x in R[n]["kws"] if x["cond"] == cond and x["snr"] == snr]
                t = lambda k, f: sum(x[k][f] for x in rs)  # noqa: E731
                raw = f"{t('raw', 'hit')}/{t('raw', 'ref')} 오{t('raw', 'false')}"
                cells.append(f"{t('dn', 'hit'):3d} 오{t('dn', 'false'):<2d}")
            print(f"  {cond}{'' if snr is None else f' {snr}dB':6s} 없이 {raw:14s} | " + " ".join(f"{c:>7s}" for c in cells))


if __name__ == "__main__":
    main()
