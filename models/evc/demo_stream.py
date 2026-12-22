"""쿠션 실시간 스트리밍 데모: 마이크로 말하는 동안 0.24초 조각마다 목표 목소리로 바꿔 바로 재생한다.
말하는 도중에 음성 패턴·세기·평균 맞추기·AI 변환 켜기/끄기를 바꾸면 다음 조각부터 반영된다(소프트뱅크 SoftVoice처럼).

조각 처리는 demo_voice.convert와 같은 순서(분노 감지 제외): WavLM(최근 STREAM_CTX_SEC초) → 변환 모델(세기) → 평균 맞추기
→ 목표 목소리 조각 K개 평균 → 보코더 → 20ms 겹쳐 잇기(dw.join). 사람(세션)마다 상태를 따로 기억한다.
CPU에서는 문맥 1초(기본, 조각 ≈170ms)여야 0.24초 안에 처리된다. 문맥 3초는 GPU에서.
스피커로 재생하면 마이크가 다시 받아 울리므로 이어폰을 끼고 쓴다.
입력 두 가지: 마이크, 또는 '통화 탭 소리'(크롬 탭 공유로 Google Meet 등 통화 중인 탭의 상대 목소리를 받음 → 상담원이 듣는 장면,
설치 없이 핸드폰↔PC 통화 시연용. 그 탭의 원래 소리는 suppressLocalAudioPlayback으로 끈다).

실행: python models/evc/demo_stream.py [포트, 기본 7862]  → 브라우저(크롬)에서 http://localhost:7862
"""
import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import torch

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 7862
sys.argv = sys.argv[:1]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demo_voice as dv  # noqa: E402  (모델·목표 목소리·평균 시작값 불러오기 포함)

dw = dv.dw
SR, CH, HOP, CTX, CV_CTX, XF = dv.SR, dv.CH, dv.HOP, dv.CTX, dv.CV_CTX, dw.XF
WIN = int(float(os.environ.get("STREAM_CTX_SEC", 1)) * SR)
LOCK = threading.Lock()                                   # 계산은 한 번에 하나(조각 순서·CPU 경합 방지)
SESSIONS = {}


class Stream:
    """한 사람의 실시간 변환 상태. step()에 0.24초(CH샘플)씩 넣으면 같은 길이의 출력이 나온다(출력은 입력보다 0.24초+20ms 늦음)."""

    def __init__(self):
        self.buf = np.zeros(WIN, np.float32)              # 최근 WIN 샘플(처음은 무음) = demo_voice.convert의 xp[e-W:e]
        self.hist, self.vhist, self.held = torch.zeros(0, 1024), torch.zeros(0, 1024), None
        self.acc, self.n, self.on = torch.zeros(1024), 0, 1.0
        self.last = time.time()
    def step(self, chunk, voice, alpha, match_mean, enabled):
        self.buf = np.concatenate([self.buf, chunk])[-WIN:]
        with torch.inference_mode():
            f = dw.knn.get_features(torch.as_tensor(self.buf))[-CH // HOP:]
            self.hist = torch.cat([self.hist, f])[-(CV_CTX + len(f)):]
            c = f + alpha * (dw.cv(self.hist[None])[0][-len(f):] - f)
            self.acc += c.sum(0); self.n += len(c)        # 평균은 늘 쌓아 둔다(도중에 켜도 바로 쓸 수 있게)
            if match_mean:
                c = c - (self.acc + dv.N0 * dv.PRIOR) / (self.n + dv.N0) + voice["mean"]
            c = dv.snap(c, voice)
            vin = torch.cat([self.vhist, c])
            v, self.held = dw.join(dw.knn.hifigan(vin[None]).squeeze().numpy(), len(c) * HOP, self.held)
            self.vhist = vin[-CTX:]
        self.on += float(np.clip((1.0 if enabled else 0.0) - self.on, -0.25, 0.25))   # 켜고 끌 때 1초에 걸쳐 서서히
        seg = self.buf[len(self.buf) - len(v) - XF:len(self.buf) - XF]                 # 같은 시점의 원래 소리
        self.last = time.time()
        return (v if self.on >= 1 else (1 - self.on) * seg + self.on * v).astype(np.float32)


VOICE_OPTS = "".join(f'<option value="{k}">{chr(65 + i)} · {v["name"]}</option>' for i, (k, v) in enumerate(dv.VOICES.items()))
PAGE = r"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>쿠션 · 실시간</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:820px;margin:32px auto;padding:0 16px;color:#1f2933;background:#f7f8fa}
h1{font-size:26px;margin:0 0 4px}.sub{color:#5f6b7a;margin:0 0 20px}
.card{background:#fff;border:1px solid #e3e7ec;border-radius:12px;padding:20px;margin-bottom:16px}
.row{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin:8px 0}.row b{min-width:90px}
select{padding:8px;border-radius:8px;border:1px solid #cbd2d9;min-width:200px}input[type=range]{flex:1;min-width:220px}
button{padding:12px 22px;border-radius:10px;border:0;font-size:16px;font-weight:700;cursor:pointer;background:#2f6fed;color:#fff}
button.stop{background:#d64545}.big{font-size:22px;font-weight:700}
.stat{display:flex;gap:28px;flex-wrap:wrap}.stat small{color:#5f6b7a;display:block}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}.pair div{background:#f7f8fa;border-radius:10px;padding:12px}audio{width:100%}
.note{color:#5f6b7a;font-size:13px}.toggle{font-size:16px;font-weight:700}
#meter{height:8px;background:#e3e7ec;border-radius:4px;overflow:hidden;flex:1}#meter i{display:block;height:100%;width:0;background:#2f6fed}
</style></head><body>
<h1>쿠션 · 실시간 변환</h1>
<p class="sub">말하는 동안 0.24초마다 목소리를 바꿔 바로 들려줍니다. 말하는 도중에 아래 설정을 바꿔 보세요. <b>이어폰을 끼고</b> 쓰세요.</p>
<div class="card">
<div class="row"><b>마이크</b><select id="mic"><option value="">시스템 기본 마이크</option></select><span class="note">소리가 0으로만 들어오면 다른 마이크를 고르세요</span></div>
<div class="row"><button id="go" onclick="toggle('mic')">🎙 마이크로 시작</button><button id="goTab" onclick="toggle('tab')">📞 통화 탭 소리로 시작</button><button id="goFile" onclick="run?stop():pickFile()">📁 음성 파일로 시작</button><input type="file" id="file" accept="audio/*" style="display:none" onchange="if(this.files[0])start('file')"><div id="meter"><i id="lvl"></i></div></div>
<p class="note">음성 파일: 마이크가 없을 때. 고른 파일을 실제 통화처럼 처음부터 끝까지 흘려 보내고, 끝나면 멈춥니다(wav·mp3·m4a).<br>통화 탭 소리: 크롬에서 Google Meet 등으로 통화 중인 탭을 고르고 <b>"탭 오디오도 공유"를 켜세요</b>. 그 탭의 원래 소리는 꺼지고 바뀐 목소리만 들립니다.</p>
<div class="row"><label class="toggle"><input type="checkbox" id="on" checked> AI 변환</label><span id="remote" class="note" style="display:none;color:#2563c9;font-weight:700">대시보드 상담원 화면에서 조정 중</span></div>
<div class="row"><b>재생 여유</b><select id="buf" onchange="reBuf=true"><option value="0.08">0.08초 (가장 빠름, 끊김 많음)</option><option value="0.2">0.2초</option>
<option value="0.35" selected>0.35초 (기본, 처리 시간이 흔들려도 안 끊김)</option><option value="0.5">0.5초</option></select>
<span class="note">끊기면(지지직) 늘리고, 늦게 들리면 줄이세요</span></div>
<div class="row"><b>음성 패턴</b><select id="voice">__VOICES__</select></div>
<div class="row"><b>세기</b><input type="range" id="alpha" min="0" max="0.8" step="0.1" value="0" oninput="$('aval').textContent=this.value"><span id="aval" class="big">0</span></div>
<div class="row"><label><input type="checkbox" id="mean" checked> 평균 맞추기 (화나서 높아진 목소리를 고른 목소리의 평소 높이에 맞춤)</label></div>
<p class="note">세기 0: 원래 말투를 남기고 목소리만 바꿈 → 높일수록 말투도 차분해짐. AI 변환을 끄면 1초에 걸쳐 원래 목소리로 돌아갑니다.</p>
</div>
<div class="card" id="allCard" style="display:none"><b>통합 시연: 감정 판별기 + 욕설 필터</b>
<div class="row"><label class="toggle"><input type="checkbox" id="auto" checked> 분노를 알아채면 자동으로 변환 켜기</label><span class="note">끄면 위의 'AI 변환'으로 직접 켜고 끕니다</span></div>
<div class="row"><b>분노 확률</b><div id="ameter" style="height:14px;background:#e3e7ec;border-radius:7px;overflow:hidden;flex:1;position:relative"><i id="abar" style="display:block;height:100%;width:0;background:#e8833a"></i><i id="athr" style="position:absolute;top:0;bottom:0;width:2px;background:#1f2933;left:90%"></i></div><span id="aP" class="big">-</span></div>
<div class="stat"><div><span id="aMode" class="big">-</span><small>판단 방식</small></div><div><span id="aConv" class="big">-</span><small>변환</small></div>
<div><span id="aMute" class="big">-</span><small>욕설 가림 (지금 / 누적 조각)</small></div></div>
<div id="ctxCard" style="display:none"><b>통화 받아 적기 (고객)</b><span class="note"> 말이 끝날 때마다 추가, [가림] = 욕설 필터가 소리를 끈 말</span><div id="ctxList" style="margin:6px 0;max-height:220px;overflow:auto;line-height:1.6"></div></div>
<p class="note">판별은 최근 3초로 0.48초마다 다시 합니다. 처음엔 평소 목소리를 몰라 기준 0.7로 뚜렷한 분노만 잡고, 차분한 말이 3초 모이면 평소와 비교해 기준 0.4로 판단합니다. 분노를 잡으면 2초 동안 변환을 유지합니다.</p></div>
<div class="card"><div class="stat">
<div><span id="sMs" class="big">-</span><small>조각 처리 시간 (0.24초 = 240ms 안이면 실시간)</small></div>
<div><span id="sLat" class="big">-</span><small>말한 뒤 들리기까지 (대략)</small></div>
<div><span id="sQ" class="big">-</span><small>밀린 조각</small></div></div>
<p class="note" id="msg"></p><p class="note" id="st"></p></div>
<script>
const $=id=>document.getElementById(id);
let fileEl=null,ctx0=null,ctx,stream,src,lp,proc,sid,run=false,busy=false,q=[],cap=new Float32Array(0),playT=0,sent=0,got=0,drop=0,gaps=0,ms=[],reBuf=false,lat=0;
let rr=3,rpos=1,prev=0,nIn=0,stTimer,peak=0,clip=0,micLabel='';
async function listMics(){   // 마이크 목록(권한을 준 뒤에야 이름이 보인다)
 const cur=$('mic').value,ds=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='audioinput');
 $('mic').innerHTML='<option value="">시스템 기본 마이크</option>'+ds.map(d=>'<option value="'+d.deviceId+'">'+(d.label||'마이크')+'</option>').join('');
 $('mic').value=cur;}
listMics();
async function toggle(mode){run?stop():start(mode);}
function pickFile(){ctx0=new AudioContext();ctx0.resume();$('file').click();}   // 소리 장치는 클릭 순간에 열어야 함(파일 고르는 창이 오래 떠 있어도 막히지 않게)
function getFile(){   // 고른 파일을 재생하면서 그 소리를 마이크처럼 받음(파일 소리는 스피커로 나가지 않고 바뀐 소리만 들림)
 fileEl=new Audio(URL.createObjectURL($('file').files[0]));const d=ctx.createMediaStreamDestination();
 ctx.createMediaElementSource(fileEl).connect(d);fileEl.onended=()=>{if(run)setTimeout(()=>{if(run)stop();},1500);};
 return d.stream;}
async function getTab(){   // 다른 탭(통화 앱)의 소리. 크롬은 화면 공유 형식으로만 주므로 영상은 바로 끈다
 const s=await navigator.mediaDevices.getDisplayMedia({video:true,audio:{suppressLocalAudioPlayback:true,echoCancellation:false,noiseSuppression:false,autoGainControl:false},
   preferCurrentTab:false,selfBrowserSurface:'exclude',systemAudio:'exclude'});
 s.getVideoTracks().forEach(t=>t.stop());
 if(!s.getAudioTracks().length)throw new Error('소리가 공유되지 않았습니다. 탭을 고를 때 "탭 오디오도 공유"를 켜세요');
 s.getAudioTracks()[0].onended=()=>{if(run)stop();};   // 공유 중지를 누르면 같이 멈춤
 return new MediaStream(s.getAudioTracks());}
function down(d){   // 마이크 기본 샘플레이트(보통 48kHz) → 16kHz, 선형 보간(앞에 7kHz 저역 필터를 둠)
 const s=new Float32Array(d.length+1);s[0]=prev;s.set(d,1);const o=[];
 while(rpos<d.length){const i=Math.floor(rpos),f=rpos-i;o.push(s[i]*(1-f)+s[i+1]*f);rpos+=rr;}
 rpos-=d.length;prev=d[d.length-1];return o;}
function status(){$('st').textContent='마이크 "'+micLabel+'" · 최대 소리 '+peak.toFixed(3)+' · 오디오 '+(ctx?ctx.state+' · '+ctx.sampleRate+'Hz':'-')+' · 마이크 소리 받음 '+(nIn/16000).toFixed(1)+'초 · 보낸 조각 '+sent+' · 받은 조각 '+got+' · 밀려서 버린 조각 '+drop+' · 재생 끊김 '+gaps+'번 · 최대 소리 1.0 닿음(찢어짐) '+clip+'번';}
async function start(mode){
 ctx=mode==='file'&&ctx0?ctx0:new AudioContext();ctx0=null;          // 클릭 직후에 만들어야 브라우저가 소리 처리를 멈춰 두지 않는다
 const dev=$('mic').value;
 if(mode==='file')stream=getFile();
 else if(mode==='tab'){try{stream=await getTab();}catch(e){$('msg').textContent='탭 소리를 가져올 수 없습니다: '+e.message;ctx.close();return;}}
 else try{stream=await navigator.mediaDevices.getUserMedia({audio:{deviceId:dev?{exact:dev}:undefined,channelCount:1,echoCancellation:false,noiseSuppression:true,autoGainControl:true}});}   // 12/9: 끄면 PC 마이크 말소리 -28dB로 작아 변환이 뭉개짐(통화 앱처럼 켬)
 catch(e){$('msg').textContent='마이크를 쓸 수 없습니다: '+e;ctx.close();return;}
 micLabel=mode==='file'?'파일: '+$('file').files[0].name:(mode==='tab'?'탭: ':'')+stream.getAudioTracks()[0].label;if(mode==='mic')listMics();peak=0;clip=0;
 if(mode!=='file')setTimeout(()=>{if(run&&peak===0)$('msg').textContent=mode==='tab'?'⚠ 탭에서 소리가 아직 안 들어옵니다. 통화 상대가 말하고 있는지, "탭 오디오도 공유"를 켰는지 확인하세요.'
   :'⚠ "'+micLabel+'"에서 소리가 0으로만 들어옵니다. 멈춘 뒤 위에서 다른 마이크를 고르세요.';},3000);
 await ctx.resume();
 src=ctx.createMediaStreamSource(stream);lp=ctx.createBiquadFilter();lp.type='lowpass';lp.frequency.value=7000;
 proc=ctx.createScriptProcessor(2048,1,1);rr=ctx.sampleRate/16000;rpos=1;prev=0;nIn=0;
 try{sid=(await (await fetch('/start',{method:'POST'})).json()).sid;}catch(e){$('msg').textContent='서버 연결 실패: '+e;return;}
 q=[];cap=new Float32Array(0);playT=0;reBuf=false;lat=0;muteN=0;sent=0;got=0;drop=0;gaps=0;ms=[];run=true;
 proc.onaudioprocess=e=>{e.outputBuffer.getChannelData(0).fill(0);if(!run)return;const d=e.inputBuffer.getChannelData(0);
  let m=0;for(const v of d)m=Math.max(m,Math.abs(v));$('lvl').style.width=Math.min(100,m*140)+'%';
  peak=Math.max(peak,m);if(m>0.98)clip++;const r=down(d);nIn+=r.length;const t=new Float32Array(cap.length+r.length);t.set(cap);t.set(r,cap.length);cap=t;
  while(cap.length>=3840){q.push({a:cap.slice(0,3840),t:ctx.currentTime});cap=cap.slice(3840);}pump();};
 src.connect(lp);lp.connect(proc);proc.connect(ctx.destination);stTimer=setInterval(status,300);
 const bid={mic:'go',tab:'goTab',file:'goFile'}[mode],b=$(bid);b.textContent='■ 멈춤';b.className='stop';
 for(const id of ['go','goTab','goFile'])if(id!==bid)$(id).style.display='none';
 if(mode==='file')fileEl.play();
 $('msg').textContent=mode==='file'?'파일을 흘려 보내는 중입니다. 끝나면 저절로 멈춥니다.':mode==='tab'?'통화 상대가 말하면 바뀐 목소리로 들립니다.':'말해 보세요. 설정은 말하는 도중에 바꿔도 됩니다.';}
async function pump(){if(busy)return;busy=true;
 while(q.length&&run){if(q.length>3){drop+=q.length-1;q=q.slice(-1);}   // 처리가 밀리면 지난 조각은 버리고 지금 말에 맞춤(지연이 쌓이지 않게)
  const c=q.shift();sent++;
  try{const r=await fetch('/chunk?sid='+sid,{method:'POST',body:c.a.buffer,headers:{'X-Voice':$('voice').value,'X-Alpha':$('alpha').value,
    'X-Mean':$('mean').checked?'1':'0','X-On':$('on').checked?'1':'0','X-Auto':$('auto').checked?'1':'0'}});
   if(!r.ok)throw new Error('서버 '+r.status+': '+await r.text());
   const o=new Float32Array(await r.arrayBuffer());got++;ms.push(+r.headers.get('X-Ms'));showAll(r.headers);syncRemote(r.headers);play(o,c.t-(+r.headers.get('X-Look')||0)/1000);}
  catch(e){$('msg').textContent='오류: '+e;}
  const a=ms.slice(-10),avg=a.reduce((x,y)=>x+y,0)/a.length;$('sMs').textContent=avg.toFixed(0)+'ms';
  $('sQ').textContent=q.length;$('sLat').textContent=lat.toFixed(2)+'초';}
 busy=false;}
let muteN=0;
// 엔진이 대시보드 설정(agent.control)을 따를 때: 이 화면의 버튼을 그 값으로 맞추고 잠근다(두 곳에서 따로 바꾸지 않게)
function syncRemote(h){const m=h.get('X-Remote'),lock=m!==null;$('remote').style.display=lock?'':'none';
 for(const id of ['on','auto','alpha','voice'])$(id).disabled=lock;if(!lock)return;
 $('on').checked=m!=='off';$('auto').checked=m==='auto';$('alpha').value=h.get('X-Remote-Alpha');$('aval').textContent=h.get('X-Remote-Alpha');
 $('voice').value=h.get('X-Remote-Voice');}
function showAll(h){const p=h.get('X-Anger');if(p===null)return;   // 통합 시연 서버일 때만 판별기·욕설 필터 칸을 보여 줌
 if($('allCard').style.display==='none'){$('allCard').style.display='';$('alpha').value=0.8;$('aval').textContent='0.8';}   // 통합 시연은 발표 결과와 같은 세기 0.8로 시작
 const v=+p,thr=+h.get('X-Thr'),m=h.get('X-Mode');$('aP').textContent=v<0?'-':v.toFixed(2);$('abar').style.width=Math.max(0,v)*100+'%';$('athr').style.left=thr*100+'%';
 $('aMode').textContent=m==='base'?'평소와 비교 (기준 '+thr+')':m==='early'?'통화 초반 (기준 '+thr+')':'말 모으는 중';
 $('aConv').textContent=h.get('X-Conv')==='1'?'켜짐':'꺼짐';if(h.get('X-Mute')==='1')muteN++;
 $('aMute').textContent=(h.get('X-Mute')==='1'?'가림':'-')+' / '+muteN;
 const cx=h.get('X-Ctx');if(cx){const L=$('ctxList');$('ctxCard').style.display='';for(const j of JSON.parse(decodeURIComponent(cx))){   // STT=1 서버: 통화 받아 적기
  if(!j.text)continue;const d=document.createElement('div'),s=Math.floor(j.offset_ms/1000);
  d.textContent=`${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}  ${j.abuse?'[가림] ':''}${j.text}`;if(j.abuse)d.style.color='#b42318';
  L.append(d);L.scrollTop=L.scrollHeight;}}}
function play(o,t){const b=ctx.createBuffer(1,o.length,16000);b.copyToChannel(o,0);const s=ctx.createBufferSource();s.buffer=b;s.connect(ctx.destination);
 if(reBuf||playT<ctx.currentTime+0.01){if(!reBuf&&got>1)gaps++;reBuf=false;playT=ctx.currentTime+(+$('buf').value);}   // 재생이 비면(끊김)·재생 여유를 바꾸면 그 여유로 다시 맞춤
 s.start(playT);   // 지연 = 이 조각 첫 소리가 들리는 시각 - 그 소리를 말한 시각(조각 0.24초 + 이어 붙이기 0.02초 앞) + 스피커 장치 지연
 lat=playT-(t-0.26)+(ctx.outputLatency||ctx.baseLatency||0);playT+=b.duration;}
async function stop(){run=false;clearInterval(stTimer);status();proc.disconnect();lp.disconnect();src.disconnect();stream.getTracks().forEach(t=>t.stop());
 if(fileEl){fileEl.pause();URL.revokeObjectURL(fileEl.src);fileEl=null;$('file').value='';}
 $('go').textContent='🎙 마이크로 시작';$('goTab').textContent='📞 통화 탭 소리로 시작';$('goFile').textContent='📁 음성 파일로 시작';
 for(const id of ['go','goTab','goFile']){$(id).className='';$(id).style.display='';} $('msg').textContent='멈춤. 조각 '+ms.length+'개, 평균 처리 '+(ms.reduce((x,y)=>x+y,0)/Math.max(1,ms.length)).toFixed(0)+'ms, 240ms 넘은 조각 '+ms.filter(x=>x>240).length+'개';
 setTimeout(()=>ctx.close(),1500);}
</script></body></html>"""
HTML = PAGE.replace("__VOICES__", VOICE_OPTS).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        self._send(200, HTML, "text/html; charset=utf-8")

    def do_POST(self):
        try:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path == "/start":
                for k in [k for k, s in SESSIONS.items() if time.time() - s.last > 600]:   # 10분 넘게 안 쓴 상태는 정리
                    del SESSIONS[k]
                sid = uuid.uuid4().hex; SESSIONS[sid] = Stream()
                print("새 세션 시작", flush=True)
                self._send(200, json.dumps({"sid": sid}).encode(), "application/json"); return
            sid = self.path.split("sid=")[-1]
            chunk = np.frombuffer(raw, dtype=np.float32)
            if sid not in SESSIONS or len(chunk) != CH:
                self._send(400, b"bad request", "text/plain"); return
            voice = dv.VOICES.get(self.headers.get("X-Voice"), next(iter(dv.VOICES.values())))
            alpha = float(np.clip(float(self.headers.get("X-Alpha", 0)), 0.0, 0.8))
            t0 = time.perf_counter()
            with LOCK:
                y = SESSIONS[sid].step(chunk, voice, alpha, self.headers.get("X-Mean", "1") == "1", self.headers.get("X-On", "1") == "1")
            ms = (time.perf_counter() - t0) * 1000
            k = SESSIONS[sid].n // (CH // HOP)
            if k % 20 == 1:
                print(f"{time.strftime('%H:%M:%S')} 조각 {k}개째 받음:소리 크기 최대 {np.abs(chunk).max():.2f}, 처리 {ms:.0f}ms, {voice['name']} 세기 {alpha}", flush=True)
            self._send(200, y.tobytes(), "application/octet-stream", {"X-Ms": f"{ms:.0f}"})
        except Exception as e:
            self._send(500, str(e).encode(), "text/plain")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"준비 완료 → 크롬에서 http://localhost:{PORT} (문맥 {WIN / SR:.0f}초, 이어폰 사용)", flush=True)
    ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), PORT), Handler).serve_forever()
