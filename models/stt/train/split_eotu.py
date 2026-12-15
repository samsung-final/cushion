"""팀 어투 녹음(4명 × 5어투 × 90문장, 30문장 또는 90문장씩 한 파일)을 문장마다 잘라 STT 학습 목록을 만든다. 팀 안에서만.

1. 쉼으로 자르기: 20ms 음량이 (조용한 쪽 10% 값 + 15dB)보다 낮은 구간이 0.35초 넘게 이어지면 자른다. 앞뒤 0.15초 여유.
2. 조각마다 원래 Whisper turbo(되풀이 막기)로 받아 적는다.
3. 조각 순서와 대본 순서를 맞춘다(동적 계획법): 조각 1~3개 = 문장 1개, 조각 1개 = 문장 2~3개(쉼이 짧아 붙은 경우),
   조각 버림(다시 읽기 전 틀린 말 등, 비용 0.3), 문장 건너뜀(비용 1.0). 비용 = 글자 편집 거리 / 대본 글자 수.
4. 맞춘 결과의 글자 오류율이 0.35 이하인 것만 쓴다(대본과 다르게 읽은 것은 버림). 정답 글은 대본(문장부호 포함).
5. 평가용: 문장 번호가 10의 배수(어투마다 9개, 1인 45개)는 학습에서 빼고 dev_team으로. 섞인 조각은 버린다.
입력: C:/final/team_rec/eotu/wav/<이름>_<어투>_<1|2|3|all>.wav, script_<어투>.txt(90줄)
출력: D:/stt_cache/team/eotu/*.wav, eotu.csv(path,sr,text,src,call,phone,style,ids,cer,split), 화면 집계
"""
import csv, glob, gzip, os, re, sys
import numpy as np, soundfile as sf, torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import norm  # noqa: E402

E, O = "C:/final/team_rec/eotu", "D:/stt_cache/team/eotu"
os.makedirs(O, exist_ok=True)
SR, HOP = 16000, 320
SCRIPT = {s: [l.strip() for l in open(f"{E}/script_{s}.txt", encoding="utf-8") if l.strip()] for s in ("밝게", "크게", "강조", "빠르게", "당황")}
RANGE = {"1": (1, 30), "2": (31, 60), "3": (61, 90), "all": (1, 90)}


def segments(x):
    e = 10 * np.log10(np.convolve(x ** 2, np.ones(HOP) / HOP, "same")[::HOP] + 1e-10)
    th = np.percentile(e, 10) + 15
    voiced = e > th
    segs, start, quiet = [], None, 0
    for i, v in enumerate(voiced):
        if v:
            if start is None:
                start = i
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet * HOP / SR >= 0.35:
                segs.append((start, i - quiet + 1)); start, quiet = None, 0
    if start is not None:
        segs.append((start, len(voiced)))
    pad = int(0.15 * SR / HOP)
    return [(max(0, a - pad) * HOP, min(len(x), (b + pad) * HOP)) for a, b in segs if (b - a) * HOP / SR >= 0.3]


def ed(a, b):
    d = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        q, d[0] = d[0], i
        for j in range(1, len(b) + 1):
            q, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, q + (a[i - 1] != b[j - 1]))
    return d[-1]


def align(hyps, refs):
    """hyps: 조각 받아 적기(정규화), refs: 대본(정규화). 반환: [(조각 a~b, 문장 c~d, 비용)]"""
    n, m, INF = len(hyps), len(refs), 1e9
    D = np.full((n + 1, m + 1), INF); D[0, 0] = 0; P = {}
    for i in range(n + 1):
        for j in range(m + 1):
            if D[i, j] >= INF or abs(j - i * m / max(1, n)) > 20:   # 대각선 띠 안만(조각 수와 문장 수가 비슷해서 충분, 계산 줄임)
                continue
            moves = [(i + 1, j, 0.3, None), (i, j + 1, 1.0, None)]                        # 조각 버림, 문장 건너뜀
            for k in range(1, 4):                                                        # 조각 k개 = 문장 1개
                if i + k <= n and j + 1 <= m:
                    r = refs[j]; moves.append((i + k, j + 1, ed("".join(hyps[i:i + k]), r) / max(1, len(r)), (i, i + k, j, j + 1)))
            for k in (2, 3):                                                             # 조각 1개 = 문장 k개
                if i + 1 <= n and j + k <= m:
                    r = "".join(refs[j:j + k]); moves.append((i + 1, j + k, ed(hyps[i], r) / max(1, len(r)) * k, (i, i + 1, j, j + k)))
            for a, b, c, tag in moves:
                if a <= n and b <= m and D[i, j] + c < D[a, b]:
                    D[a, b] = D[i, j] + c; P[(a, b)] = (i, j, tag, c)
    out, cur = [], (n, m)
    while cur != (0, 0):
        i, j, tag, c = P[cur]
        if tag:
            out.append((*tag, c / (tag[3] - tag[2]) if tag[1] - tag[0] == 1 and tag[3] - tag[2] > 1 else c))
        cur = (i, j)
    return out[::-1]


if __name__ == "__main__":
    from run_stt import whisper
    stt = whisper(guard=True)
    rows, stat = [], {}
    for p in sorted(glob.glob(f"{E}/wav/*.wav")):
        who, style, part = os.path.basename(p)[:-4].split("_")
        lo, hi = RANGE[part]
        script = SCRIPT[style][lo - 1:hi]
        x, sr = sf.read(p, dtype="float32"); assert sr == SR
        segs = segments(x)
        hyps = [norm(stt(x[a:b], SR)) for a, b in segs]
        ok = 0
        for a, b, c, d, cost in align(hyps, [norm(t) for t in script]):
            ids = list(range(lo + c, lo + d))
            hold = [i % 10 == 0 for i in ids]
            split = "dev" if all(hold) else "train" if not any(hold) else "mixed"
            use = cost <= 0.35 and split != "mixed"
            s, e = segs[a][0], segs[b - 1][1]
            name = f"{who}_{style}_{ids[0]:02d}" + (f"-{ids[-1]:02d}" if len(ids) > 1 else "") + ".wav"
            if use:
                sf.write(f"{O}/{name}", x[s:e], SR); ok += len(ids)
                rows.append(dict(path=f"{O}/{name}", sr=SR, text=" ".join(script[c:d]), src="팀어투", call=f"team/{who}", phone=1,
                                 style=style, ids=" ".join(map(str, ids)), cer=round(cost, 3), split=split, dur=round((e - s) / SR, 2)))
        stat[os.path.basename(p)] = (len(segs), ok, hi - lo + 1)
        print(os.path.basename(p), "조각", len(segs), "쓴 문장", ok, "/", hi - lo + 1, flush=True)
    with open(f"{O}/../eotu.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    from collections import Counter
    print("합계", Counter((r["call"], r["split"]) for r in rows), "길이 >15초", sum(r["dur"] > 15 for r in rows))
