"""글자 오류율(CER). 정규화: 문장부호·공백을 지우고 한글·숫자·영문만 남김(영문은 소문자). 띄어쓰기는 세지 않는다.
정답 ref는 표기가 여럿이면 `|`로 잇고(571 철자|발음), 발화마다 가장 덜 틀린 표기로 센다."""
import random
import re


def norm(t):
    return re.sub(r"[^가-힣0-9a-z]", "", t.lower())


def refs571(t):
    """571 전사 -> (철자본, 발음본). (철자)/(발음) 쌍, n/ b/ o/ l/ 같은 표시, (()) 를 정리."""
    out = []
    for k in (1, 2):
        u = re.sub(r"\(([^()]*)\)\s*/\s*\(([^()]*)\)", lambda m: m.group(k), t)
        u = re.sub(r"\b[a-z]/", " ", u).replace("(())", " ")
        out.append(norm(u))
    return out


def edit(a, b):
    d = list(range(len(b) + 1))
    for i, u in enumerate(a, 1):
        q, d[0] = d[0], i
        for j, v in enumerate(b, 1):
            q, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, q + (u != v))
    return d[-1]


def edit_any(refs, h):
    """정답이 여러 표기일 때(`|`로 이음) 가장 덜 틀린 표기의 (편집 거리, 글자 수)."""
    return min((edit(r, h), len(r)) for r in refs.split("|"))


def cer(pairs):
    """pairs = [(정답, 받아쓴 것), ...] (둘 다 norm 거친 것). 전체 편집 거리 / 전체 정답 글자 수."""
    es = [edit_any(r, h) for r, h in pairs]
    return sum(e for e, _ in es) / max(1, sum(n for _, n in es))


def boot_call(rows, key, n=2000, seed=0):
    """통화 단위 bootstrap 95% 구간. rows: dict(call, ref, key)."""
    by = {}
    for r in rows:
        by.setdefault(r["call"], []).append(edit_any(r["ref"], r[key]))
    calls = list(by)
    rnd = random.Random(seed)
    vals = []
    for _ in range(n):
        e = t = 0
        for c in rnd.choices(calls, k=len(calls)):
            for a, b in by[c]:
                e += a; t += b
        vals.append(e / t)
    vals.sort()
    return vals[int(0.025 * n)], vals[int(0.975 * n)]
