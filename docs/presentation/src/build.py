"""최종 발표 HTML 만들기: deck.py로 페이지를 만들고 그림·글꼴·영상·녹음을 파일 하나에 넣는다.

    python docs/presentation/src/build.py                      # media/에 있는 것만 넣음 → 쿠션_최종발표_발표용.html (Git 제외)
    python docs/presentation/src/build.py --no-media           # 녹음·영상 없이 → 쿠션_최종발표.html (저장소에 올리는 것)

media/ (Git 제외): demo.mp4, softvoice_anger.mp4, call_open.mp3, call_raw.mp3, call_cushion.mp3, call_rvc.mp3
"""
import base64
import os
import re
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.dirname(HERE)
NO_MEDIA = "--no-media" in sys.argv


def b64(path):
    return base64.b64encode(open(path, "rb").read()).decode()


def media(name):
    path = os.path.join(OUT, "media", name)
    return None if NO_MEDIA or not os.path.exists(path) else b64(path)


runpy.run_path(os.path.join(HERE, "deck.py"))
s = open(os.path.join(HERE, "deck.html"), encoding="utf-8").read()
s = re.sub(r'(src|poster)="(img_12(?:15|24)/[^"]+\.(jpg|png))"',
           lambda m: f'{m[1]}="data:image/{"jpeg" if m[3] == "jpg" else "png"};base64,{b64(os.path.join(HERE, m[2]))}"', s)

demo = media("demo.mp4")
if demo:
    assert s.count('src="demo.mp4"') == 1
    s = s.replace(' src="demo.mp4"', "")
    i = s.index("</video>", s.index('<video id="demo"')) + 8
    s = s[:i] + '<script id="demo64" type="text/plain">' + demo + "</script><script>{const t=document.getElementById('demo64'),r=atob(t.textContent),u=new Uint8Array(r.length);for(let i=0;i<r.length;i++)u[i]=r.charCodeAt(i);t.remove();document.getElementById('demo').src=URL.createObjectURL(new Blob([u],{type:'video/mp4'}))}</script>" + s[i:]

soft = media("softvoice_anger.mp4")
if soft:
    assert s.count("v.src=v.dataset.file") == 1
    s = s.replace("v.src=v.dataset.file", "{const t=document.getElementById('sv64'),r=atob(t.textContent),u=new Uint8Array(r.length);for(let i=0;i<r.length;i++)u[i]=r.charCodeAt(i);t.remove();v.src=URL.createObjectURL(new Blob([u],{type:'video/mp4'}))}")
    j = s.index('<video id="sv25"')
    s = s[:j] + '<script id="sv64" type="text/plain">' + soft + "</script>" + s[j:]


def audio(m):
    a = media(m[1] + ".mp3")
    return "data:audio/mpeg;base64," + a if a else ""


s, n = re.subn(r"\{\{AUDIO:(\w+)\}\}", audio, s)
assert n == 5
if not media("call_open.mp3"):        # 녹음이 없으면 재생 버튼 대신 안내
    s = s.replace("</body>", """<script>document.querySelectorAll('.xl3 .play').forEach(b=>{b.disabled=true;b.style.pointerEvents='none';b.querySelector('span').textContent='통화 녹음은 저장소에 없음'})</script></body>""")

name = "쿠션_최종발표.html" if NO_MEDIA else "쿠션_최종발표_발표용.html"
open(os.path.join(OUT, name), "w", encoding="utf-8").write(s)
print(name, f"{len(s.encode()) / 2**20:.1f}MiB")
