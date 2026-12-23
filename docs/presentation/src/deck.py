# 주간 진척 자료(mdl.py 결과) → 최종 발표 순서로 재배치 + 새 페이지 7장
import re, math
import os
D = os.path.dirname(os.path.abspath(__file__)) + '/'
s = open(D + 'base_1215.html', encoding='utf-8').read()
s = s.replace('10분 중 60초를 넘으면 휴식 권유', '1시간 중 10분 이상 노출되면 휴식 권유', 1)   # 12/22 요청: 11쪽 폭언 노출 기준 문구
M = list(re.finditer(r'<section.*?</section>', s, re.S)); assert len(M) == 28
P = [m[0] for m in M]
old = lambda n: P[n - 1]
assert '모델 구성</h2>' in old(21) and 'Q&amp;A' in old(19) and '부록</h2>' in old(20) and '비용 목표 근거' in old(26)

def sec(cls, title, inner, src=''):
    return (f'<section class="slide one pl wy {cls}"><div class="hd"><span class="pg tnum">00 / 00</span></div>'
            f'<div class="ttl"><h2>{title}</h2></div>{inner}<div class="ft"><span class="logo">cushion</span>'
            + '</div></section>')     # 새로 만든 페이지는 하단 주석 없음 (src는 받기만 함)
pd = lambda i, a=.2, b=.15: f'--pd:{a + i * b:.2f}s'

# 2 조원 소개
# 12/22 디자인 다시: 사진 카드
team = [('김정찬', True, ['데이터 파이프라인', '감정 변환 모델'], 'kim'), ('방현수', False, ['욕설·협박 필터', '관리자 대시보드'], 'bang'),
        ('최현서', False, ['잡음 제거', '검증·시연'], 'choi'), ('차희성', False, ['자막(STT)', '상담원 대시보드'], 'cha')]
# 12/22 다시: 같은 크기 사진 카드 4장. 눈높이·어깨선은 cut/norm.py가 같은 캔버스(266x330의 3배)에 맞춰 둠. 실루엣도 같은 기준
_sil = ('<svg viewBox="0 0 266 330" aria-hidden="true"><g fill="#b4c9ea"><ellipse cx="133" cy="126" rx="72" ry="103"/>'
        '<path d="M0 330V276C42 258 84 256 97 232V200H169V232C182 256 224 258 266 276V330Z"/></g></svg>')
_ph = lambda n, p: f'<img src="img_1224/cut_{p}.png" alt="{n}">' if p else _sil
cards = ''.join(f'<div class="m24 pop" style="{pd(i)}"><div class="fg24">{_ph(n, p)}</div><div class="nm24"><b>{n}</b>' + ('<span class="badge">조장</span>' if lead else '')
                + '</div><ul>' + ''.join(f'<li>{r}</li>' for r in rs) + '</ul></div>' for i, (n, lead, rs, p) in enumerate(team))
p_team = sec('tm24', '조원 소개', f'<div class="g24">{cards}</div>')

# 3 일정 (11/30 ~ 12/24, 24일)
X = lambda d: f'{d / 24 * 100:.2f}%'
marks = [(0, '11/30', ''), (7, '12/7', ''), (14, '12/14', ''), (15, '12/15', '통합 시연'), (21, '12/21', ''), (24, '12/24', '최종 발표')]
MD = {15: .95, 24: 1.45}    # 막대(1.6초, 0.3초 뒤 시작, cubic-bezier(.4,0,.2,1))가 그 날짜에 닿는 시각
tl = ''.join(f'<div class="mk24{" st24" if t else ""}" style="left:{X(d)}' + (f';--md:{MD[d]}s' if t else '') + '"><i></i>' + (f'<b><span class="tnum">{lab}</span> {t}</b>' if t else f'<span class="tnum">{lab}</span>') + '</div>'
             for d, lab, t in marks)
weeks = [('1주', '11/30~12/6', '사전 검증', ['한국어 감정 판별 검증', '목소리 변환 1차 시험', '욕설 가리기 시험']),
         ('2주', '12/7~12/13', '핵심 모델 개발', ['실시간 목소리 변환', '판별·변환·욕설 묵음 통합', '운영 DB 설계']),
         ('3주', '12/14~12/20', '시스템 통합', ['통화 기록 파이프라인', '상담원·관리자 화면', '잡음 제거·자막·협박 알림']),
         ('4주', '12/21~12/24', '검증·보완', ['성능 측정', '불쾌감 A/B 테스트', '결과 반영 보완'])]
wk = ''.join(f'<div class="w24 pop" style="{pd(i, .9)}"><div class="wh24"><b>{w}</b><span class="tnum">{dt}</span></div><h3>{g}</h3><ul>'
             + ''.join(f'<li>{x}</li>' for x in xs) + '</ul></div>' for i, (w, dt, g, xs) in enumerate(weeks))
p_sched = sec('sc24', '진행 일정 <span class="tnum" style="display:inline;color:var(--gray)">(11/30~12/24)</span>', f'<div class="tl24"><div class="ln24"><u></u></div>{tl}</div><div class="ws24">{wk}</div>')

# 4 목차
toc = old(2)
items = [('1', '기획 배경', '6–9쪽', ' hot'), ('2', '서비스 소개', '10–13쪽', ''), ('3', '시스템 구성', '14–18쪽', ''), ('4', '기대 효과', '19–22쪽', ''), ('부록', '모델·비용', '25–32쪽', ' tapx')]
body = ''.join(f'<div class="tc{c} pop" style="--pd:{.5 + i * .3:.2f}s"><b class="nd tnum">{n}</b><h3>{t}</h3><span class="tnum">{r}</span></div>' for i, (n, t, r, c) in enumerate(items))
toc = re.sub(r'<div class="body">.*?</div><div class="ft">', f'<div class="body">{body}</div><div class="ft">', toc, count=1, flags=re.S)
toc = toc.replace('class="slide one pl pl-toc"', 'class="slide one pl pl-toc toc24"')
_st = ''.join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in ((0, '#f08a4b'), (.081, '#f08a4b'), (.262, '#c9849a'), (.442, '#7c86d2'), (.623, '#255fbf'), (1, '#255fbf')))
toc, _n = re.subn(r'(<linearGradient id="tg"[^>]*>).*?(</linearGradient>)', lambda m: m[1] + _st + m[2], toc, flags=re.S); assert _n == 1; assert '시스템 구성' in toc

# 14 아키텍처 흐름도 (도형)
import json as _j
_SI = {k: re.search(r' d="([^"]+)"', open(D + f'icons/{k}.svg').read())[1]
       for k in ('apachekafka', 'apacheflink', 'postgresql', 'fastapi', 'databricks', 'react', 'mlflow')}
_HEX = {'apachekafka': '#231F20', 'apacheflink': '#E6526F', 'postgresql': '#4169E1', 'fastapi': '#009688', 'databricks': '#FF3621', 'react': '#149ECA', 'mlflow': '#0194E2'}
_LINE = {   # 선 아이콘(24칸): 전화, 헤드셋, 화면
    'phone': '<rect x="6" y="2.5" width="12" height="19" rx="2.5"/><path d="M10.5 18.5h3"/>',
    'head': '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="3" y="14" width="4" height="6" rx="1.5"/><rect x="17" y="14" width="4" height="6" rx="1.5"/><path d="M19 20c0 1.2-1.5 2-4 2h-2"/>',
    'inbox': '<path d="M4 13h4l2 3h4l2-3h4"/><path d="M6 5h12l2 8v6H4v-6z"/>',
    'bell': '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
    'wave': '<path d="M2 12h2l2-6 3 12 3-15 3 15 3-12 2 6h2"/>',
    'sub': '<path d="M4 5h16v10H10l-4 4v-4H4z"/><path d="M8 9h8M8 12h5"/>',
    'shield': '<path d="M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
    'gauge': '<path d="M4 17a8 8 0 0 1 16 0"/><path d="M12 17l4-6"/><path d="M6.5 11.5l1 1M12 8v1.5M17.5 11.5l-1 1"/>',
    'clean': '<path d="M2 12h2l1.5-4 2 8 1.5-4H11"/><path d="M13 12c1.5-2.5 3-2.5 4.5 0s3 2.5 4.5 0"/>',
    'swap': '<path d="M4 8h13l-3-3M20 16H7l3 3"/>',
    'mute': '<path d="M3 9h4l5-4v14l-5-4H3z"/><path d="M16 9l5 6M21 9l-5 6"/>',
    'law': '<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4M10 12h5M10 16h5"/>',
    'stack': '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    'funnel': '<path d="M4 5h16l-6 7v6l-4 2v-8z"/>',
    'screen': '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4M7 13l3-3 2 2 4-4"/>'}
def icon(k, x, y, s, col):
    if k in _SI: return f'<g transform="translate({x} {y}) scale({s / 24:.3f})"><path d="{_SI[k]}" fill="{_HEX[k]}"/></g>'
    if k == 'cushion':
        return (f'<g transform="translate({x} {y + s * .12:.1f}) scale({s / 48:.3f})"><g fill="none" stroke="{col}" stroke-linecap="round">'
                f'<path d="M6.1 21.5a18.2 18.2 0 0 1 35.8 0" stroke-width="4.6"/><path d="M6.2 24l1 7M41.8 24l-1 7" stroke-width="6.8"/></g>'
                f'<circle cx="24" cy="24" r="9.2" fill="{col}"/></g>')
    return (f'<g transform="translate({x} {y}) scale({s / 24:.3f})" fill="none" stroke="{col}" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round">{_LINE[k]}</g>')
def box(x, y, w, h, t, sub, k='n', d=0, ic=None):
    fill, st, tc, sc = {'n': ('#fff', '#b9cdec', '#0b1220', '#6b7891'), 'e': ('#255fbf', '#255fbf', '#fff', '#dbe7fb'),
                        'o': ('#fdeee4', '#e07a3c', '#0b1220', '#8a4a2a'), 'c': ('#fff', '#9aa6ba', '#0b1220', '#6b7891')}[k]
    cy = y + h / 2; S = 26 if h > 60 else 24
    if k == 'e':      # 쿠션 엔진: 마크를 제목 왼쪽에, 글은 가운데
        tw = len(t) * 18
        return (f'<g class="st24" style="--bd:{d:.2f}s"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{st}" stroke-width="1.5"/>'
                + icon(ic, x + w / 2 - tw / 2 - 44, cy - 4 - 22, 34, '#fff')
                + f'<text x="{x + w / 2}" y="{cy - 4}" text-anchor="middle" font-size="18" font-weight="600" fill="{tc}">{t}</text>'
                f'<text x="{x + w / 2}" y="{cy + 20}" text-anchor="middle" font-size="14" fill="{sc}">{sub}</text></g>')
    tx = x + 14 + S + 10
    return (f'<g class="st24" style="--bd:{d:.2f}s"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{st}" stroke-width="1.5"/>'
            + icon(ic, x + 14, cy - S / 2, S, '#255fbf' if k != 'o' else '#c0622b')
            + f'<text x="{tx}" y="{cy - 4 if sub else cy + 6}" font-size="{17 if sub else 17}" font-weight="600" fill="{tc}">{t}</text>'
            + (f'<text x="{tx}" y="{cy + 17}" font-size="13" fill="{sc}">{sub}</text>' if sub else '') + '</g>')
def _round(d, r=12):    # "M x,y H.. V.." 꺾은선 → 모서리를 둥글게
    t = re.findall(r'([MHV])\s*(-?[\d.]+)(?:,(-?[\d.]+))?', d); p = []
    for k, a1, a2 in t:
        if k == 'M': p.append((float(a1), float(a2)))
        elif k == 'H': p.append((float(a1), p[-1][1]))
        else: p.append((p[-1][0], float(a1)))
    if len(p) < 3: return d
    o = f'M{p[0][0]},{p[0][1]}'
    for i in range(1, len(p) - 1):
        (x0, y0), (x1, y1), (x2, y2) = p[i - 1], p[i], p[i + 1]
        l1 = abs(x1 - x0) + abs(y1 - y0); l2 = abs(x2 - x1) + abs(y2 - y1); rr = min(r, l1 / 2, l2 / 2)
        ax = x1 - rr * (x1 - x0) / l1; ay = y1 - rr * (y1 - y0) / l1; bx_ = x1 + rr * (x2 - x1) / l2; by = y1 + rr * (y2 - y1) / l2
        o += f' L{ax:.1f},{ay:.1f} Q{x1},{y1} {bx_:.1f},{by:.1f}'
    return o + f' L{p[-1][0]},{p[-1][1]}'
def ln(d, c='b', dash=False):
    d = _round(d)
    col = {'b': '#5d8fdc', 'o': '#e07a3c', 'g': '#9aa6ba'}[c]
    return f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round" marker-end="url(#a24{c})"' + (' stroke-dasharray="6 5"' if dash else '') + '/>'
def _plen(d):
    t = re.findall(r'([MHV])\s*(-?[\d.]+)(?:,(-?[\d.]+))?', d); L = 0; x = y = 0
    for k, a1, a2 in t:
        if k == 'M': x, y = float(a1), float(a2)
        elif k == 'H': L += abs(float(a1) - x); x = float(a1)
        else: L += abs(float(a1) - y); y = float(a1)
    return L
FC = {'b': '#255fbf', 'o': '#e07a3c', 'g': '#8a94a6'}
DOTS = []
def _flow(d, c='b', gap=64, speed=95, r=3.4):    # 점 사이 간격 gap, 초당 speed 만큼 이동. 끝에서 흐려져 화살촉을 덮지 않음
    dd = _round(d); L = max(_plen(d), 1); dur = L / speed; n = max(1, round(L / gap))
    return ''.join(f'<circle r="{r}" fill="{FC[c]}" opacity="0"><animateMotion dur="{dur:.2f}s" begin="{-k * dur / n:.2f}s" repeatCount="indefinite" path="{dd}"/>'
                   f'<animate attributeName="opacity" dur="{dur:.2f}s" begin="{-k * dur / n:.2f}s" repeatCount="indefinite" keyTimes="0;.1;.8;1" values="0;1;1;0"/></circle>'
                   for k in range(n))
def flow(d, c='b', gap=64, speed=95, r=3.4):
    return ''    # 동그라미 점은 사용자 요청으로 뺌 (12/21). 대신 arw()의 빛줄기
def dots_svg(vb, w, h):    # 모아 둔 빛줄기를 본 그림 위에 겹치는 별도 SVG로
    out = f'<svg class="dt24" viewBox="{vb}" width="{w}" height="{h}" aria-hidden="true">{"".join(DOTS)}</svg>'; DOTS.clear(); return out
AW_N = [0]
def _pts(d):
    p = []
    for k, a1, a2 in re.findall(r'([MHV])\s*(-?[\d.]+)(?:,(-?[\d.]+))?', d):
        if k == 'M': p.append((float(a1), float(a2)))
        elif k == 'H': p.append((float(a1), p[-1][1]))
        else: p.append((p[-1][0], float(a1)))
    return p
def arw(d, c='b', dash=False, delay=0, head=True, dots=True):
    # 화살표 한 개: 시작점에서 끝점까지 선이 그려지고(기존 페이지의 선 그리기와 같은 방식), 다 그려지면 화살촉이 나타남
    AW_N[0] += 1; n = AW_N[0]; dd = _round(d); col = {'b': '#5d8fdc', 'o': '#e07a3c', 'g': '#9aa6ba'}[c]
    P = _pts(d); X = [q[0] for q in P]; Y = [q[1] for q in P]    # 가림 영역을 화살표 크기로만 (넓으면 매 프레임 그리기 비용이 큼)
    mask = (f'<mask id="m24_{n}" maskUnits="userSpaceOnUse" x="{min(X) - 8:.0f}" y="{min(Y) - 8:.0f}" width="{max(X) - min(X) + 16:.0f}" height="{max(Y) - min(Y) + 16:.0f}">'
            f'<path class="dr24" d="{dd}" pathLength="1" fill="none" stroke="#fff" stroke-width="10" stroke-linecap="square"/></mask>')
    line = (f'<path d="{dd}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round"'
            + (' stroke-dasharray="6 5"' if dash else '') + f' mask="url(#m24_{n})"/>')
    ah = ''
    if head:
        p = _pts(d); (x0, y0), (x1, y1) = p[-2], p[-1]; L = abs(x1 - x0) + abs(y1 - y0) or 1
        ux, uy = (x1 - x0) / L, (y1 - y0) / L; bx_, by_ = x1 - 13 * ux, y1 - 13 * uy
        ah = (f'<path class="ah24" d="M{x1:.1f},{y1:.1f} L{bx_ - 6.5 * uy:.1f},{by_ + 6.5 * ux:.1f} L{bx_ + 6.5 * uy:.1f},{by_ - 6.5 * ux:.1f} z" fill="{col}"/>')
    if dots and not __import__('os').environ.get('NOSTREAK'):
        Lp = max(sum(abs(P[k + 1][0] - P[k][0]) + abs(P[k + 1][1] - P[k][1]) for k in range(len(P) - 1)), 1); fr = min(.35, 34 / Lp)
        DOTS.append(f'<path class="sk24" d="{dd}" pathLength="1" fill="none" stroke="{col}" stroke-width="4.4" stroke-linecap="round" '
                    f'stroke-dasharray="{fr:.3f} 3" style="--a:{fr:.3f};--dur:{max(.9, Lp / 170):.2f}s;--dl:{.5 + (n % 5) * .18:.2f}s"/>')
    return f'<g class="sa24" style="--bd:{delay:.2f}s">{mask}{line}{ah}</g>'
lab = lambda x, y, t, c='#6b7891', a='middle': f'<text x="{x}" y="{y}" text-anchor="{a}" font-size="13" fill="{c}">{t}</text>'
mk = ''.join(f'<marker id="a24{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
             for k, c in (('b', '#5d8fdc'), ('o', '#e07a3c'), ('g', '#9aa6ba')))
def _tw(t, fs):    # 글자 폭 어림값: 한글 1em, 영문·숫자 0.58em, 공백·점 0.3em
    return sum(fs if ord(c) > 0x3000 else (.3 * fs if c in ' ·.' else .58 * fs) for c in t)
def bx(x, y, w, h, t, sub, ic, d, main=False):    # 흰 상자, 아이콘+글 묶음을 상자 가운데에
    S = 26; cy = y + h / 2; col = '#255fbf' if main else '#42506a'
    gw = S + 12 + max(_tw(t, 17), _tw(sub, 13) if sub else 0); gx = x + (w - gw) / 2; tx = gx + S + 12
    return (f'<g class="st24" style="--bd:{d:.2f}s"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="#fff" '
            f'stroke="{"#255fbf" if main else "#c9d6ea"}" stroke-width="{2 if main else 1.5}"/>' + icon(ic, gx, cy - S / 2, S, col)
            + f'<text x="{tx:.1f}" y="{cy - 4 if sub else cy + 6}" font-size="17" font-weight="600" fill="#0b1220">{t}</text>'
            + (f'<text x="{tx:.1f}" y="{cy + 17}" font-size="13" fill="#6b7891">{sub}</text>' if sub else '') + '</g>')
def zone(x, y, w, h, t, dash=False):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{"#fff" if dash else "#f5f8fd"}" stroke="{"#9aa6ba" if dash else "#e1e8f4"}" '
            f'stroke-width="1.5"' + (' stroke-dasharray="7 6"' if dash else '') + f'/><text x="{x + 16}" y="{y + 24}" font-size="14" font-weight="600" fill="#42506a">{t}</text>')
# 열 맞춤: 가운데 줄 상자 5개 같은 너비, 상자 사이 간격 모두 AG
AG, AP, ZG = 44, 14, 16
AW = (1136 - 8 * AP - AG - 3 * ZG) / 5        # 존 4개 양쪽 여백 + 파이프라인 안 간격 + 존 사이 간격 3
zx = [0]; zw = [2 * AP + 2 * AW + AG] + [2 * AP + AW] * 3
for k in range(3): zx.append(zx[-1] + zw[k] + ZG)
AX = [AP, AP + AW + AG] + [zx[k] + AP for k in (1, 2, 3)]   # Kafka, Flink, PostgreSQL, FastAPI, React
AC = [x + AW / 2 for x in AX]
EW = 452; EX = (AX[0] + AW + AX[4]) / 2 - EW / 2           # 엔진은 고객 전화와 이어폰 사이 가운데
CW = (AX[4] + AW - AX[0] - 3 * AG) / 4; CX = [AX[0] + k * (CW + AG) for k in range(4)]
f1 = lambda v: f'{v:.1f}'
AH = lambda a, b, y: ln(f'M{f1(a)},{y} H{f1(b - 2)}')
svg = (f'<svg viewBox="0 0 1164 470" width="1136" height="459" role="img" aria-label="아키텍처 흐름도"><defs>{mk}</defs>'
       + zone(0, 0, 1136, 122, '음성 처리') + ''.join(zone(zx[k], 146, zw[k], 188, t) for k, t in enumerate(('데이터 파이프라인', '데이터베이스', '백엔드', '프론트엔드')))
       + zone(0, 352, 1136, 116, '', True) + icon('databricks', 16, 362, 18, '') + '<text x="40" y="376" font-size="14" font-weight="600" fill="#42506a">Databricks <tspan fill="#8a94a6" font-weight="400">(클라우드)</tspan></text>'
       + arw(f'M{f1(AX[0] + AW)},71 H{f1(EX - 2)}', 'o', delay=.45) + arw(f'M{f1(EX + EW)},71 H{f1(AX[4] - 2)}', 'o', delay=.6)
       + arw(f'M{f1(EX + 88)},106 V134 H{f1(AX[0] + 150)} V214', delay=.75)
       + ''.join(arw(f'M{f1(AX[k] + AW)},254 H{f1(AX[k + 1] - 2)}', delay=.8 + .12 * k) for k in range(4))
       + arw(f'M{f1(AC[1])},216 V184 H{f1(AC[3])} V214', 'o', delay=1.25)
       + arw(f'M{f1(AC[4])},292 V318 H{f1(AC[0])} V294', 'b', True, 1.35)
       + arw(f'M{f1(AC[2])},292 V340 H{f1(AX[0] + AW - 14)} V390', 'g', True, 1.45)
       + ''.join(arw(f'M{f1(AX[k] + AW)},422 H{f1(AX[k + 1] - 2)}', delay=1.35 + .08 * k) for k in range(4))
       + arw(f'M{f1(AX[4] + AW)},422 H1152 V134 H{f1(EX + EW - 60)} V108', delay=1.75)
       + bx(AX[0], 36, AW, 70, '고객 전화', '통화 음성', 'phone', .2)
       + bx(EX, 36, EW, 70, '쿠션 엔진', '감정 판별 · 욕설·협박 필터 · 자막 · 잡음 제거 · 목소리 변환', 'cushion', .32, True)
       + bx(AX[4], 36, AW, 70, '상담원 이어폰', '차분해진 음성', 'head', .44)
       + ''.join(bx(AX[k], 216, AW, 76, t, sb, ic, .6 + .12 * k) for k, (t, sb, ic) in enumerate((
           ('Kafka', '이벤트 전달', 'apachekafka'), ('Flink', '실시간 규칙 · 집계', 'apacheflink'), ('PostgreSQL', '운영 DB', 'postgresql'),
           ('FastAPI', '화면 데이터 · 알림', 'fastapi'), ('React', '관리자 · 상담원 화면', 'react'))))
       + ''.join(bx(AX[k], 392, AW, 60, t, sb, ic, 1.2 + .08 * k) for k, (t, sb, ic) in enumerate((
           ('지표 업로드', '버전별 숫자만', 'inbox'), ('Bronze 적재', '올라온 그대로', 'stack'),
           ('Gold 정리', '날짜·모델별', 'funnel'), ('성능 대시보드', '버전별 비교', 'screen'), ('MLflow', '모델 등록 · 승인', 'mlflow')))) + '</svg>')
p_arch = sec('ar24', '아키텍처 흐름도', f'<div class="av24 pop" style="--pd:.15s">{svg}{dots_svg("0 0 1164 470", 1136, 459)}</div>', '음성과 대화 내용은 사내 밖으로 나가지 않음')

# 17 모델 구성: 고객 → (소리 관) → 상담원. 위에서 세 모델이 소리를 듣고, 아래 관에서 두 모델이 소리를 바꿈. 6초 주기 애니메이션
CY = 6
def wave(x, y, w, amp, jag, col, dur, cid, sw=2.6):    # 옆으로 흐르는 파형 (주기 60 두 번 이어서 -60 이동)
    pts = []
    for k in range(0, w + 61, 3):
        v = math.sin(k / 60 * 2 * math.pi * 2)
        if jag: v = v * (0.55 + 0.45 * math.sin(k / 60 * 2 * math.pi * 5)) + 0.35 * math.sin(k / 60 * 2 * math.pi * 11)
        pts.append(f'{x + k:.1f},{y + amp * v:.1f}')
    return (f'<clipPath id="{cid}"><rect x="{x}" y="{y - amp - 6}" width="{w}" height="{2 * amp + 12}"/></clipPath><g clip-path="url(#{cid})">'
            f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="{sw}" stroke-linejoin="round" stroke-linecap="round">'
            f'<animateTransform attributeName="transform" type="translate" from="0 0" to="-60 0" dur="{dur}s" repeatCount="indefinite"/></polyline></g>')
tx = lambda x, y, t, c='#6b7891', a='middle', fs=13, fw=600: f'<text x="{x}" y="{y}" font-size="{fs}" font-weight="{fw}" fill="{c}" text-anchor="{a}">{t}</text>'
def blink(kt, vals):     # 6초 주기 opacity 애니메이션
    return f'<animate attributeName="opacity" dur="{CY}s" repeatCount="indefinite" keyTimes="{kt}" values="{vals}"/>'
def card(x, w, t, base, d, body):
    return (f'<g class="st24" style="--bd:{d:.2f}s"><rect x="{x}" y="64" width="{w}" height="118" rx="16" fill="#fff" stroke="#c9d6ea" stroke-width="1.5"/>'
            + tx(x + 16, 90, t, '#0b1220', 'start', 16) + tx(x + w - 14, 90, base, '#8a94a6', 'end', 12, 500) + body + '</g>')
def signal(x, y0, y1, label, begin):     # 카드 → 관: 주황 점선 + 계속 내려가는 점
    return arw(f'M{x},{y0} V{y1}', 'o', True, 1.2) + '<g class="sa24" style="--bd:1.2s">' + tx(x + 10, (y0 + y1) / 2 + 4, label, '#c0622b', 'start', 12.5) + '</g>'
# 고객·상담원: 일반적인 사람 아이콘(머리 + 어깨). 고객은 주황 + 전화 배지, 상담원은 파랑 + 헤드셋
def person(cx, cid, bg, col):
    return (f'<clipPath id="{cid}"><circle cx="{cx}" cy="296" r="52"/></clipPath><circle cx="{cx}" cy="296" r="52" fill="{bg}"/>'
            f'<g clip-path="url(#{cid})" fill="{col}"><circle cx="{cx}" cy="289" r="18"/><path d="M{cx - 34},349 a34,34 0 0 1 68,0 z"/></g>')
def badge(cx, cy, col, ic):
    return f'<circle cx="{cx}" cy="{cy}" r="16" fill="#fff" stroke="{col}" stroke-width="2"/>' + icon(ic, cx - 9, cy - 9, 18, col)
cust = ('<g class="st24" style="--bd:.15s">' + person(78, 'av24a', '#fdeee4', '#e07a3c') + badge(116, 334, '#e07a3c', 'phone')
        + tx(78, 372, '고객', '#0b1220', 'middle', 15) + tx(78, 390, '화난 목소리', '#8a4a2a', 'middle', 12.5, 500) + '</g>')
agent = ('<g class="st24" style="--bd:1.2s">' + person(1016, 'av24b', '#eaf1fc', '#255fbf')
         + '<path d="M994,292 a22,22 0 0 1 44,0" fill="none" stroke="#0b1220" stroke-width="3.5" stroke-linecap="round"/>'
         '<rect x="989" y="285" width="9" height="15" rx="3" fill="#0b1220"/><rect x="1034" y="285" width="9" height="15" rx="3" fill="#0b1220"/>'
         '<path d="M993,299 q2,10 14,10" fill="none" stroke="#0b1220" stroke-width="2.4" stroke-linecap="round"/>'
         + tx(1016, 372, '상담원', '#0b1220', 'middle', 15) + tx(1016, 390, '차분한 목소리로 들음', '#255fbf', 'middle', 12.5, 500) + '</g>')
# 소리 관: 잡음 → 화난 파형 → (변환) → 차분한 파형 → (묵음) → 귀
specks = ''.join(f'<circle cx="{x}" cy="{y}" r="2.2" fill="#9aa6ba">' + blink('0;.5;1', vals).replace(f'dur="{CY}s"', f'dur="{.6 + k * .13:.2f}s"') + '</circle>'
                 for k, (x, y, vals) in enumerate([(176, 290, '1;0;1'), (194, 312, '0;1;0'), (212, 294, '1;.2;1'), (230, 316, '.2;1;.2'), (186, 304, '0;1;0'), (244, 296, '1;0;1')]))
pipe = ('<g class="st24" style="--bd:.3s"><rect x="138" y="276" width="820" height="48" rx="24" fill="#fff" stroke="#c9d6ea" stroke-width="1.5"/>'
        + wave(150, 300, 330, 15, True, '#e07a3c', .9, 'pw24a') + specks + wave(564, 300, 384, 11, False, '#255fbf', 2.2, 'pw24b')
        # 묵음: 2.4~3.4초 사이 관의 한 칸이 비고 '묵음'이 깜박
        + '<rect x="800" y="279" width="112" height="42" fill="#fff" opacity="0">' + blink('0;.4;.41;.57;.58;1', '0;0;1;1;0;0') + '</rect>'
        + '<text x="856" y="305" font-size="13" font-weight="700" fill="#c0622b" text-anchor="middle" opacity="0">삐 — 묵음' + blink('0;.4;.41;.57;.58;1', '0;0;1;1;0;0') + '</text></g>')
def station(cx, r, fill, stroke, ic, icol, name, sub, d, glow=''):
    return (f'<g class="st24" style="--bd:{d:.2f}s">{glow}<circle cx="{cx}" cy="300" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'
            + icon(ic, cx - 14, 286, 28, icol) + tx(cx, 372, name, '#0b1220', 'middle', 15) + tx(cx, 390, sub, '#6b7891', 'middle', 12, 500) + '</g>')
glow = ('<circle cx="520" cy="300" r="40" fill="none" stroke="#255fbf" stroke-width="3" opacity="0">'
        f'<animate attributeName="r" dur="{CY}s" repeatCount="indefinite" keyTimes="0;.33;.7;1" values="40;40;66;66"/>' + blink('0;.33;.34;.7;1', '0;0;.8;0;0') + '</circle>')
stations = (station(296, 30, '#fff', '#255fbf', 'clean', '#255fbf', '잡음 제거', '자체 소형 모델', .5)
            + station(520, 40, '#255fbf', '#255fbf', 'swap', '#fff', '목소리 변환', 'WavLM → 비슷한 조각 → 보코더', .6, glow)
            + '')
gate = ('<g class="st24" style="--bd:.7s"><circle cx="768" cy="300" r="26" fill="#fdeee4" stroke="#e07a3c" stroke-width="2"/>' + icon('mute', 755, 287, 26, '#c0622b')
        + tx(768, 372, '묵음', '#0b1220', 'middle', 15) + tx(768, 390, '욕설 구간만', '#6b7891', 'middle', 12, 500) + '</g>')
# 위 카드 3개: 판별기(계기판 바늘), 욕설·협박 필터(낱말 가림 + 종), 자막(타자 치듯)
# 감정 판별기: 평소 vs 지금 막대 비교. 지금 막대가 기준선(0.4)을 넘으면 "분노 → 변환" 칩으로 바뀜
JX, JT, JW = 452, 504, 120
jgrow = f'dur="{CY}s" repeatCount="indefinite" keyTimes="0;.1;.28;.75;.9;1"'
judge = '<g transform="translate(-40 0)">' + card(JX, 216, '감정 판별기', 'WavLM', .9,
             tx(JX + 16, 115, '평소', '#42506a', 'start', 12.5) + tx(JX + 16, 137, '지금', '#42506a', 'start', 12.5)
             + f'<rect x="{JT}" y="106" width="{JW}" height="9" rx="4.5" fill="#e6edf7"/><rect x="{JT}" y="106" width="{JW * .12}" height="9" rx="4.5" fill="#2f8f5b"/>'
             + f'<rect x="{JT}" y="128" width="{JW}" height="9" rx="4.5" fill="#e6edf7"/>'
             + f'<rect x="{JT}" y="128" width="{JW * .12}" height="9" rx="4.5" fill="#2f8f5b"><animate attributeName="width" {jgrow} values="{JW * .12};{JW * .12};{JW * .99};{JW * .99};{JW * .12};{JW * .12}"/>'
             + f'<animate attributeName="fill" {jgrow} values="#2f8f5b;#2f8f5b;#d2453b;#d2453b;#2f8f5b;#2f8f5b"/></rect>'
             + f'<line x1="{JT + JW * .4}" y1="100" x2="{JT + JW * .4}" y2="143" stroke="#6b7891" stroke-width="1.5" stroke-dasharray="3 3"/>'
             + tx(JX + 204, 115, '0.12', '#6b7891', 'end', 12.5)
             + '<g>' + tx(JX + 204, 137, '0.12', '#2f8f5b', 'end', 12.5).replace('</text>', blink('0;.16;.161;.84;.841;1', '1;1;0;0;1;1') + '</text>') + '</g>'
             + '<g opacity="0">' + tx(JX + 204, 137, '0.99', '#d2453b', 'end', 12.5) + blink('0;.16;.161;.84;.841;1', '0;0;1;1;0;0') + '</g>'
             + '<g>' + f'<rect x="{JX + 16}" y="151" width="96" height="22" rx="11" fill="#e3f3ea"/>' + tx(JX + 64, 166, '차분 · 그대로', '#2f8f5b', 'middle', 12)
             + blink('0;.16;.161;.84;.841;1', '1;1;0;0;1;1') + '</g>'
             + '<g opacity="0">' + f'<rect x="{JX + 16}" y="151" width="96" height="22" rx="11" fill="#fde8e6"/>' + tx(JX + 64, 166, '분노 → 변환', '#d2453b', 'middle', 12)
             + blink('0;.16;.161;.84;.841;1', '0;0;1;1;0;0') + '</g>'
             + tx(JX + 204, 166, '기준선 0.4', '#8a94a6', 'end', 11, 500)) + '</g>'
flt = '<g transform="translate(-24 0)">' + card(684, 216, '욕설·협박 필터', 'WavLM', 1.0,
           '<rect x="700" y="108" width="184" height="30" rx="15" fill="#f3f6fb"/>' + tx(714, 128, '아니, 무슨 개소리야', '#24324a', 'start', 13, 500)
           + '<rect x="764" y="114" width="66" height="19" rx="4" fill="#24324a" opacity="0">' + blink('0;.3;.31;.85;.86;1', '0;0;1;1;0;0') + '</rect>'
           + '<g transform="translate(712 148)">' + icon('bell', 0, 0, 22, '#c0622b').replace('<g ', '<g ', 1)
           + f'<animateTransform attributeName="transform" type="rotate" additive="sum" dur="{CY}s" repeatCount="indefinite" keyTimes="0;.6;.63;.66;.69;.72;1" values="0 11 3;0 11 3;-14 11 3;14 11 3;-10 11 3;0 11 3;0 11 3"/></g>'
           + tx(740, 166, '협박이면 관리자 알림', '#c0622b', 'start', 12, 600)) + '</g>'
stt_text = '주문한 물건이 아직 안 왔어요'
stt = '<g transform="translate(-6 0)">' + card(916, 212, '자막', 'Whisper', 1.1,
           '<rect x="932" y="104" width="188" height="62" rx="8" fill="#0f1a2e"/><circle cx="943" cy="113" r="2.5" fill="#5d6b84"/><circle cx="951" cy="113" r="2.5" fill="#5d6b84"/>'
           '<clipPath id="tp24"><rect x="942" y="124" width="0" height="30"><animate attributeName="width" dur="{0}s" repeatCount="indefinite" keyTimes="0;.15;.55;.9;1" values="0;0;172;172;0"/></rect></clipPath>'.format(CY)
           + f'<g clip-path="url(#tp24)"><text x="944" y="146" font-size="13" font-weight="500" fill="#e8eefb">{stt_text}</text></g>') + '</g>'
taps = (arw('M164,276 V44 H520 V62', 'g', True, .5) + arw('M520,44 H768 V62', 'g', True, .5) + arw('M768,44 H1016 V62', 'g', True, .5)
        + f'<g class="sa24" style="--bd:.5s">{flow("M164,276 V44 H1016", "g")}</g>')
sigs = (signal(520, 184, 256, '분노면 변환 켜기', .2) + signal(768, 184, 270, '욕설이면 묵음', .3) + signal(1016, 184, 244, '화면에 자막', .45))
msvg = (f'<svg viewBox="0 0 1136 410" width="1136" height="410" role="img" aria-label="모델 동작 흐름: 고객 소리를 세 모델이 듣고 두 모델이 바꿔 상담원에게 전달"><defs>{mk}'
        '<linearGradient id="gg24" x1="0" x2="1"><stop offset="0" stop-color="#2f8f5b"/><stop offset=".55" stop-color="#e9b949"/><stop offset="1" stop-color="#d2453b"/></linearGradient></defs>'
        + '<rect x="396" y="10" width="740" height="186" rx="18" fill="#f3f7fd"/>' + tx(412, 32, '듣고 판단 · 모델 3개', '#42506a', 'start', 14)
        + '<rect x="138" y="222" width="868" height="170" rx="18" fill="#f3f7fd" opacity=".0"/>'
        + taps + sigs + pipe + stations + gate + judge + flt + stt + cust + agent
        + tx(214, 262, '소리 바꾸기 · 모델 2개', '#42506a', 'start', 14) + '</svg>')
p_mdl = sec('md26 md24 ar24', '모델 동작 흐름', ''
            f'<div class="mv24 pop" style="--pd:.1s">{msvg}{dots_svg("0 0 1136 410", 1136, 410)}</div>')

# 16 DB 구성: 실제 테이블 ERD (01_schema.sql 기준). 표마다 PK·FK와 핵심 칸만
HC = {'r': '#6b7891', 'e': '#255fbf', 'a': '#3f7f9a', 'x': '#9aa6ba'}       # 기준 / 원천 / 집계 / 따로 보관
def tb(x, y, w, name, ko, k, rows, d):
    h = 24 + 16 * len(rows) + 8; c = HC[k]
    o = (f'<g class="st24" style="--bd:{d:.2f}s"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#fff" stroke="{c}" stroke-width="1.4"'
         + (' stroke-dasharray="5 4"' if k == 'x' else '') + f'/><path d="M{x},{y + 8} a8,8 0 0 1 8,-8 h{w - 16} a8,8 0 0 1 8,8 v16 h-{w} z" fill="{c}"/>'
         f'<text x="{x + 10}" y="{y + 16.5}" font-size="12.5" font-weight="700" fill="#fff">{name}</text>'
         f'<text x="{x + w - 10}" y="{y + 16.5}" font-size="11.5" text-anchor="end" fill="#fff" opacity=".9">{ko}</text>')
    for n, (key, col) in enumerate(rows):
        yy = y + 24 + 16 * n + 15
        if key: o += f'<text x="{x + 10}" y="{yy}" font-size="9.5" font-weight="700" fill="{"#c0622b" if "PK" in key else "#255fbf"}">{key}</text>'
        o += f'<text x="{x + 42}" y="{yy}" font-size="11.5" fill="#24324a">{col}</text>'
    return o + '</g>', h
def rel(dd, many=True):
    return (f'<path d="{_round(dd, 8)}" fill="none" stroke="#8a9ab5" stroke-width="1.4" marker-start="url(#e1)" '
            f'marker-end="url(#{"eN" if many else "e1e"})"/>')
emk = ('<marker id="e1" viewBox="0 0 12 12" refX="1" refY="6" markerWidth="12" markerHeight="12" markerUnits="userSpaceOnUse" orient="auto-start-reverse">'
       '<path d="M7,1 V11" stroke="#8a9ab5" stroke-width="1.4"/></marker>'
       '<marker id="e1e" viewBox="0 0 12 12" refX="11" refY="6" markerWidth="12" markerHeight="12" markerUnits="userSpaceOnUse" orient="auto">'
       '<path d="M5,1 V11" stroke="#8a9ab5" stroke-width="1.4"/></marker>'
       '<marker id="eN" viewBox="0 0 12 12" refX="12" refY="6" markerWidth="12" markerHeight="12" markerUnits="userSpaceOnUse" orient="auto">'
       '<path d="M1,6 L12,1 M1,6 L12,11 M1,6 H12" stroke="#8a9ab5" stroke-width="1.4" fill="none"/></marker>')
T = {}
def put(key, *a):
    g, h = tb(*a); T[key] = (a[0], a[1], a[2], h); return g
PF, F, P_ = 'PK FK', 'FK', 'PK'
def area(x, y, w, h, t, n, c):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{c}" fill-opacity=".07" stroke="{c}" stroke-opacity=".45" stroke-width="1.3"/>'
            f'<text x="{x + 12}" y="{y + 21}" font-size="14" font-weight="700" fill="{c}">{t}</text>'
            f'<text x="{x + w - 12}" y="{y + 21}" font-size="12" text-anchor="end" fill="{c}">{n}</text>')
def view(x, y, w, name, note):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="32" rx="8" fill="#fff" stroke="#9aa6ba" stroke-width="1.2" stroke-dasharray="4 3"/>'
            f'<text x="{x + 10}" y="{y + 20.5}" font-size="9.5" font-weight="700" fill="#6b7891">VIEW</text>'
            f'<text x="{x + 44}" y="{y + 20.5}" font-size="11.5" font-weight="600" fill="#24324a">{name}</text>'
            f'<text x="{x + w - 10}" y="{y + 20.5}" font-size="11" text-anchor="end" fill="#6b7891">{note}</text>')
CR, CE, CA, CM = '#6b7891', '#255fbf', '#0f8b8d', '#c0622b'
frames = (area(0, 0, 214, 462, '공통 · 기준', '테이블 5', CR) + area(230, 0, 470, 462, '원천 테이블', '5', CE)
          + area(716, 0, 420, 176, '상담원 DB', '테이블 2 · 뷰 1', CA) + area(716, 192, 420, 270, '관리자 DB', '테이블 4 · 뷰 5', CM))
boxes = (put('teams', 12, 36, 190, 'teams', '팀', 'r', [(P_, 'team_id'), ('', 'name')], .2)
  + put('agents', 12, 108, 190, 'agents', '상담원', 'r', [(P_, 'agent_id'), (F, 'team_id'), ('', 'display_name'), ('', 'active')], .25)
  + put('mv', 12, 212, 190, 'model_versions', '모델 버전', 'r', [(P_, 'version_id'), ('', 'component')], .3)
  + put('kws', 12, 284, 190, 'kws_keywords', '욕설 낱말', 'r', [(P_, 'keyword_id'), ('', 'word · kind')], .35)
  + put('dl', 12, 360, 190, 'dead_letters', '저장 실패', 'x', [(P_, 'id'), ('', 'row_data (jsonb)'), ('', 'replayed_at')], .4)
  + put('calls', 242, 36, 200, 'calls', '통화', 'e', [(P_, 'call_id'), (F, 'agent_id'), ('', 'started_at · ended_at'), (F, 'judge_ver 외 3')], .45)
  + put('rep', 478, 36, 210, 'agent_reports', '신고', 'e', [(P_, 'event_id'), (F, 'call_id'), ('', 'reason')], .5)
  + put('fb', 478, 124, 210, 'agent_feedback', '오탐 의견', 'e', [(P_, 'event_id'), (F, 'call_id'), ('', 'target')], .55)
  + put('sc', 478, 212, 210, 'setting_changes', '설정 변경', 'e', [(P_, 'event_id'), (F, 'call_id'), ('', 'strength · voice_id')], .6)
  + put('ab', 478, 300, 210, 'abuse_events', '욕설·협박', 'e', [(P_, 'event_id'), (F, 'call_id'), (F, 'keyword_id'), ('', 'kind · offset_ms')], .65)
  + put('live', 728, 36, 196, 'agent_status_live', '실시간 상태', 'a', [(PF, 'agent_id'), ('', 'state · anger_now'), ('', 'abuse_ms_10m')], .7)
  + put('set', 932, 36, 192, 'agent_settings', '설정', 'a', [(PF, 'agent_id'), ('', 'auto_mode · strength'), ('', 'voice_id')], .75)
  + put('pa', 728, 228, 196, 'protection_actions', '보호 조치', 'a', [(P_, 'action_id'), (F, 'agent_id · call_id'), ('', 'rule · status'), ('', 'retention_hold')], .8)
  + put('exp', 932, 228, 192, 'agent_exposure_1m', '1분 노출', 'a', [(P_, 'agent_id + 분'), ('', 'abuse_ms · anger')], .85)
  + put('use', 932, 302, 192, 'conversion_usage_1d', '', 'a', [(P_, 'agent_id + day'), ('', 'converted_ms')], .9)
  + put('cs', 728, 334, 196, 'call_stats', '통화별 처리', 'a', [(PF, 'call_id'), ('', 'anger_ms · converted_ms')], .95)
  + view(728, 128, 396, 'mart_agent_me', '자기 기록만 보임 (RLS)')
  + view(728, 418, 396, 'mart_admin_* 5개', 'live · protection · minutes · daily · abuse'))
mid = lambda k, f=.5: T[k][1] + 24 + (T[k][3] - 24) * f
rels = (rel(f'M107,{36 + T["teams"][3]} V108')
  + rel('M202,118 H222 V62 H242') + rel(f'M202,{mid("mv"):.0f} H222 V118 H242')
  + ''.join(rel(f'M442,{mid("calls", .2):.0f} H460 V{mid(k, .3):.0f} H478') for k in ('rep', 'fb', 'sc', 'ab'))
  + rel(f'M202,{mid("kws"):.0f} H222 V{mid("ab", .85):.0f} H478')
  + rel('M12,170 H-6 V-12 H706 V88 H716') + rel('M12,170 H-6 V-12 H706 V330 H716'))
erd = f'<svg viewBox="-14 -20 1152 484" width="1136" height="477" role="img" aria-label="DB 테이블 관계도"><defs>{emk}</defs>{frames}{rels}{boxes}</svg>'
# 12/22 측정: 팀 DB를 복사해 가상 상담원 300명·약 1달치(통화 52.6만 건)로 늘려, 관리자 일별 분석을 원천에서 매번 계산 2,626ms vs 대시보드 테이블 읽기 1.6ms (5회 중앙값)
p_db = sec('db24 ar24', 'DB 구성', '<div class="lg24"><span class="tnum">테이블 16 · 뷰 6</span></div>'
           f'<div class="ev24 pop" style="--pd:.1s">{erd}</div>', 'PostgreSQL 하나 안에서 권한으로 나눔: 상담원은 상담원 뷰만, 관리자는 관리자 뷰만 읽음 · 음성은 저장하지 않음')
p_db = p_db.replace('<span class="logo">cushion</span>', '<span class="logo">cushion</span><span class="src">대시보드 조회: 원천 테이블에서 매번 계산 2.6초 → 대시보드용 테이블 읽기 0.002초 (상담원 300명 · 1달치 가상 데이터)</span>', 1)   # 12/22 요청: 측정값은 하단 출처 줄에




# 18 성능 결과: 6칸, 칸마다 숫자 + 그 숫자를 보여주는 그림(막대·점·사람). 페이지가 열리면 그림이 차오름
PC, PG, PW, PH = 1136, 16, 368, 212
def pcard(i, title, num, unit, desc, note, vis):
    x, y = (i % 3) * (PW + PG), (i // 3) * (PH + PG)
    return (f'<g class="st24" style="--bd:{.15 + i * .1:.2f}s"><rect x="{x}" y="{y}" width="{PW}" height="{PH}" rx="18" fill="#f5f8fd"/>'
            + f'<text x="{x + 22}" y="{y + 34}" font-size="15" font-weight="600" fill="#42506a">{title}</text>'
            + f'<text x="{x + 22}" y="{y + 84}" font-size="44" font-weight="700" fill="#255fbf" letter-spacing="-1">{num}<tspan font-size="19" font-weight="600" dx="4">{unit}</tspan></text>'
            + vis(x + 22, y + 106, i)
            + f'<text x="{x + 22}" y="{y + 176}" font-size="14" font-weight="500" fill="#0b1220">{desc}</text>'
            + f'<text x="{x + 22}" y="{y + 197}" font-size="12.5" font-weight="500" fill="#8a94a6">{note}</text></g>')
VW = PW - 44
gd = lambda i, k=0: f'style="--gd:{.7 + i * .15 + k:.2f}s"'
def bar(x, y, w, frac, col, i, k=0, h=12):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" fill="#e3eaf5"/>'
            f'<rect class="gw" {gd(i, k)} x="{x}" y="{y}" width="{w * frac:.1f}" height="{h}" rx="{h / 2}" fill="{col}"/>')
def v_judge(x, y, i):     # 86%
    return bar(x, y + 8, VW, .86, '#255fbf', i, h=14) + f'<text x="{x + VW * .86:.0f}" y="{y + 40}" font-size="12" font-weight="600" fill="#255fbf" text-anchor="middle">86</text>' \
           + f'<text x="{x + VW}" y="{y + 40}" font-size="12" fill="#8a94a6" text-anchor="end">100</text>'
def v_threat(x, y, i):    # 35개 중 31개: 점 35개
    out = ''
    for k in range(35):
        cx, cy = x + 8 + (k % 18) * (VW - 16) / 17, y + 12 + (k // 18) * 22
        on = k < 31
        out += f'<circle class="dt" style="--gd:{.5 + i * .1 + k * .025:.3f}s" cx="{cx:.1f}" cy="{cy}" r="7" fill="{"#255fbf" if on else "none"}" stroke="{"#255fbf" if on else "#b8c4d8"}" stroke-width="1.6"/>'
    return out
def v_stt(x, y, i):       # 기존 53.5% → 우리 85.1%
    return (f'<text x="{x}" y="{y + 14}" font-size="12" fill="#6b7891">기존</text>' + bar(x + 40, y + 4, VW - 84, .535, '#9aa6ba', i, h=11)
            + f'<text x="{x + VW}" y="{y + 14}" font-size="12" fill="#6b7891" text-anchor="end">53.5</text>'
            + f'<text x="{x}" y="{y + 40}" font-size="12" font-weight="600" fill="#255fbf">우리</text>' + bar(x + 40, y + 30, VW - 84, .851, '#255fbf', i, .15, h=11)
            + f'<text x="{x + VW}" y="{y + 40}" font-size="12" font-weight="600" fill="#255fbf" text-anchor="end">85.1</text>')
def v_noise(x, y, i):     # 잡음 섞인 파형 → 또렷한 파형
    import math as _m
    n = ' '.join(f'{x + k:.0f},{y + 22 + 15 * _m.sin(k / 7) * (.5 + .5 * _m.sin(k / 2.3)) + 5 * _m.sin(k * 1.7):.1f}' for k in range(0, 140, 2))
    c = ' '.join(f'{x + 188 + k:.0f},{y + 22 + 15 * _m.sin(k / 7):.1f}' for k in range(0, 138, 2))
    return (f'<polyline points="{n}" fill="none" stroke="#9aa6ba" stroke-width="2" stroke-linejoin="round"/>'
            + f'<path d="M{x + 150},{y + 22} H{x + 176}" stroke="#255fbf" stroke-width="2" marker-end="url(#a24b)"/>'
            + f'<g class="gw" {gd(i)}><polyline points="{c}" fill="none" stroke="#255fbf" stroke-width="2.4" stroke-linejoin="round"/></g>')
def v_rt(x, y, i):        # 0~240ms 막대 위에 115~140ms
    s_ = (VW - 4) / 240
    return (bar(x, y + 8, VW - 4, 140 / 240, '#255fbf', i, h=14)
            + f'<rect x="{x + 115 * s_:.1f}" y="{y + 8}" width="{25 * s_:.1f}" height="14" fill="#8fb3ea" class="dt" style="--gd:{1.3 + i * .1:.2f}s"/>'
            + f'<line x1="{x + VW - 4}" y1="{y}" x2="{x + VW - 4}" y2="{y + 30}" stroke="#d2453b" stroke-width="2"/>'
            + f'<text x="{x + VW - 4}" y="{y + 44}" font-size="12" font-weight="600" fill="#d2453b" text-anchor="end">한계 240ms</text>'
            + f'<text x="{x}" y="{y + 44}" font-size="12" fill="#8a94a6">0</text>')
def v_ab(x, y, i):        # 30명 중 24명: 사람 아이콘 30개
    out = ''
    for k in range(30):
        cx, cy = x + 8 + (k % 15) * (VW - 16) / 14, y + 4 + (k // 15) * 24
        col = '#255fbf' if k < 24 else '#c3cddd'
        out += (f'<g class="dt" style="--gd:{.5 + i * .1 + k * .03:.2f}s" fill="{col}"><circle cx="{cx:.1f}" cy="{cy + 4}" r="4"/>'
                f'<path d="M{cx - 7:.1f},{cy + 19} a7,7 0 0 1 14,0 z"/></g>')
    return out
# 흐름: 세 모델 결과(왼쪽) → 체감 효과(오른쪽), 바닥 띠는 실시간 처리. 자막은 부록
LW, LH, LG, RX = 432, 124, 14, 512
def lcard(k, title, num, unit, desc, vis):
    y = k * (LH + LG)
    return (f'<g class="st24" style="--bd:{.15 + k * .12:.2f}s"><rect x="0" y="{y}" width="{LW}" height="{LH}" rx="18" fill="#f5f8fd"/>'
            + f'<text x="22" y="{y + 32}" font-size="15" font-weight="600" fill="#42506a">{title}</text>'
            + f'<text data-cu="1" data-cd="{.7 + .15 * k:.2f}" data-dur="1100" x="22" y="{y + 80}" font-size="40" font-weight="700" fill="#255fbf" letter-spacing="-1">{num}<tspan font-size="18" font-weight="600" dx="4">{unit}</tspan></text>'
            + f'<text x="22" y="{y + 106}" font-size="13" font-weight="500" fill="#6b7891">{desc}</text>' + vis(240, y, k) + '</g>')
def lv_judge(x, y, k):
    return (bar(x, y + 56, 170, .86, '#255fbf', k, h=14) + f'<text x="{x + 170 * .86:.0f}" y="{y + 90}" font-size="12" font-weight="600" fill="#255fbf" text-anchor="middle">86</text>'
)
def lv_filter(x, y, k):
    out = ''
    for j in range(35):
        cx, cy = x + 8 + (j % 7) * 25.5, y + 26 + (j // 7) * 18
        on = j < 31
        out += f'<circle class="dt" style="--gd:{.85 + j * .028:.3f}s" cx="{cx:.1f}" cy="{cy}" r="6.5" fill="{"#255fbf" if on else "none"}" stroke="{"#255fbf" if on else "#b8c4d8"}" stroke-width="1.6"/>'
    return out
def lv_noise(x, y, k):
    import math as _m
    n = ' '.join(f'{x + j:.0f},{y + 62 + 13 * _m.sin(j / 6) * (.5 + .5 * _m.sin(j / 2.3)) + 5 * _m.sin(j * 1.7):.1f}' for j in range(0, 68, 2))
    c = ' '.join(f'{x + 104 + j:.0f},{y + 62 + 13 * _m.sin(j / 6):.1f}' for j in range(0, 68, 2))
    return (f'<polyline points="{n}" fill="none" stroke="#9aa6ba" stroke-width="2" stroke-linejoin="round"/>'
            + f'<path d="M{x + 74},{y + 62} H{x + 94}" stroke="#255fbf" stroke-width="2" marker-end="url(#a24b)"/>'
            + f'<g class="gw" data-draw="1" {gd(k)}><polyline pathLength="1" stroke-dasharray="1 1" points="{c}" fill="none" stroke="#255fbf" stroke-width="2.4" stroke-linejoin="round"/></g>')
cards = (lcard(0, '감정 판별', '86', '%', '화난 목소리를 분노로 잡은 비율', lv_judge)
         + lcard(1, '욕설·협박 필터', '31', '/35', '협박 문장 35개 중 31개를 잡음 (89%)', lv_filter)
         + lcard(2, '잡음 제거', '+6', 'dB', '말소리가 잡음보다 약 4배 또렷', lv_noise))
RH = 3 * LH + 2 * LG; RC = RH / 2
MX = (LW + RX) / 2
br18 = [f'M{LW},{k * (LH + LG) + LH / 2:.0f} H{MX:.0f} V{RC:.0f}' if k != 1 else f'M{LW},{RC:.0f} H{MX:.0f}' for k in range(3)]
arrows = ''.join(arw(p, delay=.5 + .12 * k, head=False) for k, p in enumerate(br18)) + arw(f'M{MX:.0f},{RC:.0f} H{RX - 4}', delay=.8)
people = ''
for j in range(30):
    cx, cy = RX + 56 + (j % 10) * 56, 206 + (j // 10) * 58
    col = '#255fbf' if j < 24 else '#c3cddd'
    people += (f'<g class="dt" style="--gd:{2.0 + j * .025:.3f}s" fill="{col}"><circle cx="{cx}" cy="{cy}" r="10"/>'
               f'<path d="M{cx - 17},{cy + 34} a17,17 0 0 1 34,0 z"/></g>')
right = (f'<g class="st24" style="--bd:.6s"><rect x="{RX}" y="0" width="{1136 - RX}" height="{RH}" rx="20" fill="#eaf1fc" stroke="#255fbf" stroke-width="1.5"/>'
         + f'<text x="{RX + 32}" y="44" font-size="17" font-weight="600" fill="#1d4fa8">체감 효과 · A/B 테스트</text>'
         + f'<text data-cu="1" data-cd="2.0" data-dur="750" x="{RX + 32}" y="118" font-size="68" font-weight="700" fill="#255fbf" letter-spacing="-2">24<tspan font-size="26" font-weight="600" dx="6">/30명</tspan></text>'
         + f'<text x="{RX + 32 + 250}" y="100" font-size="16" font-weight="600" fill="#0b1220">불쾌감이 줄었다고 응답</text>'
         + f'<text x="{RX + 32 + 250}" y="122" font-size="13" font-weight="500" fill="#6b7891">목소리 변환 · 욕설 묵음 · 잡음 제거를 모두 켠 소리</text>'
         + people + '</g>')
SY = RH + 18; sx = (1136 - 410) / 240
strip = (f'<g class="st24" style="--bd:1.1s"><rect x="0" y="{SY}" width="1136" height="58" rx="16" fill="#f5f8fd"/>'
         + f'<text x="22" y="{SY + 36}" font-size="15" font-weight="600" fill="#42506a">실시간 처리</text>'
         + f'<text x="126" y="{SY + 38}" font-size="26" font-weight="700" fill="#255fbf" letter-spacing="-.5">115–140<tspan font-size="14" dx="3">ms</tspan></text>'
         + f'<text x="262" y="{SY + 36}" font-size="13" font-weight="500" fill="#6b7891">0.24초 분량 처리 시간</text>'
         + bar(400, SY + 23, 240 * sx, 140 / 240, '#255fbf', 3, h=12)
         + f'<rect class="dt" style="--gd:1.8s" x="{400 + 115 * sx:.1f}" y="{SY + 23}" width="{25 * sx:.1f}" height="12" fill="#8fb3ea"/>'
         + f'<line x1="{400 + 240 * sx - 2:.1f}" y1="{SY + 14}" x2="{400 + 240 * sx - 2:.1f}" y2="{SY + 44}" stroke="#d2453b" stroke-width="2"/>'
         + f'<text x="{400 + 240 * sx - 10:.1f}" y="{SY + 18}" font-size="11.5" font-weight="600" fill="#d2453b" text-anchor="end">한계 240ms</text></g>')
psvg = (f'<svg viewBox="0 0 1136 {SY + 58}" width="1136" height="{SY + 58}" role="img" aria-label="세 모델 성능이 모여 체감 효과로 이어짐, 바닥은 실시간 처리 시간"><defs>{mk}</defs>'
        + arrows + cards + right + strip + '</svg>')
p_perf = sec('pf24 ar24', '성능 결과', f'<div class="pv24">{psvg}{dots_svg(f"0 0 1136 {SY + 58}", 1136, SY + 58)}</div>', '감정 판별: 시험 세트, 기준 0.4 · 처리 시간: RTX 3050 한 장 · 자막 성능은 부록')

# 19 기대 효과: 위 이점 3개 → 가운데 "스트레스가 줄면 퇴사도 줄어듦" → 아래 ROI 계산식
EW3, EG3 = 360, 28
def ecard(k, ic, title, l1, l2):
    x = k * (EW3 + EG3)
    return (f'<g class="st24" style="--bd:{.15 + k * .12:.2f}s"><rect x="{x}" y="0" width="{EW3}" height="150" rx="18" fill="#fff" stroke="#c9d6ea" stroke-width="1.5"/>'
            + f'<circle cx="{x + 52}" cy="46" r="24" fill="#eaf1fc"/>' + icon(ic, x + 39, 33, 26, '#255fbf')
            + f'<text x="{x + 90}" y="54" font-size="22" font-weight="700" fill="#0b1220">{title}</text>'
            + f'<text x="{x + 28}" y="101" font-size="19" font-weight="700" fill="#255fbf">{l1}</text>'
            + f'<text x="{x + 28}" y="125" font-size="16.5" font-weight="500" fill="#42506a">{l2}</text></g>')
ecards = (ecard(0, 'head', '상담원', '듣기 전에 보호', '화난 목소리는 차분하게, 욕설은 묵음')
          + ecard(1, 'bell', '관리자', '휴식이 필요한 상담원 확인', '폭언 노출 시간과 협박 알림을 한 화면에')
          + ecard(2, 'law', '회사', '법적 의무 대응', '산업안전보건법 제41조 보호 조치 지원'))
EC = [k * (EW3 + EG3) + EW3 / 2 for k in range(3)]
epaths = [f'M{EC[0]:.0f},150 V227 H{EC[1] - 152:.0f}', f'M{EC[2]:.0f},150 V227 H{EC[1] + 152:.0f}', f'M{EC[1]:.0f},150 V208', f'M{EC[1]:.0f},244 V278']
econn = ''.join(arw(p, delay=.5 + .1 * k) for k, p in enumerate(epaths[:3])) + arw(epaths[3], delay=.75)
pill = (f'<g class="st24" style="--bd:.55s"><rect x="{EC[1] - 150:.0f}" y="210" width="300" height="34" rx="17" fill="#eaf1fc" stroke="#255fbf" stroke-width="1.5"/>'
        + f'<text x="{EC[1]:.0f}" y="232" font-size="14.5" font-weight="600" fill="#1d4fa8" text-anchor="middle">상담원 이직 감소</text></g>')
RY = 282
CW = 296     # 세 칸 같은 너비, 가운데를 위 카드 가운데(EC)에 맞춤
CX = [EC[k] - CW / 2 for k in range(3)]; CO = CX[1] - CX[0] - CW
def chip(k, big, small, d, hi=False):
    x = CX[k]
    return (f'<g class="st24" style="--bd:{d:.2f}s"><rect x="{x}" y="{RY + 56}" width="{CW}" height="84" rx="14" fill="{"#fff" if hi else "#ffffff1f"}"/>'
            + f'<text data-cu="1" data-cd="{1.3 if k < 2 else 2.2}" data-dur="900" x="{x + 22}" y="{RY + 96}" font-size="32" font-weight="700" fill="{"#255fbf" if hi else "#fff"}" letter-spacing="-.5">{big}</text>'
            + f'<text x="{x + 22}" y="{RY + 122}" font-size="13.5" font-weight="600" fill="{"#42506a" if hi else "#cfe0fb"}">{small}</text></g>')
op = lambda k, t: f'<g class="sa24" style="--bd:{.95 + k * .15:.2f}s"><text x="{CX[k] + CW + CO / 2:.0f}" y="{RY + 108}" font-size="28" font-weight="600" fill="#cfe0fb" text-anchor="middle">{t}</text></g>'
roi = (f'<g class="st24" style="--bd:.7s"><rect x="0" y="{RY}" width="1136" height="164" rx="22" fill="url(#roi25)"/>'
       + f'<text x="32" y="{RY + 36}" font-size="15" font-weight="600" fill="#cfe0fb">ROI · 300석 콜센터에서 이직률이 5%p 줄면</text></g>'
       + chip(0, '15명', '1년에 덜 그만두는 상담원', .85) + op(0, '×')
       + chip(1, '648만 원', '1명 새로 뽑고 교육하는 비용', 1.0) + op(1, '=')
       + chip(2, '9,720만 원', '1년에 아끼는 비용', 1.15, True))
esvg = (f'<svg viewBox="0 0 1136 {RY + 164}" width="1136" height="{RY + 164}" role="img" aria-label="기대 효과 세 가지가 이직 감소로 이어지고, ROI 계산으로 연 9,720만 원 절감"><defs>{mk}'
        '<linearGradient id="roi25" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2052a6"/><stop offset="1" stop-color="#255fbf"/></linearGradient></defs>'
        + econn + ecards + pill + roi + '</svg>')
p_eff = sec('ef25 ar24', '기대 효과', f'<div class="ev25">{esvg}{dots_svg(f"0 0 1136 {RY + 164}", 1136, RY + 164)}</div>',
            '1명당 비용: 2026년 최저임금 월급 기준 약 3개월분(교육·적응·채용, 보수적 기준) · 이직 감소폭은 가정이며 도입 후 측정')

# 20 한계점
# 12/22 디자인 다시: 세 줄 목록 → 18쪽 카드와 같은 모양의 카드 3장 (아이콘 · 한계 · 지금까지 확인한 범위)
lim = [('phone', '실제 전화망 미연동', '콜센터 교환기(PBX)에 연결하지 못해 현장 적용 여부는 확인 못 함'),
       ('gauge', '동시 통화 미검증', '여러 통화가 한꺼번에 들어올 때 버틸 수 있는지 시험 못 함'),
       ('wave', '변환 후 발음 뭉개짐', '목소리를 바꾸면 일부 단어가 또렷하게 들리지 않음')]
_ic = lambda k: f'<svg viewBox="0 0 56 56" width="56" height="56" aria-hidden="true"><circle cx="28" cy="28" r="28" fill="#eaf1fc"/>{icon(k, 14, 14, 28, "#255fbf")}</svg>'
lr = '<div class="lg25">' + ''.join(f'<div class="lc25 pop" style="{pd(i, .2, .2)}"><div class="li25">{_ic(k)}<b class="tnum">{i + 1}</b></div><h3>{a}</h3><p>{d}</p></div>' for i, (k, a, d) in enumerate(lim)) + '</div>'
p_lim = sec('lm24', '한계점', lr)

# 22 부록 목차: 모델 상세 4장 + 비용 근거만
apx = old(20)
keep = ['감정 판별기', '목소리 변환', '욕설·협박 필터', '잡음 제거, 자막', '비용 목표 근거']
bt = re.findall(r'<button type="button" class="tl20.*?</button>', apx, re.S); assert len(bt) == 8
nb = []
for b in bt:
    t = re.search(r'<b>(.*?)</b>', b)[1]
    if t in keep:
        n = 25 + keep.index(t)
        b = re.sub(r'data-go="\d+"', f'data-go="{n - 1}"', b); b = re.sub(r'<i class="tnum">\d+쪽</i>', f'<i class="tnum">{n}쪽</i>', b)
        b = re.sub(r'--pd:[\d.]+s', f'--pd:{.15 + keep.index(t) * .1:.2f}s', b); nb.append((keep.index(t), b))
assert len(nb) == 5
i0 = apx.index(bt[0]); i1 = apx.index(bt[-1]) + len(bt[-1])
apx = apx[:i0] + ''.join(b for _, b in sorted(nb)) + apx[i1:]
# 12/22 요청: 부록 27쪽 소프트뱅크 SoftVoice 시연 영상(인터넷이 안 될 때 대비)
_play = '<svg viewBox="0 0 360 118" aria-hidden="true"><g transform="translate(142 21) scale(1.2)"><circle cx="32" cy="32" r="30" fill="#255fbf"/><path d="M26 20v24l19-12z" fill="#fff"/></g></svg>'
_last = sorted(nb)[-1][1]
_sv = re.sub(r'<span class="vi20">.*?</span>', f'<span class="vi20">{_play}</span>', _last, count=1, flags=re.S)
_sv = re.sub(r'data-go="\d+"', 'data-go="31"', _sv); _sv = re.sub(r'<b>.*?</b>', '<b>소프트뱅크 시연</b>', _sv)
_sv = re.sub(r'<i class="tnum">\d+쪽</i>', '<i class="tnum">32쪽</i>', _sv); _sv = re.sub(r'<em>.*?</em>', '<em>SoftVoice 공식 영상</em>', _sv)
_sv = re.sub(r'--pd:[\d.]+s', '--pd:0.85s', _sv)
# 12/23 요청: 소프트뱅크 앞(30쪽)에 학습·검증 데이터 페이지
_db = ('<svg viewBox="0 0 360 118" aria-hidden="true">' + ''.join(f'<rect x="{x}" y="{22 + k * 26}" width="{w}" height="18" rx="5" fill="{c}"/>'
       for k in range(3) for x, w, c in ((70, 54, '#255fbf'), (132, 92, '#c3d6f3'), (232, 58, '#f2c4a4'))) + '</svg>')
_dt = re.sub(r'<span class="vi20">.*?</span>', f'<span class="vi20">{_db}</span>', _last, count=1, flags=re.S)
for _a, _b in ((r'data-go="\d+"', 'data-go="29"'), (r'<b>.*?</b>', '<b>학습·검증 데이터</b>'), (r'<i class="tnum">\d+쪽</i>', '<i class="tnum">30쪽</i>'),
               (r'<em>.*?</em>', '<em>모델별로 쓴 음성 데이터</em>'), (r'--pd:[\d.]+s', '--pd:0.65s')):
    _dt, _n = re.subn(_a, _b, _dt); assert _n == 1, _a
# 12/23 요청: 소프트뱅크 앞(31쪽)에 RVC로 바꾼 소리 (21쪽 형식)
_w = lambda y, c: '<path d="M' + ' L'.join(f'{x},{y + 20 * math.sin((x - 90) / 180 * math.pi * 10):.1f}' for x in range(90, 271, 2)) + f'" fill="none" stroke="{c}" stroke-width="2.8" stroke-linecap="round"/>'
_rv = re.sub(r'<span class="vi20">.*?</span>', f'<span class="vi20"><svg viewBox="0 0 360 118" aria-hidden="true">{_w(32, "#e07a3c")}{_w(86, "#255fbf")}</svg></span>', _last, count=1, flags=re.S)
for _a, _b in ((r'data-go="\d+"', 'data-go="30"'), (r'<b>.*?</b>', '<b>RVC 변환</b>'), (r'<i class="tnum">\d+쪽</i>', '<i class="tnum">31쪽</i>'),
               (r'<em>.*?</em>', '<em>같은 통화를 RVC로 바꾼 소리</em>'), (r'--pd:[\d.]+s', '--pd:0.75s')):
    _rv, _n = re.subn(_a, _b, _rv); assert _n == 1, _a
apx = apx.replace(_last, _last + _dt + _rv + _sv, 1)
data30 = [('감정 판별기', 'AI Hub 감정 음성·자유대화·119 신고 등 7종, ETRI 감정 음성', '29,871개', '처음 듣는 사람의 음성', '5,605개'),
          ('목소리 변환', '같은 문장을 화난 말과 차분한 말로 읽은 음성 (AI Hub, ETRI, 팀원 2명)', '2,114쌍 + 팀원 녹음', '처음 듣는 사람의 화난 문장', '5명'),
          ('욕설·협박 필터', 'AI Hub 은어·속어 발화, 저음질 전화 상담, 자유대화, 119 신고 전화', '', '학습에 안 쓴 119·상담 통화 속 욕설', '협박 문장 35개'),
          ('자막', 'AI Hub 119 신고 전화, 저음질 전화 상담, 은어·속어 발화, 팀원 4명 녹음', '', '학습에 안 쓴 119·상담 전화 1,000발화', '욕설 202개'),
          ('잡음 제거', '공개 한국어 음성(Zeroth) + 공개 소음(DEMAND, MS-SNSD)', '', '처음 듣는 사람 10명의 음성', '실제 소음 96개')]
_c = lambda t, n: f'<div><p>{t}</p>' + (f'<b class="tnum">{n}</b>' if n else '') + '</div>'
p_data = sec('dt30', '학습·검증 데이터', '<div class="tb30"><div class="th30"><span>모델</span><span>학습에 쓴 데이터</span><span>검증에 쓴 데이터</span></div>'
    + ''.join(f'<div class="tr30 pop" style="{pd(i, .2, .12)}"><h3>{m}</h3>{_c(a, an)}{_c(b, bn)}</div>' for i, (m, a, an, b, bn) in enumerate(data30)) + '</div>')
SV_URL = 'https://youtu.be/Fs7GHWrT0_Q'
p_sv = sec('sv25', '소프트뱅크 SoftVoice 시연',
    '<div class="vb25 pop" style="--pd:.15s"><video id="sv25" data-file="softvoice_anger.mp4" controls preload="metadata" playsinline></video>'
    f'<div class="nf25" hidden><b>영상 파일이 이 페이지 옆에 없습니다</b><span>발표용 파일과 같은 폴더에 softvoice_anger.mp4를 두거나, 유튜브에서 보세요</span><a href="{SV_URL}" target="_blank" rel="noopener">{SV_URL}</a></div></div>'
    '<script>(()=>{const v=document.getElementById("sv25");v.addEventListener("error",()=>{v.hidden=true;v.nextElementSibling.hidden=false});v.src=v.dataset.file})()</script>')
p_sv = p_sv.replace('<span class="logo">cushion</span>', f'<span class="logo">cushion</span><span class="src">출처: 소프트뱅크 공식 YouTube 「SoftVoice 분노 억제(AI 음성 변환)」 영상 {SV_URL} · 화난 고객 목소리 → 변환 후 목소리 비교(62초)</span>', 1)

# 새 페이지 등장 박자를 기존 페이지(.pop: 0.2초 간격, 0.5초 동안 8px 올라오기)와 맞춤:
# 작은 조각마다 다른 지연 대신, 나오는 순서대로 4묶음(.2 .4 .6 .8초)으로 나눠 한 덩어리씩 등장
def tierize(h):
    # 상자(st24) 지연값을 순서대로 4묶음(.2 .4 .6 .8초)으로. 화살표·글자(sa24)는 바로 앞에 나오던 상자와 같은 묶음 → 같이 나옴
    pat = r'(class="(s[ta])24" style="--bd:)([\d.]+)(s")'
    box = sorted({float(m[3]) for m in re.finditer(pat, h) if m[2] == 'st'})
    if not box: return h
    tb = {v: min(3, i * 4 // len(box)) for i, v in enumerate(box)}
    def t(v): return tb[max([b for b in box if b <= v] or [box[0]])]
    return re.sub(pat, lambda m: f'{m[1]}{.2 + .2 * t(float(m[3])):.1f}{m[4]}', h)
p_arch, p_db, p_mdl, p_perf, p_eff = map(tierize, (p_arch, p_db, p_mdl, p_perf, p_eff))
# 그림을 등장 묶음별 SVG 층으로 나눔: 층 전체를 올리고 나타나게 하면 브라우저가 그림을 다시 그리지 않고
# 이미 그린 층을 움직이기만 해서 (기존 페이지의 HTML 카드와 같은 방식) 프레임이 밀리지 않음
import xml.etree.ElementTree as ET
def layerize(h):
    m = re.search(r'<svg viewBox="[^"]*" width="[\d.]+" height="[\d.]+" role="img".*?</svg>(?=<svg class="dt24"|</div>)', h, re.S)
    if not m: return h
    root = ET.fromstring(m[0]); base, tiers = [], {}
    for el in list(root):
        hit = next((e for e in el.iter() if (e.get('class') or '').split() and (e.get('class').split()[0] in ('st24', 'sa24'))), None)
        if hit is None or el.tag == 'defs': base.append(el); continue
        d = re.search(r'--bd:([\d.]+)s', hit.get('style', ''))[1]; tiers.setdefault(d, []).append(el)
    for e in root.iter():
        c = (e.get('class') or '').split()
        if c and c[0] in ('st24', 'sa24'):
            rest = ' '.join(c[1:]); (e.set('class', rest) if rest else e.attrib.pop('class'))
    ser = lambda els: ''.join(ET.tostring(e, encoding='unicode') for e in els)
    att = ' '.join(f'{k}="{v}"' for k, v in root.attrib.items() if k not in ('role', 'aria-label'))
    out = f'<svg {" ".join(f"{k}={chr(34)}{v}{chr(34)}" for k, v in root.attrib.items())}>{ser(base)}</svg>'
    out += ''.join(f'<svg {att} class="lay24" style="--bd:{d}s" aria-hidden="true">{ser(els)}</svg>' for d, els in sorted(tiers.items(), key=lambda kv: float(kv[0])))
    return h[:m.start()] + out + h[m.end():]
import os
if not os.environ.get('NOLAYER'): p_arch, p_db, p_mdl, p_perf, p_eff = map(layerize, (p_arch, p_db, p_mdl, p_perf, p_eff))
# 12/22 부록 모델 설명 4장(22~25쪽) 다시 그림: 단계 카드(그림 + 한 줄 설명) + 아래 숫자
FH = 296
def stepc(x, w, n, t, d, body, cap, cap2=''):
    return (f'<g class="st24" style="--bd:{d:.1f}s"><rect x="{x}" y="1" width="{w}" height="{FH}" rx="18" fill="#f3f7fe"/>'
            f'<circle cx="{x + 34}" cy="36" r="13" fill="#255fbf"/>' + tx(x + 34, 41, str(n), '#fff', 'middle', 14, 700) + tx(x + 56, 43, t, '#0b1220', 'start', 19, 700)
            + body + tx(x + 24, FH - (42 if cap2 else 24), cap, '#42506a', 'start', 15, 500) + (tx(x + 24, FH - 20, cap2, '#42506a', 'start', 15, 500) if cap2 else '') + '</g>')
def stat(x, big, t, note, d, col='#255fbf'):
    return (f'<g class="st24" style="--bd:{d:.1f}s">' + tx(x, 364, big, col, 'start', 36, 600) + tx(x, 394, t, '#0b1220', 'start', 16.5, 600)
            + (tx(x, 418, note, '#6b7891', 'start', 14, 500) if note else '') + '</g>')
def chip(x, y, w, t, fill, col, stroke='none', fs=15, h=34):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" stroke="{stroke}"/>' + tx(x + w / 2, y + h / 2 + 5.5, t, col, 'middle', fs, 600)
def apage(title, sub, label, body):
    sv = f'<svg viewBox="0 0 1136 440" width="1136" height="440" role="img" aria-label="{label}"><defs>{mk}</defs>{body}</svg>'
    return layerize(tierize(sec('md26 md24 ar24 ap24', title, f'<p class="sb26">{sub}</p><div class="mv24 pop" style="--pd:.15s">{sv}{dots_svg("0 0 1136 440", 1136, 440)}</div>')))
O, B, G = '#e07a3c', '#255fbf', '#2f8f5b'
# 22 감정 판별기
b1 = ('<rect x="108" y="86" width="170" height="104" rx="12" fill="#fff" stroke="#e07a3c" stroke-width="1.6" stroke-dasharray="5 4"/>' + tx(193, 76, '최근 3초', '#c0622b', 'middle', 14.5)
      + wave(22, 138, 78, 9, False, '#aab6c9', 2.2, 'apw1') + wave(116, 138, 154, 34, True, O, .9, 'apw2'))
b2 = (tx(362, 112, '평소', G, 'start', 16, 700) + wave(416, 107, 150, 11, False, G, 2.2, 'apw3') + tx(362, 188, '지금', '#c0622b', 'start', 16, 700) + wave(416, 183, 150, 30, True, O, .9, 'apw4')
      + '<path d="M582,107 h12 v76 h-12" fill="none" stroke="#5d8fdc" stroke-width="2"/>' + tx(606, 142, '얼마나', B, 'start', 16, 700) + tx(606, 163, '달라졌나', B, 'start', 16, 700))
def jrow(y, t, v, col, res, on):
    return (tx(802, y + 5, t, '#0b1220', 'start', 15.5, 600) + f'<rect x="882" y="{y - 6}" width="112" height="12" rx="6" fill="#dde7f5"/><rect x="882" y="{y - 6}" width="{112 * v:.0f}" height="12" rx="6" fill="{col}"/>'
            + chip(1008, y - 16, 106, res, B if on else '#fff', '#fff' if on else '#42506a', 'none' if on else '#c9d6ea', 14.5, 32))
b3 = (jrow(102, '분노', .86, O, '변환 켜기', True) + jrow(148, '불안·당황', .1, '#8fa3c2', '그대로 전달', False) + jrow(194, '그 외', .05, '#8fa3c2', '그대로 전달', False)
      + '<path d="M927,86 v32" stroke="#0b1220" stroke-width="2"/>' + tx(927, 79, '기준 0.4', '#0b1220', 'middle', 12.5))
a22 = apage('감정 판별기', '고객이 화났을 때만 변환을 켜는 모델', '최근 3초 목소리를 그 고객의 평소 목소리와 비교해 분노, 불안·당황, 그 외로 나눔',
    stepc(0, 300, 1, '최근 3초를 듣는다', .2, b1, '0.48초마다 다시 판단') + arw('M304,148 H336', 'b', False, .3) + stepc(340, 400, 2, '평소 목소리와 비교한다', .4, b2, '사람마다 목소리가 달라서', '같은 고객의 차분했던 목소리를 기준으로 삼음')
    + arw('M744,148 H776', 'b', False, .5) + stepc(780, 356, 3, '셋 중 하나로 정한다', .6, b3, '겁먹거나 다급한 목소리는 바꾸지 않음')
    + stat(0, '86%', '화난 목소리를 분노로 잡음', '학습에 쓰지 않은 사람의 녹음 5,605개로 시험', .8) + stat(394, '2.9%', '겁먹은 목소리를 분노로 착각', '', .8) + stat(788, '9.4%', '평범한 말을 분노로 착각', '', .8))
# 23 목소리 변환
c4 = [0, 293, 586, 879]; w4 = 257; wd = '언제와요'
v1 = wave(24, 142, 209, 38, True, O, .9, 'apw5') + ''.join(f'<path d="M{24 + 209 * k / 8:.0f},92 v100" stroke="#8fa3c2" stroke-width="1.4" stroke-dasharray="4 4"/>' for k in range(9))
v2 = ''.join(chip(315 + k * 54, 84, 46, c, '#fbe3d3', '#a94f1e', 'none', 18, 42) + f'<path d="M{338 + k * 54},132 v18 m-5,-6 l5,6 l5,-6" fill="none" stroke="#5d8fdc" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
             + chip(315 + k * 54, 156, 46, c, '#d3e2fa', '#1d4e9e', 'none', 18, 42) for k, c in enumerate(wd))
hit = {(0, 1), (0, 4), (1, 2), (1, 6), (2, 0), (2, 5), (3, 1), (3, 4)}
v3 = ''.join(f'<rect x="{608 + c * 31}" y="{84 + r * 30}" width="25" height="24" rx="5" fill="{B if (r, c) in hit else "#d3e0f4"}"/>' for r in range(4) for c in range(7))
v4 = wave(903, 118, 209, 16, False, B, 2.2, 'apw6') + ''.join(chip(901 + k * 54, 156, 46, c, B, '#fff', 'none', 18, 42) for k, c in enumerate(wd))
a23 = apage('목소리 변환', '말 내용은 그대로 두고 목소리만 차분하게 바꾸는 모델', '화난 목소리를 잘게 나눠 차분한 말투로 옮기고, 목표 목소리의 비슷한 조각으로 바꿔 다시 소리로 이음',
    stepc(c4[0], w4, 1, '잘게 나눈다', .2, v1, '화난 목소리를', '0.02초 조각으로 나눔') + arw('M260,148 H290', 'b', False, .3) + stepc(c4[1], w4, 2, '차분하게 옮긴다', .4, v2, '말은 그대로 두고', '화난 말투만 줄임')
    + arw('M553,148 H583', 'b', False, .5) + stepc(c4[2], w4, 3, '비슷한 조각을 찾는다', .6, v3, '차분하게 녹음해 둔 목소리에서', '가장 비슷한 조각 8개를 섞음') + arw('M846,148 H876', 'b', False, .7)
    + stepc(c4[3], w4, 4, '소리로 잇는다', .8, v4, '같은 말을', '차분한 목소리로 들려줌')
    + stat(0, '0.99 → 0.22', '판별기가 본 화난 정도', '1에 가까울수록 화난 목소리', .8) + stat(394, '0.92', '목표 목소리와 비슷한 정도', '1에 가까울수록 비슷', .8)
    + stat(788, '1.8점 / 5점', '처음 만든 방식의 자연스러움', '기계음 문제로 녹음 조각을 쓰는 지금 방식으로 교체', .8, '#c0622b'))
# 24 욕설·협박 필터
ws = [('무슨', 62, 0), ('개소리', 84, 1), ('예요', 62, 0)]; f1 = ''; xx = 24
for t, w, on in ws: f1 += chip(xx, 82, w, t, '#fbe3d3' if on else '#fff', '#a94f1e' if on else '#0b1220', O if on else '#c9d6ea', 17, 38); xx += w + 10
f1 += wave(24, 164, 228, 22, True, '#5d8fdc', 1.2, 'apw7') + ''.join(f'<path d="M{24 + 57 * k},134 v60" stroke="#8fa3c2" stroke-width="1.4" stroke-dasharray="4 4"/>' for k in range(5))
def frow(y, t, s, v, pct):
    return (tx(338, y, t, '#0b1220', 'start', 16.5, 700) + tx(338, y + 21, s, '#6b7891', 'start', 13.5, 500) + f'<rect x="490" y="{y - 7}" width="130" height="14" rx="7" fill="#dde7f5"/><rect x="490" y="{y - 7}" width="{130 * v:.0f}" height="14" rx="7" fill="{O}"/>'
            + tx(632, y + 5, pct, '#0b1220', 'start', 15, 700))
f2 = frow(100, '소리의 느낌', '욕할 때 나는 소리인가', .7, '비중 70%') + frow(160, '발음', '욕설 낱말과 같은가', .3, '비중 30%') + tx(338, 216, '합친 점수가 기준을 넘으면 욕설', B, 'start', 15.5, 700)
f3 = (tx(778, 104, '욕설', '#0b1220', 'start', 16.5, 700) + chip(826, 82, 56, '무슨', '#fff', '#0b1220', '#c9d6ea') + '<rect x="888" y="82" width="76" height="34" rx="9" fill="#0b1220"/>' + icon('mute', 915, 88, 22, '#fff') + chip(970, 82, 56, '예요', '#fff', '#0b1220', '#c9d6ea')
      + tx(826, 138, '그 부분만 소리를 끔', '#42506a', 'start', 14.5, 500)
      + tx(778, 188, '협박', '#0b1220', 'start', 16.5, 700) + chip(826, 166, 80, '찾아가서', '#fff', '#0b1220', '#c9d6ea') + chip(912, 166, 96, '죽여버려야', '#fbe3d3', '#a94f1e', O) + icon('bell', 1024, 171, 24, '#c0622b') + tx(1054, 188, '알림', '#c0622b', 'start', 15, 700)
      + tx(826, 222, '소리는 그대로, 관리자에게 알림', '#42506a', 'start', 14.5, 500))
a24 = apage('욕설·협박 필터', '욕설은 소리를 끄고, 협박은 관리자에게 알리는 모델', '0.24초마다 소리의 느낌과 발음을 함께 확인해 욕설은 묵음, 협박은 관리자 알림',
    stepc(0, 276, 1, '0.24초씩 듣는다', .2, f1, '말이 끝나기를 기다리지 않고', '들어오는 대로 확인') + arw('M280,148 H312', 'b', False, .3) + stepc(316, 400, 2, '두 가지로 확인한다', .4, f2, '소리와 발음을 두 모델이 따로 보고 점수를 합침')
    + arw('M720,148 H752', 'b', False, .5) + stepc(756, 380, 3, '다르게 처리한다', .6, f3, '협박은 증거가 되므로 지우지 않음')
    + stat(0, '39.8%', '실제 통화 욕설을 묵음', '119 신고·상담 전화 녹음 기준', .8) + stat(394, '89%', '협박 문장 35개 중 31개 감지', '협박 낱말이 들어간 시험 문장 기준', .8)
    + stat(788, '시간당 2회', '평범한 말을 잘못 끈 횟수', '문장 낭독 기준. 동물을 뜻하는 ‘새끼’는 17% 잘못 묵음', .8))
# 25 잡음 제거, 자막
n1 = (wave(24, 132, 150, 34, True, '#8a94a6', .7, 'apw8', 2.2) + tx(99, 194, '섞인 소리', '#42506a', 'middle', 14.5) + '<path d="M186,132 h26 m-7,-6 l7,6 l-7,6" fill="none" stroke="#5d8fdc" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
      + chip(222, 104, 104, '나누기', B, '#fff', 'none', 16, 56) + '<path d="M334,122 h30 m-7,-6 l7,6 l-7,6" fill="none" stroke="#5d8fdc" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
      + wave(376, 108, 150, 18, False, B, 2.2, 'apw9') + tx(451, 146, '말소리만 들려줌', B, 'middle', 14.5, 700)
      + '<path d="M334,146 q16,0 16,20 v4 q0,14 14,14" fill="none" stroke="#aab6c9" stroke-width="2" stroke-dasharray="4 4"/><path d="M357,178 l7,6 l-7,6" fill="none" stroke="#aab6c9" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>' + '<g opacity=".45">' + wave(376, 184, 150, 8, True, '#8a94a6', .7, 'apw10', 1.8) + '</g>' + tx(451, 214, '잡음은 줄임', '#6b7891', 'middle', 14.5))
s1 = (wave(612, 124, 92, 18, False, '#5d8fdc', 1.4, 'apw11') + '<path d="M704,124 h48" stroke="#aab6c9" stroke-width="2.6" stroke-linecap="round"/>' + tx(658, 176, '말하는 중', '#42506a', 'middle', 14.5) + tx(730, 98, '0.72초', '#c0622b', 'middle', 13.5, 700) + tx(732, 176, '조용', '#c0622b', 'middle', 14.5, 700)
      + '<path d="M762,124 h22 m-7,-6 l7,6 l-7,6" fill="none" stroke="#5d8fdc" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' + '<rect x="794" y="92" width="116" height="64" rx="10" fill="#255fbf"/>' + tx(852, 120, 'Whisper', '#fff', 'middle', 16, 700) + tx(852, 141, '팀이 다시 학습', '#dce8fb', 'middle', 13, 500)
      + '<path d="M918,124 h22 m-7,-6 l7,6 l-7,6" fill="none" stroke="#5d8fdc" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' + '<rect x="950" y="84" width="164" height="80" rx="12" fill="#0b1220"/>' + tx(966, 118, '주문한 물건이', '#fff', 'start', 16) + tx(966, 143, '아직 안 왔어요', '#fff', 'start', 16)
      + tx(612, 220, '욕설도 들린 그대로 적고 빨간 줄로 표시', B, 'start', 15.5, 700))
sc = lambda x, w, t, d, body, cap: stepc(x, w, '', t, d, body, cap).replace(f'<circle cx="{x + 34}" cy="36" r="13" fill="#255fbf"/>', '').replace(f'<text x="{x + 56}" y="43"', f'<text x="{x + 24}" y="43"')
a25 = apage('잡음 제거, 자막', '상담원이 잘 듣고, 놓친 말은 글로 확인하도록 돕는 모델', '잡음 제거는 말소리만 남기고, 자막은 말이 끝날 때마다 받아 적음',
    sc(0, 550, '잡음 제거', .2, n1, '통화 중 상담원이 직접 켜고 끔') + sc(588, 548, '자막', .4, s1, '말이 끝나고 약 1초 뒤 표시, 자막은 저장하지 않음')
    + stat(0, '+6dB', '말소리가 약 4배 또렷', '실제 소음 96개로 시험', .6) + stat(290, '16ms', '잡음 제거로 늦어지는 시간', '', .6)
    + stat(588, '85.1%', '욕설을 들린 그대로 적음', '다시 학습하기 전 53.5%', .8) + stat(872, '20.1%', '119 전화에서 잘못 적은 글자', '다시 학습하기 전 28.8%', .8))
# 12/22 요청: 최현서 발표본과 합침 (2쪽 통화 듣기, 21쪽 쿠션 켜고 끄기, 22쪽 마무리, 발표자 노트)
import json
MG = json.load(open(D + 'merge.json', encoding='utf-8'))
MG['notes'][2] = MG['notes'][2].replace('저 최현서가', '최현서가')
# 12/22 요청: 2쪽 출처 줄·끝 문장, 21쪽 설명 줄, 22쪽 '방금 보신 것' 뺌
def cut(k, pat):
    MG[k], n = re.subn(pat, '', MG[k], flags=re.S); assert n == 1, (k, pat, n)
cut('p2', r'<div class="src2">재연 통화:.*?</div>')
cut('p2', r'<p>전화를 받는 쪽은 결국 귀로 다 듣습니다\..*?</p>')
cut('p21', r'<div class="disc">재연 통화 녹음\..*?</div>')
cut('p22', r'<div class="l1 pop"[^>]*>방금 보신 것</div>')
_o, _n = '같은 고함, 같은 욕설.<br>상담원의 귀에는 <em>다르게</em> 닿습니다.', '한번 들은 말은 지울 수 없습니다.<br>그래서 <em>듣기 전에</em> 덜어 내 드리고 싶습니다.'
assert MG['p22'].count(_o) == 1; MG['p22'] = MG['p22'].replace(_o, _n)
_o = '같은 고함, 같은 욕설인데, 상담원의 귀에는 다르게 닿습니다.'
assert MG['notes'][21].count(_o) == 1; MG['notes'][21] = MG['notes'][21].replace(_o, '한번 들은 말은 지울 수 없습니다. 그래서 듣기 전에 덜어 내 드리고 싶습니다.')
# 31 RVC 변환: 21쪽을 그대로 쓰고 켰을 때 소리·파형·글만 RVC 것으로 (소리 = v2_분노부터계속.wav 75.5초부터, 21쪽과 같은 구간)
p_rvc = MG['p21']
for _a, _b in ((r'\{\{AUDIO:call_cushion\}\}', '{{AUDIO:call_rvc}}'),
               (r',Q=\[.*?\]', lambda m: ',Q=' + open(D + 'rvc_bars.json').read()),
               (r'그 사내 통화에도 쿠션이 있었다면', '같은 통화를 RVC로 바꾸면'), (r'<span>쿠션</span>', '<span>RVC</span>'),
               (r'<b>쿠션을 켜고 끄며</b>', '<b>RVC를 켜고 끄며</b>'), (r" <span class='alert'>.*?</span>", ''),
               (r'지금: 쿠션을 거친 소리 \(.*?\)', '지금: RVC를 거친 소리 (목소리만 바뀌고 화난 말투는 남음 · 욕설 묵음)')):
    p_rvc, _n = re.subn(_a, _b, p_rvc); assert _n == 1, (_a, _n)
order = [old(1), MG['p2'], p_team, p_sched, toc, old(3), old(4), old(5).replace('<h3>일본 SoftVoice</h3>', '<h3>일본 소프트뱅크</h3>'), old(6), old(9), old(10), old(12).replace('img_1215/agent_', 'img_1224/agent_'), old(13).replace('img_1215/admin.jpg', 'img_1224/admin.jpg').replace('위험 단계와 10분 폭언 노출 순 정렬', '위험 단계와 1시간 폭언 노출 순 정렬'),
         p_arch, old(14), p_db, p_mdl, p_perf, p_eff, p_lim, MG['p21'], MG['p22'], old(19), apx, a22, a23, a24, a25, old(26), p_data, p_rvc, p_sv]
_o = '듣기 전에 보호하고, 신고하지 않아도 자동으로 알리고, 법적 의무 대응을 돕습니다.'
assert MG['notes'][18].count(_o) == 1; MG['notes'][18] = MG['notes'][18].replace(_o, '상담원은 폭언을 듣기 전에 보호받고, 관리자는 휴식이 필요한 상담원을 바로 확인하고, 회사는 법적 의무에 대응할 수 있습니다.')
_o = '감정 소모가 줄면 퇴사도 줄어듭니다.'
assert MG['notes'][18].count(_o) == 1; MG['notes'][18] = MG['notes'][18].replace(_o, '이 세 가지가 모이면 상담원 이직이 줄어들 것으로 기대합니다.')
MG['notes'][29:29] = ['', 'RVC는 목소리만 다른 사람으로 바꾸는 방식이라 발음은 또렷하지만 화난 말투가 남습니다. 그래서 쿠션은 먼저 차분하게 바꾸는 모델을 거칩니다.']
N = len(order); assert N == 32   # 12/22 보조 기능(옛 11쪽) 뺌: 상황별 음성 처리와 겹침
order = [re.sub(r'(class="pg tnum">)[^<]*(<)', lambda m, k=k: f'{m[1]}{k:02d} / {N}{m[2]}', x) for k, x in enumerate(order, 1)]
order = [re.sub(r' data-note="[^"]*"', '', x) for x in order]
order = [x.replace('<section ', f'<section data-note="{n}" ', 1) for x, n in zip(order, MG['notes'], strict=True)]
out = s[:M[0].start()] + '\n'.join(order) + s[M[-1].end():]

css = '''
/* 최종 발표 새 페이지 */
.tm24 .g24{position:absolute;left:72px;right:72px;top:164px;display:grid;grid-template-columns:repeat(4,266px);gap:24px}
.tm24 .fg24{width:266px;height:330px;border-radius:20px;overflow:hidden;background:#d6e4f8}
.tm24 .fg24 img,.tm24 .fg24 svg{display:block;width:266px;height:330px}
.tm24 .nm24{display:flex;align-items:center;gap:10px;margin-top:18px}.tm24 .nm24 b{font-size:28px;line-height:1.2;font-weight:600;letter-spacing:-.03em}
.tm24 ul{list-style:none;margin:8px 0 0;padding:0}.tm24 li{font-size:18px;line-height:1.45;font-weight:500;color:var(--ink2)}
.sc24 .tl24{position:absolute;left:112px;right:112px;top:214px;height:90px}
.sc24 .ln24{position:absolute;left:0;right:0;top:40px;height:6px;border-radius:6px;background:#e4ecf8;overflow:hidden}
.sc24 .ln24 u{display:block;height:100%;width:0;background:var(--t8);border-radius:6px}.sc24.in .ln24 u{width:100%;transition:width 1.6s cubic-bezier(.4,0,.2,1) .3s}
.sc24 .mk24{position:absolute;top:0;width:0;display:grid;justify-items:center}
.sc24 .mk24 span{position:absolute;top:0;left:0;transform:translateX(-50%);font-size:15px;font-weight:600;color:var(--gray);white-space:nowrap}
.sc24 .mk24 i{position:absolute;top:35px;left:0;width:16px;height:16px;margin-left:-8px;border-radius:50%;background:#fff;border:3px solid var(--t8)}
.sc24 .st24 i{top:31px;width:24px;height:24px;margin-left:-12px;background:#f08a4b;border-color:#fff;box-shadow:0 0 0 2px #f08a4b}
.sc24 .mk24 b span{position:static;transform:none;color:inherit;font-size:inherit}.sc24 .st24 i{opacity:0}.sc24 .st24 i{transform:scale(.2)}.sc24.in .st24 i{opacity:1;transform:none;transition:opacity .2s ease var(--md),transform .5s cubic-bezier(.3,1.6,.5,1) var(--md)}@media (prefers-reduced-motion:reduce){.sc24 .st24 i{opacity:1;transform:none}}
.sc24 .mk24 b{position:absolute;top:66px;left:0;transform:translateX(-50%);font-size:16px;font-weight:600;color:#d0662c;white-space:nowrap}
.sc24 .ws24{position:absolute;left:72px;right:72px;top:340px;display:grid;grid-template-columns:repeat(4,1fr);gap:20px}
.sc24 .w24{border-top:2px solid var(--t8);padding-top:16px}.sc24 .wh24{display:flex;justify-content:space-between;align-items:baseline}
.sc24 .wh24 b{font-size:18px;font-weight:600;color:var(--t8)}.sc24 .wh24 span{font-size:14px;color:var(--gray)}
.sc24 .w24 h3{font-size:24px;font-weight:600;letter-spacing:-.02em;margin:8px 0 14px!important}
.sc24 .w24 ul{list-style:none;margin:0;padding:0}.sc24 .w24 li{position:relative;padding:6px 0 6px 30px;font-size:16px;line-height:1.45;color:var(--ink2)}
.sc24 .w24 li::before{content:"✓";position:absolute;left:0;top:6px;width:21px;height:21px;border-radius:50%;background:var(--lime);color:var(--limeink);font-size:12px;font-weight:700;display:grid;place-items:center}
.toc24 .body{grid-template-columns:repeat(5,1fr)!important;gap:20px!important}.toc24 .tc:nth-child(1) .nd{background:#f08a4b!important}.toc24 .tc:nth-child(2) .nd{background:#c9849a!important}.toc24 .tc:nth-child(3) .nd{background:#7c86d2!important}.toc24 .tc:nth-child(4) .nd{background:#255fbf!important}.toc24 h3{font-size:30px!important}
.ar24 .av24{position:absolute;left:72px;top:170px}.ar24 svg{display:block}.ar24 svg text{font-family:inherit}
.ar24 .st24{opacity:0}.ar24.in .st24{opacity:1;transition:opacity .45s ease var(--bd)}
.pf24 .pv24{position:absolute;left:72px;top:172px}.pf24 .pv24 svg{display:block}.pf24 .pv24 text{font-family:inherit}.pf24 .gw{transform:scaleX(0);transform-box:fill-box;transform-origin:left center}.pf24.in .gw{transform:none}.pf24 .dt{opacity:0}.pf24 .fl24{stroke-dasharray:.1 18;opacity:0}.pf24.in .fl24{opacity:.9;transition:opacity .4s 1.2s;animation:fl24 1.1s linear infinite}.pf24.in .dt{opacity:1}@media (prefers-reduced-motion:reduce){.pf24 .gw{transform:none}.pf24 .dt{opacity:1}}
.ef24 .r24{top:178px;height:auto;padding:28px 30px 24px}.ef24 .r24 .k{display:block;font-size:14.5px;color:#cfe0fb;margin-bottom:14px}.ef24 .r24 .rr,.ef24 .r24 .rt{display:flex;justify-content:space-between;align-items:baseline;gap:12px}.ef24 .r24 .rr{padding:9px 0;font-size:16px;color:#e6eefc}.ef24 .r24 .rr b{font-size:22px;font-weight:600;color:#fff}.ef24 .r24 .rt{margin-top:8px;padding-top:14px;border-top:1.5px solid rgba(255,255,255,.35);font-size:17px;font-weight:600}.ef24 .r24 .rt b{font-size:38px;font-weight:700;letter-spacing:-.02em;color:#fff}.ef24 .r24 .be{margin-top:18px;padding:12px 16px;border-radius:12px;background:rgba(255,255,255,.14);font-size:15px;color:#fff}.ef24 .r24 .be b{color:#ffd7bd;font-weight:700}
.ef25 .ev25{position:absolute;left:72px;top:170px}.ef25 .ev25 svg{display:block}.ef25 .ev25 text{font-family:inherit}.ef25 .fl24{stroke-dasharray:.1 18;opacity:0}.ef25.in .fl24{opacity:.9;transition:opacity .4s 1s;animation:fl24 1.1s linear infinite}@media (prefers-reduced-motion:reduce){.ef25 .fl24{display:none}}
.ar24 .st24{transform:translateY(8px)}.ar24.in .st24{transform:none;transition:opacity .5s ease var(--bd),transform .5s ease var(--bd)!important}.ar24.in .sa24{transition:opacity .25s ease var(--bd)!important}.lay24{position:absolute;left:0;top:0;opacity:0;transform:translateY(8px);}.slide.in .lay24{opacity:1;transform:none;transition:opacity .5s ease var(--bd),transform .5s ease var(--bd)}@media (prefers-reduced-motion:reduce){.lay24{opacity:1;transform:none}}.av24,.mv24,.pv24,.ev25{position:absolute}.dt24{position:absolute;left:0;top:0;pointer-events:none;will-change:transform;opacity:0}.in .dt24{opacity:1}.sk24{stroke-dashoffset:var(--a);opacity:.95}.in .sk24{animation:sk24 var(--dur) cubic-bezier(.45,0,.55,1) var(--dl) infinite}@keyframes sk24{0%{stroke-dashoffset:var(--a)}80%,100%{stroke-dashoffset:-1}}@media (prefers-reduced-motion:reduce){.dt24{display:none}}@media (prefers-reduced-motion:reduce){.ar24 .st24{transform:none}}
.ar24 .sa24{opacity:0}.ar24.in .sa24{opacity:1;transition:opacity .45s ease var(--bd)}
.md24 .mv24{position:absolute;left:72px;top:188px}.md24 .fl24{stroke-dasharray:.1 18;opacity:0}.md24.in .fl24{opacity:.9;transition:opacity .4s 1.3s;animation:fl24 1.1s linear infinite}@keyframes fl24{to{stroke-dashoffset:-18.1}}@media (prefers-reduced-motion:reduce){.md24 .fl24{animation:none!important;display:none}}.md24 .mv24 svg{display:block}.md24 .mv24 svg text{font-family:inherit}
.db24 .lg24{position:absolute;left:72px;right:72px;top:150px;display:flex;align-items:center;gap:18px;font-size:14px;color:var(--ink2)}
.db24 .lg24>span:first-child{font-weight:600;color:var(--t8);font-size:15px}.db24 .lg24 i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.db24 .lg24 span:last-child i{display:none}.db24 .lg24 i[style*="9aa6ba"]{background:#fff!important;border:1.5px dashed #9aa6ba}
.db24 .nt24{margin-left:auto;color:var(--gray);font-size:13px}
.sv25 .vb25{position:absolute;left:calc(50% - 440px);top:160px;width:880px;height:495px;border-radius:16px;overflow:hidden;background:#0d1626;box-shadow:0 18px 40px -18px rgba(20,40,80,.35)}.sv25 .vb25 video{display:block;width:100%;height:100%;object-fit:contain;background:#0d1626}.sv25 .nf25{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;color:#e8eef7;text-align:center;padding:24px}.sv25 .nf25[hidden],.sv25 .vb25 video[hidden]{display:none}.sv25 .nf25 b{font-size:20px}.sv25 .nf25 span{font-size:14px;color:#a9b6c9}.sv25 .nf25 a{color:#8cc8ff;font-size:15px}
.db24 .sp25{margin-left:auto;display:flex;align-items:baseline;gap:10px;margin-top:-14px;padding:8px 16px;border-radius:12px;background:var(--sky0);color:var(--ink2);font-size:14px}.db24 .sp25 b{font-weight:600;color:var(--t8)}.db24 .sp25 s{text-decoration:none;color:var(--gray);font-size:17px}.db24 .sp25 em{font-style:normal;color:var(--t4)}.db24 .sp25 strong{font-size:22px;font-weight:700;color:var(--t8);letter-spacing:-.01em}.db24 .sp25 small{font-size:12.5px;color:var(--gray);margin-left:4px}
.db24 .ev24{position:absolute;left:72px;top:176px}.db24 .ev24 svg{display:block}.db24 .ev24 svg text{font-family:inherit}
.pf24 .pg24{position:absolute;left:72px;right:72px;top:178px;display:grid;grid-template-columns:repeat(3,1fr);gap:22px 26px}
.pf24 .pt24{border-top:2px solid var(--t8);padding-top:14px;min-height:196px}
.pf24 .pt24>span{font-size:17px;font-weight:600;color:var(--ink2)}
.pf24 .pt24 .big{display:block;margin-top:12px;color:var(--t8);font-weight:600;font-size:50px}.pf24 .pt24 .big small{font-size:22px;margin-left:4px;letter-spacing:-.01em}
.pf24 .pt24 p{font-size:16px;color:var(--ink);margin:12px 0 0!important}.pf24 .pt24 em{display:block;font-style:normal;font-size:14px;color:var(--gray);margin-top:4px}
.ef24 .bc24{position:absolute;left:72px;top:186px;width:540px;display:grid;gap:18px}
.ef24 .b24{background:#fff;border:1px solid var(--line);border-left:4px solid var(--t8);border-radius:16px;padding:18px 24px;box-shadow:var(--sh)}
.ef24 .b24 h3{font-size:21px;font-weight:600}.ef24 .b24 p{font-size:16px;line-height:1.5;color:var(--ink2);margin-top:6px!important;word-break:keep-all}
.ef24 .bj24{position:absolute;left:622px;top:186px;width:120px;height:330px}.ef24 .bj24 svg{width:120px;height:330px}
.ef24 .bj24 span{position:absolute;left:50%;top:153px;transform:translateX(-50%);background:#fff;border:1.5px solid #98b8e8;border-radius:999px;padding:2px 10px;white-space:nowrap;font-size:14px;font-weight:600;color:var(--t6)}
.ef24 .roi24{position:absolute;left:752px;right:72px;top:206px;height:290px;box-sizing:border-box;background:linear-gradient(160deg,#2052a6 0%,#255fbf 100%);color:#fff;border-radius:22px;padding:30px 32px;box-shadow:0 18px 40px rgba(20,60,140,.25)}
.ef24 .roi24 .k{color:#cfe0fb;font-size:15px}.ef24 .roi24 h3{font-size:31px;font-weight:600;line-height:1.3;letter-spacing:-.025em;margin-top:14px!important}
.ef24 .roi24 p{font-size:21px;font-weight:600;color:#ffd7bd;margin-top:12px!important}.ef24 .roi24 em{display:block;font-style:normal;font-size:14.5px;color:#cfe0fb;margin-top:26px;border-top:1px solid rgba(255,255,255,.25);padding-top:14px}
.lm24 .lh24{position:absolute;left:72px;right:72px;top:186px;display:grid;grid-template-columns:60px 1fr 60px 1fr;font-size:15px;font-weight:600;color:var(--gray)}
.lm24 .lh24 span:first-child{grid-column:2}.lm24 .lh24 span:last-child{grid-column:4}
.lm24 .lr24{position:absolute;left:72px;right:72px;display:grid;grid-template-columns:60px 1fr;align-items:center;border-top:1px solid #c3cfe3;height:104px}
.lm24 .lr24 b{width:38px;height:38px;border-radius:50%;background:var(--sky1);color:var(--t8);display:grid;place-items:center;font-size:17px;font-weight:600}
.lm24 .lr24 h3{font-size:24px;font-weight:600;letter-spacing:-.02em}.lm24 .lr24 em{font-style:normal;font-size:24px;color:var(--t4);text-align:center}
.lm24 .lr24 p{font-size:21px;color:var(--t8);font-weight:500}
.ev25 svg{overflow:visible}
.dt30 .tb30{position:absolute;left:72px;right:72px;top:162px}
.dt30 .th30,.dt30 .tr30{display:grid;grid-template-columns:190px 1fr 380px;column-gap:36px}
.dt30 .th30{padding-bottom:12px;border-bottom:2px solid var(--t8);font-size:16px;font-weight:600;color:var(--t8)}
.dt30 .tr30{align-items:center;height:88px;border-bottom:1px solid #d5deec}
.dt30 .tr30 h3{font-size:21px;font-weight:600;letter-spacing:-.02em;color:#0b1220;margin:0!important}
.dt30 .tr30 p{font-size:17px;font-weight:500;line-height:1.4;color:#42506a;margin:0!important;word-break:keep-all}
.dt30 .tr30 b{display:block;margin-top:3px;font-size:18px;font-weight:700;color:var(--t8)}
.lm24 .lg25{position:absolute;left:72px;right:72px;top:232px;display:grid;grid-template-columns:repeat(3,1fr);gap:28px}.lm24 .lc25{background:#fff;border:1.5px solid #c9d6ea;border-radius:18px;padding:32px 30px 36px;box-sizing:border-box}.lm24 .li25{display:flex;align-items:center;justify-content:space-between;margin-bottom:28px}.lm24 .li25 b{font-size:15px;font-weight:600;color:var(--gray)}.lm24 .lc25 h3{font-size:26px;font-weight:700;letter-spacing:-.02em;line-height:1.35;color:#0b1220;margin:0 0 14px}.lm24 .lc25 p{word-break:keep-all;font-size:18px;font-weight:500;line-height:1.6;color:#42506a;margin:0}
'''
k = out.rindex('</style>', 0, out.index('<section')); out = out[:k] + css + out[k:]
# 새 페이지용: 페이지에 들어올 때 (1) SVG 속 숫자 올라가기 (2) SVG 반복 애니메이션을 처음부터 재생, 나가면 멈춤
NEWJS = """<script>{
const S=[...document.querySelectorAll('.slide')];
function cu(sl){sl.querySelectorAll('[data-cu]').forEach(el=>{const t=el.firstChild;if(!t||t.nodeType!==3)return;
 if(!el.dataset.v)el.dataset.v=t.textContent;const m=el.dataset.v.match(/^([+]?)([\\d,]+)(.*)$/);if(!m)return;
 const n=+m[2].replace(/,/g,''),run=(el._r=(el._r||0)+1),t0=performance.now(),dur=+(el.dataset.dur||1100),d=el.dataset.cd?+el.dataset.cd*1000:+(el.closest('[style*="--bd"]')?.style.getPropertyValue('--bd')||'0').replace('s','')*1000;
 t.textContent=m[1]+'0'+m[3];
 setTimeout(()=>{(function st(){if(el._r!==run)return;const p=Math.min((performance.now()-t0-d)/dur,1),e=1-Math.pow(1-Math.max(p,0),3);
  t.textContent=m[1]+Math.round(n*e).toLocaleString('en-US')+m[3];if(p<1)requestAnimationFrame(st);else t.textContent=el.dataset.v;})()},0);});}
function grow(sl){const t0=performance.now(),run=(sl._g=(sl._g||0)+1);const G=[...sl.querySelectorAll('.gw,.dt')].map(e=>({e,w:e.classList.contains('gw'),d:parseFloat(getComputedStyle(e).getPropertyValue('--gd'))*1000||0}));if(!G.length)return;G.forEach(o=>{o.p=o.e.dataset.draw?o.e.querySelector('polyline,path'):null;if(o.p){o.e.style.transform='none';o.p.style.strokeDashoffset='1';}else if(o.w)o.e.style.transform='scaleX(0)';else o.e.style.opacity='0';});(function st(){if(sl._g!==run)return;const n=performance.now()-t0;let more=false;G.forEach(o=>{const p=Math.min(Math.max((n-o.d)/(o.w?1100:250),0),1);if(p<1)more=true;const q=1-Math.pow(1-p,3);if(o.p)o.p.style.strokeDashoffset=(1-q).toFixed(4);else if(o.w)o.e.style.transform='scaleX('+q.toFixed(4)+')';else o.e.style.opacity=p.toFixed(3);});if(more)requestAnimationFrame(st);})();}
function smil(sl,on){sl.querySelectorAll('svg').forEach(v=>{if(!v.querySelector('animate,animateTransform'))return;
 clearTimeout(v._t);if(on){v.setCurrentTime(0);if(v.classList.contains('dt24')){v.pauseAnimations();v._t=setTimeout(()=>v.unpauseAnimations(),1400);}else v.unpauseAnimations();}else v.pauseAnimations();});}
S.forEach(sl=>{if(!sl.querySelector('[data-cu],svg animate,svg animateTransform,.gw,.dt'))return;smil(sl,false);let was=false;
 new MutationObserver(()=>{const now=sl.classList.contains('in');if(now&&!was){cu(sl);grow(sl);smil(sl,true);}if(!now&&was)smil(sl,false);was=now;}).observe(sl,{attributes:true,attributeFilter:['class']});
 if(sl.classList.contains('in')){was=true;cu(sl);grow(sl);smil(sl,true);}});
addEventListener('beforeprint',()=>document.querySelectorAll('[data-cu]').forEach(el=>{if(el.dataset.v)el.firstChild.textContent=el.dataset.v}));
}</script>"""
assert out.count('</body>') == 1
out = out.replace('</body>', NEWJS + '</body>')
# 12/22: 발표장이 폐쇄망이라 글꼴을 인터넷(CDN)에서 받지 않고 파일 안에 넣음 (Pretendard, OFL-1.1)
import base64 as _b64
_FONT = D + 'PretendardVariable.woff2'
_link = '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/pretendard@1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css">'
assert out.count(_link) == 1
out = out.replace(_link, '<style>@font-face{font-family:"Pretendard Variable";font-weight:45 920;font-style:normal;font-display:block;'
                  'src:url(data:font/woff2;base64,' + _b64.b64encode(open(_FONT, 'rb').read()).decode() + ') format("woff2-variations")}</style>')
assert out.count('F 전체 화면</div>') == 1 and out.count('</body>') == 1
out = out.replace('F 전체 화면</div>', 'F 전체 화면 · N 발표자 노트</div>').replace('</body>', MG['nd'] + '</body>')
i = out.rindex('</style>'); out = out[:i] + '\n/* 합친 페이지 */\n' + MG['css'] + '\n.xl3.done .play{opacity:0!important;transition:opacity .3s}\n@media print{.notes{display:none!important}}\n' + out[i:]
open(D + 'deck.html', 'w', encoding='utf-8').write(out)
print('slides', N, len(out))
