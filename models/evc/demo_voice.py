"""쿠션 데모 (목표 목소리 방식): 화난 목소리 → 미리 등록한 조원의 차분한 목소리 (0.24초 조각 단위 실시간 처리).

소프트뱅크 SoftVoice와 같은 구성: 음성 패턴(목표 목소리) 고르기 + 세기 슬라이더.
처리: 0.24초 조각마다 WavLM(최근 CTX_SEC초, 기본 3) → 변환 모델로 차분한 쪽으로 '세기'만큼 옮김
      → (평균 맞추기) 지금까지 입력 특징의 평균을 목표 목소리 평균으로 옮김 → 목표 목소리 녹음에서 가장 비슷한
      실제 조각 K개의 평균으로 바꿔 넣기(kNN-VC 매칭) → 보코더. 보코더가 실제 사람 소리 특징만 받아서 기계음이 적다.
12/8 김정찬 녹음 → 최현서 목소리 청취: 세기 0에서 화난(높은) 입력이 평소보다 높은 목소리로 나옴(154Hz 입력 → 143Hz, 현서 평소 123Hz)
      → 평균 맞추기로 122Hz. 문맥 1초는 떨리고 발음 오류가 커서(차희성 11.5%) 3초로(7.6%, 문장 통째 2.8%). CPU 조각 ≈290ms(실시간 아님), GPU는 여유.
      평균 시작값(남성 화자 평균에서 출발해 2초 분량이 쌓이면 절반 반영)은 수치 차이는 없었으나 청취상 가장 덜 떨림(문맥 3초와 함께).
목표 목소리: data/team_rec/<이름>_voice/wav16/*.wav (공통 대본 100문장, 차분하게 읽은 것). 처음 실행 때 특징을 뽑아 pool.pt로 저장.
12/8 시험(문장 통째 처리, K=4): 처음 듣는 사람(방현수·차희성·ETRI 5명) → 발음 오류 5~17%, 분노 확률 크게 감소, 조원 청취: 기계음·지지직 없음.

공통 부분(모델, 예시 문장, 분노 판별기, 오디오 읽기)은 demo_web.py에서 가져온다(그 파일은 건드리지 않음).
실행: python models/evc/demo_voice.py [포트, 기본 7861]  → 브라우저에서 http://localhost:7861
"""
import glob
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import soundfile as sf
import torch

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 7861
sys.argv = sys.argv[:1]                                   # demo_web은 불러올 때 argv[1]을 자기 포트로 읽는다
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demo_web as dw  # noqa: E402  (모델 불러오기 포함)

SR, W, CH, HOP, CTX, CV_CTX = dw.SR, dw.W, dw.CH, dw.HOP, dw.CTX, dw.CV_CTX
K = int(os.environ.get("K", 4))                           # 비슷한 조각 몇 개를 평균할지(12/8 시험은 4)
WX = int(float(os.environ.get("CTX_SEC", 3)) * SR)        # WavLM이 보는 앞쪽 문맥(샘플). CPU 실시간이 필요하면 CTX_SEC=1
N0 = 100                                                  # 평균 맞추기 시작값의 무게(프레임 = 2초)
NAMES = {"kim": "김정찬", "choi": "최현서", "bang": "방현수", "cha": "차희성", "tts_m": "TTS 남성(인준)", "tts_f": "TTS 여성(선희)"}


def load_voices():
    voices = {}
    order = list(NAMES)                                   # 패턴 순서: A 김정찬, B 최현서, C 방현수, D 차희성
    for d in sorted(glob.glob(os.path.join(dw.ROOT, "data/team_rec/*_voice")), key=lambda d: (os.path.basename(d)[:-6] not in order,
                    order.index(os.path.basename(d)[:-6]) if os.path.basename(d)[:-6] in order else 0, d)):
        key = os.path.basename(d)[:-6]
        cache = os.path.join(d, "pool.pt")
        files = sorted(glob.glob(os.path.join(d, "wav16/*.wav")))
        if not files:
            continue
        if os.path.exists(cache):
            pool = torch.load(cache)
        else:
            with torch.inference_mode():                  # 긴 파일(어투별 3~6분)은 30초씩 나눠 뽑는다: 통째로 넣으면 WavLM 메모리가 길이²로 커져 14GB를 넘는다
                pool = torch.cat([dw.knn.get_features(torch.as_tensor(w[i:i + 30 * SR])).clone()
                                  for w in (sf.read(p, dtype="float32")[0] for p in files) for i in range(0, len(w), 30 * SR)
                                  if len(w) - i >= SR // 2])
            torch.save(pool, cache)
        voices[key] = dict(name=NAMES.get(key, key), pool=pool, pool_n=torch.nn.functional.normalize(pool, dim=-1),
                           mean=pool.mean(0), min=len(pool) / 50 / 60)
        print(f"목표 목소리 {chr(64 + len(voices))} {voices[key]['name']}: {voices[key]['min']:.1f}분", flush=True)
    return voices


def load_prior():
    """평균 맞추기 시작값: 여러 남성 화자(방현수 짝 녹음 + 최현서 짝 녹음, 80개)의 WavLM 특징 평균. prior_mean.pt로 저장."""
    cache = os.path.join(dw.ROOT, "data/team_rec/prior_mean.pt")
    if os.path.exists(cache):
        return torch.load(cache)
    files = sorted(glob.glob(os.path.join(dw.ROOT, "data/team_rec/bang/wav16/*.wav"))) + \
        sorted(glob.glob(os.path.join(dw.ROOT, "data/team_rec/choi/wav16/*.wav")))
    with torch.inference_mode():
        prior = torch.cat([dw.knn.get_features(torch.as_tensor(sf.read(p, dtype="float32")[0])) for p in files]).mean(0)
    torch.save(prior, cache)
    return prior


VOICES = load_voices()
PRIOR = load_prior()


def snap(q, voice, k=K):
    """dw.snap과 같은 계산. 목표 목소리 쪽 정규화를 미리 해 둬서 조각마다 6분치(약 19,000프레임)를 다시 정규화하지 않는다."""
    s = torch.nn.functional.normalize(q, dim=-1) @ voice["pool_n"].T
    return voice["pool"][s.topk(k, dim=-1).indices].mean(1)


def convert(wav, voice, alpha, gate=False, thr=0.5, match_mean=True):
    """조각 단위 변환. 실제 통화처럼 미래 소리를 보지 않는다. (원본, 변환, 조각별 처리 시간 ms, 조각별 켜짐 정도, 분노 확률)
    gate=True면 분노가 감지된 구간만 목표 목소리로 바꾸고 나머지는 원래 소리 그대로(켜고 끌 때 서서히).
    match_mean=True면 조각 찾기 전에 '지금까지 입력의 평균'(시작값 PRIOR에서 출발)을 목표 목소리 평균으로 옮긴다."""
    W = WX
    x = np.clip(wav, -1, 1).astype(np.float32)
    pad = (-len(x)) % CH
    xp = np.concatenate([np.zeros(W, np.float32), x, np.zeros(pad, np.float32)])
    hist, vhist, out, times, ons, probs = torch.zeros(0, 1024), torch.zeros(0, 1024), [], [], [], []
    acc, nfr = torch.zeros(1024), 0
    held, XF = None, dw.XF                                # 조각 경계 틱 없애기: dw.join 참고(출력 20ms 늦음)
    on, p_s, last_hot = (0.0 if gate else 1.0), None, -1e9
    with torch.inference_mode():
        for k, e in enumerate(range(W, len(xp) + 1, CH)):
            t0 = time.perf_counter()
            if gate and k % dw.JUDGE_EVERY == 0 and e - W >= SR:
                p = dw.anger_prob(xp[max(W, e - dw.JUDGE_WIN):e])
                p_s = p if p_s is None else 0.5 * p_s + 0.5 * p
                if p_s >= thr:
                    last_hot = (e - W) / SR
            target = 1.0 if (not gate or (e - W) / SR - last_hot < dw.HOLD) else 0.0
            on += float(np.clip(target - on, -0.25, 0.25))
            f = dw.knn.get_features(torch.as_tensor(xp[e - W:e]))[-CH // HOP:]
            hist = torch.cat([hist, f])[-(CV_CTX + len(f)):]
            c = f + alpha * (dw.cv(hist[None])[0][-len(f):] - f)
            if match_mean:
                acc += c.sum(0); nfr += len(c)
                c = c - (acc + N0 * PRIOR) / (nfr + N0) + voice["mean"]
            c = snap(c, voice)
            vin = torch.cat([vhist, c])
            v, held = dw.join(dw.knn.hifigan(vin[None]).squeeze().numpy(), len(c) * HOP, held)
            vhist = vin[-CTX:]
            out.append(v if on >= 1 else (1 - on) * xp[e - len(v) - XF:e - XF] + on * v)
            times.append((time.perf_counter() - t0) * 1000); ons.append(on); probs.append(p_s)
    if held is not None:
        out.append(held * min(on, 1.0))
    return x, np.concatenate(out)[CH + XF:CH + XF + len(x)], times, ons, probs


VOICE_OPTS = "".join(f'<option value="{k}">{chr(65 + i)} · {v["name"]} ({v["min"]:.1f}분 녹음)</option>' for i, (k, v) in enumerate(VOICES.items()))
EX_OPTS = "".join(f'<option value="{i}">{e["name"]}</option>' for i, e in enumerate(dw.EXAMPLES))
JS_WAV = dw.PAGE[dw.PAGE.index("async function fileWav"):dw.PAGE.index("async function runFile")] + \
    dw.PAGE[dw.PAGE.index("function wav(p,sr)"):dw.PAGE.index("</script>")]   # 파일 풀기·wav 만들기는 기존 데모와 같은 코드
PAGE = r"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>쿠션 데모 · 목표 목소리</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:860px;margin:32px auto;padding:0 16px;color:#1f2933;background:#f7f8fa}
h1{font-size:26px;margin:0 0 4px}.sub{color:#5f6b7a;margin:0 0 24px}
.card{background:#fff;border:1px solid #e3e7ec;border-radius:12px;padding:20px;margin-bottom:16px}
h2{font-size:16px;margin:0 0 12px}.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
select{flex:1;min-width:240px;padding:8px;border-radius:8px;border:1px solid #cbd2d9}
button{padding:9px 16px;border-radius:8px;border:0;background:#2f6fed;color:#fff;font-weight:600;cursor:pointer}
button.sec{background:#e8eefc;color:#2f6fed}button.rec{background:#d64545}
input[type=range]{flex:1;min-width:200px}#aval{font-weight:700;min-width:40px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}.pair div{background:#f7f8fa;border-radius:10px;padding:14px}
.pair b{display:block;margin-bottom:8px}audio{width:100%}
.stat{display:flex;gap:24px;flex-wrap:wrap;margin:14px 0 8px}.stat div{min-width:120px}.stat span{display:block;font-size:22px;font-weight:700}
.stat small{color:#5f6b7a}#bars{display:flex;align-items:flex-end;gap:2px;height:80px;border-bottom:1px dashed #9aa5b1;position:relative}
#bars i{flex:1;background:#2f6fed;border-radius:2px 2px 0 0;min-width:3px}#bars i.over{background:#d64545}
#limit{position:absolute;left:0;right:0;border-top:2px solid #d64545;opacity:.6}
.note{color:#5f6b7a;font-size:13px;margin-top:8px}#status{color:#2f6fed;font-weight:600;min-height:20px}
</style></head><body>
<h1>쿠션 · 화난 목소리 → 차분한 목소리</h1>
<p class="sub">고객이 한 말은 그대로 두고, 목소리를 미리 등록한 차분한 목소리로 바꿉니다. 상담원에게 고함과 위압감이 전달되지 않습니다.</p>
<div class="card"><h2>1. 음성 패턴과 세기</h2>
<div class="row"><b style="min-width:80px">음성 패턴</b><select id="voice">__VOICES__</select></div>
<div class="row" style="margin-top:12px"><b style="min-width:80px">세기</b><input type="range" id="alpha" min="0" max="0.8" step="0.1" value="0" oninput="$('aval').textContent=this.value"><span id="aval">0</span></div>
<p class="note">세기 0: 원래 말투(억양·강약)를 많이 남기고 목소리만 바꿈 → 높일수록 말투도 차분해짐(대신 발음이 조금 흐려질 수 있음).</p>
<div class="row" style="margin-top:8px"><label><input type="checkbox" id="mean" checked> 평균 맞추기 (화나서 높아진 목소리를 고른 목소리의 평소 높이·특성에 맞춤)</label></div>
<div class="row" style="margin-top:4px"><label><input type="checkbox" id="gate"> 분노가 감지될 때만 변환 (아니면 늘 변환)</label></div></div>
<div class="card"><h2>2. 변환할 목소리</h2>
<div class="row"><select id="ex">__EXAMPLES__</select><button onclick="runExample()">예시 변환</button></div>
<div class="row" style="margin-top:10px"><input type="file" id="file" accept=".wav,.m4a,.mp3,audio/*"><button class="sec" onclick="runFile()">파일 변환</button>
<button class="rec" id="recBtn" onclick="toggleRec()">● 마이크 녹음</button></div>
<p class="note">예시는 학습에 쓰지 않은 화자의 실제 화난 녹음입니다. 파일은 wav·m4a·mp3, 최대 30초. 녹음은 한 번 더 누르면 멈추고 바로 변환합니다.</p>
<div id="status"></div></div>
<div class="card" id="result" style="display:none"><h2>3. 들어 보기</h2>
<div class="pair"><div><b>😠 원래 목소리</b><audio id="aIn" controls></audio></div>
<div><b>😌 쿠션을 거친 목소리</b> <small id="vname" style="color:#5f6b7a"></small><audio id="aOut" controls></audio></div></div>
<div class="stat"><div><span id="sAvg"></span><small>조각 평균 처리 시간</small></div><div><span id="sMax"></span><small>가장 느린 조각</small></div>
<div><span id="sLat"></span><small>체감 지연(조각 0.24초 + 처리)</small></div><div><span id="sRt"></span><small>실시간 처리</small></div></div>
<div id="bars"><div id="limit"></div></div>
<p class="note">막대 하나 = 0.24초 조각 하나의 처리 시간. 빨간 선(240ms)보다 낮으면 말하는 속도를 따라갑니다.</p>
<p class="note" id="gateSum"></p></div>
<script>
const $=id=>document.getElementById(id);
async function send(body,label){$('status').textContent=label+' 변환 중...';
 try{const r=await fetch('/convert',{method:'POST',body,headers:{'X-Voice':$('voice').value,'X-Alpha':$('alpha').value,'X-Gate':$('gate').checked?'1':'0','X-Mean':$('mean').checked?'1':'0'}});
  const j=await r.json();if(j.error)throw j.error;show(j);$('status').textContent='';}catch(e){$('status').textContent='오류: '+e;}}
function runExample(){send(JSON.stringify({example:+$('ex').value}),'예시');}
async function runFile(){const f=$('file').files[0];if(!f){$('status').textContent='음성 파일을 먼저 고르세요';return;}
 $('status').textContent='파일 읽는 중...';try{send(await fileWav(f),'파일');}catch(e){$('status').textContent='이 브라우저에서 열 수 없는 형식입니다: '+f.name;}}
function show(j){$('result').style.display='block';$('aIn').src='data:audio/wav;base64,'+j.in;$('aOut').src='data:audio/wav;base64,'+j.out;
 $('vname').textContent='('+j.voice+' 목소리, 세기 '+j.alpha+')';
 const t=j.times,avg=t.reduce((a,b)=>a+b,0)/t.length,mx=Math.max(240,...t);
 $('sAvg').textContent=avg.toFixed(0)+'ms';$('sMax').textContent=Math.max(...t).toFixed(0)+'ms';$('sLat').textContent=(0.24+avg/1000).toFixed(2)+'초';
 const ok=t.filter(x=>x<240).length/t.length;$('sRt').textContent=ok>=0.95?'✅ 가능':'⚠️ '+Math.round(ok*100)+'%만';
 const bars=$('bars');bars.querySelectorAll('i').forEach(e=>e.remove());$('limit').style.bottom=(240/mx*100)+'%';
 t.forEach(x=>{const i=document.createElement('i');i.style.height=(x/mx*100)+'%';if(x>=240)i.className='over';i.title=x.toFixed(0)+'ms';bars.appendChild(i);});
 $('gateSum').textContent=j.gate?'분노 감지로 변환이 켜진 구간: '+Math.round(j.on*100)+'%':'';}
let ctx,src,proc,chunks=[],stream;
async function toggleRec(){const b=$('recBtn');
 if(!proc){stream=await navigator.mediaDevices.getUserMedia({audio:true});ctx=new AudioContext();src=ctx.createMediaStreamSource(stream);
  proc=ctx.createScriptProcessor(4096,1,1);chunks=[];proc.onaudioprocess=e=>chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(proc);proc.connect(ctx.destination);b.textContent='■ 녹음 멈추고 변환';$('status').textContent='녹음 중... 화난 말투로 말해 보세요';}
 else{proc.disconnect();src.disconnect();stream.getTracks().forEach(t=>t.stop());const sr=ctx.sampleRate;ctx.close();proc=null;b.textContent='● 마이크 녹음';
  const n=chunks.reduce((a,c)=>a+c.length,0),pcm=new Float32Array(n);let o=0;chunks.forEach(c=>{pcm.set(c,o);o+=c.length;});send(wav(pcm,sr),'녹음');}}
__JSWAV__
</script></body></html>"""
HTML = PAGE.replace("__VOICES__", VOICE_OPTS).replace("__EXAMPLES__", EX_OPTS).replace("__JSWAV__", JS_WAV).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        self._send(200, HTML, "text/html; charset=utf-8")

    def do_POST(self):
        try:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            voice = VOICES[self.headers.get("X-Voice", next(iter(VOICES)))]
            alpha = float(np.clip(float(self.headers.get("X-Alpha", 0.4)), 0.0, 0.8))
            gate = self.headers.get("X-Gate", "0") == "1"
            match_mean = self.headers.get("X-Mean", "1") == "1"
            if raw[:1] == b"{":
                wav = sf.read(dw.EXAMPLES[int(json.loads(raw)["example"])]["path"], dtype="float32")[0]
            else:
                wav = dw.read_audio(raw)
            x, y, t, on, _ = convert(wav, voice, alpha, gate, match_mean=match_mean)
            print(f"{voice['name']} 세기 {alpha}: {len(x) / SR:.1f}초, 조각 {len(t)}개, 평균 {np.mean(t):.0f}ms, 최대 {np.max(t):.0f}ms", flush=True)
            body = json.dumps({"in": dw.to_b64(x), "out": dw.to_b64(y), "times": t, "voice": voice["name"], "alpha": alpha,
                               "gate": gate, "on": float(np.mean(np.array(on) > 0.05))}).encode()
            self._send(200, body, "application/json")
        except Exception as e:
            self._send(200, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), "application/json")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"준비 완료 → 브라우저에서 http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), PORT), Handler).serve_forever()
