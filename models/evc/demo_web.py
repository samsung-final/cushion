"""쿠션 데모 웹 화면: 화난 목소리 → 차분한 목소리 (0.24초 조각 단위 실시간 처리 흉내).

입력: 시험 화자 예시 문장 / 음성 파일 올리기(wav·m4a·mp3, 브라우저가 풀어 wav로 보냄) / 브라우저 마이크 녹음
처리: (예시만 전화 음질로 흉내) → 0.24초 조각마다 WavLM(최근 1초) → 변환 모델(남성 9명 + 조원 2명 추가 학습, 세기 0.8)
      → (평소 목소리 등록 시) 평소 목소리의 실제 프레임 8개 평균으로 바꿔 넣기 → 영어 보코더
      (latency_ko.py와 같은 조각 처리. 실제 통화처럼 미래 소리를 보지 않는다)
출력: 원본·변환 결과 나란히 재생, 조각별 처리 시간(0.24초 안이면 실시간을 따라감)
분노 감지: 판별기(평소 목소리를 등록하면 ②, 아니면 ①)가 1초마다 최근 2초를 보고 분노면 변환을 켠다(최소 3초 유지, 켜고 끌 때 서서히). 끄면 늘 변환.

추가 설치 없음(파이썬 기본 http.server). 실행:
  python models/evc/demo_web.py [포트, 기본 7860]   → 브라우저에서 http://localhost:7860
  (기본은 이 컴퓨터에서만 접속. 발표장에서 다른 기기로 열어야 하면 HOST=0.0.0.0)
"""
import base64
import io
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_ko_utils import phone  # noqa: E402
from train import Converter  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
# 12/8: 조원 2명(최현서·김정찬) 추가 학습 모델. 시험 화자 CER 6.1%→5.3%, 분노 확률 0.60→0.63(영어 보코더, 세기 0.8)
MODEL = os.environ.get("CONVERTER", os.path.join(ROOT, "data/models/converter_ko_team2/converter_ko.pt"))
ALPHA = float(os.environ.get("ALPHA", 0.8))
SR, W, CH, HOP, CTX, CV_CTX = 16000, 16000, 3840, 320, 8, 32
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 7860

torch.set_num_threads(int(os.environ.get("THREADS", 4)))
print("모델 불러오는 중...", flush=True)
knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
cv = Converter(); cv.load_state_dict(torch.load(MODEL)); cv.eval()
# 음높이 보코더(NSF, models/evc/nsf.py): NSF=체크포인트 경로를 주면 영어 보코더 대신 쓴다. F0는 원래 목소리에서 뽑아
# PITCH_ST 반음만큼 옮긴다(음수 = 낮게). 조각 경계에서 사인파 위상을 이어 붙인다.
NSF_PATH, PITCH_ST = os.environ.get("NSF"), float(os.environ.get("PITCH_ST", 0))
nsf = None
if NSF_PATH:
    import json as _json
    from nsf import extract_f0, make_nsf_generator, SR as _NSR  # noqa: E402
    _HUB = os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"); sys.path.insert(0, _HUB)
    from hifigan.models import Generator as _Gen  # noqa: E402
    from hifigan.utils import AttrDict as _AD  # noqa: E402
    nsf = make_nsf_generator(_Gen, _AD(_json.load(open(os.path.join(_HUB, "hifigan/config_v1_wavlm.json")))))
    nsf.load_state_dict(torch.load(NSF_PATH, map_location="cpu")["generator"]); nsf.eval(); nsf.remove_weight_norm()
    print(f"음높이 보코더: {NSF_PATH}, 음높이 {PITCH_ST:+.1f}반음", flush=True)
# 분노 감지: 판별기 ①(소리만, 기준선 없이 — 처음 전화한 고객용). 1초마다 최근 2초를 보고 판정한다.
# 검증 화자(ETRI 21~25) 결과(gate_check.py): 기준 0.5 → 화난 문장 83% 잡음, 차분 문장 18% 잘못 켜짐 / 0.7 → 68%, 5%
# 평소 목소리를 등록하면 판별기 ②(평소 목소리 대비)를 쓴다. 평소 목소리는 녹음 통째로 한 번에 특징을 뽑는다
# (2초 구간 평균으로 만들면 ②가 화난 구간도 거의 못 잡음: 조원 녹음 0.5 기준 11%). 12/8 조원 녹음(보통 수준의 분노 20개): ① 0% 잡음,
# ② 평소=통화 첫 2문장 70% 잡음(차분 6% 잘못 켜짐) → 휴대폰 녹음·약한 분노는 ②가 필요.
_JJ = torch.load(os.path.join(ROOT, "data/models/judge3/judge3_full.pt"))
_J, _J2 = _JJ["model1"], _JJ["model2"]
judge = torch.nn.Linear(1024, 3); judge.load_state_dict(_J["state"]); judge.eval()
judge2 = torch.nn.Linear(2048, 3); judge2.load_state_dict(_J2["state"]); judge2.eval()
BASE = {"emb": None, "sec": 0.0, "ref": None}          # 등록한 평소 목소리(데모 한 사람용). ref = 그 녹음의 WavLM 6층 프레임
# 실제 프레임으로 바꿔 넣기(12/8, kNN-VC 방식): 변환 결과 프레임마다 평소 목소리에서 가장 비슷한 SNAP_K개 프레임의 평균으로 바꾼다.
# 보코더가 실제 목소리 특징만 받아 전자음이 준다(조원 청취: 변환 후 k=8이 가장 나음, 앞뒤 평균은 안 함). 평소 목소리는 반드시 같은 사람,
# 길수록 발음이 또렷하다(시험은 약 2분). 등록 안 했거나 예시(다른 화자)면 하지 않는다.
SNAP_K = int(os.environ.get("SNAP_K", 8))


def snap(q, ref, k=SNAP_K):
    s = torch.nn.functional.normalize(q, dim=-1) @ torch.nn.functional.normalize(ref, dim=-1).T
    return ref[s.topk(min(k, len(ref)), dim=-1).indices].mean(1)
JUDGE_EVERY, JUDGE_WIN, HOLD = 4, 2 * SR, 3.0          # 4조각(0.96초)마다, 최근 2초, 켜지면 최소 3초 유지

EXAMPLES, _seen, _per = [], set(), {}
for d in torch.load(os.path.join(ROOT, "data/models/converter_ko/aligned_ko.pt"), mmap=True)["test"]:
    txt = open(d["ang"][:-4] + ".txt", "rb").read().decode("cp949").strip()
    if (d["spk"], txt) in _seen or _per.get(d["spk"], 0) >= 2:   # 시험 화자(학습에 안 씀) 5명, 서로 다른 문장 2개씩
        continue
    _seen.add((d["spk"], txt)); _per[d["spk"]] = _per.get(d["spk"], 0) + 1
    EXAMPLES.append(dict(name=f"{d['spk']}: {txt}", path=d["ang"]))


def embed_phone(seg):
    from judge import embed
    with torch.inference_mode():
        return embed(knn.wavlm, phone(seg, SR))


def anger_prob(seg):
    z = embed_phone(seg)
    with torch.inference_mode():
        if BASE["emb"] is not None:
            return float(torch.softmax(judge2((torch.cat([z, z - BASE["emb"]]) - _J2["mu"]) / _J2["sd"]), -1)[0])
        return float(torch.softmax(judge((z - _J["mu"]) / _J["sd"]), -1)[0])


# 조각 경계 잇기(12/8): 보코더는 조각 끝을 만들 때 뒤 소리를 몰라 끝 파형이 어긋나 경계(0.24초마다)에서 '틱' 소리가 났다.
# 끝 XF샘플은 바로 내보내지 않고 들고 있다가, 다음 조각에서 같은 부분을 뒤 소리까지 알고 다시 만든 것과 겹쳐 서서히 넘어간다.
# 출력이 XF샘플(20ms) 늦어진다. 40ms도 들어 봤는데 차이 없음(조원 청취).
XF = int(os.environ.get("XFADE", 320))
_FADE = np.linspace(0, 1, XF, dtype=np.float32)


def join(full, n, held):
    """full: 보코더 출력(앞 문맥 포함), n: 이번 조각 샘플 수, held: 지난 조각 끝 XF샘플.
    (내보낼 n샘플 = 입력 기준 [e-n-XF, e-XF), 다음에 들고 있을 끝 XF샘플)"""
    if not XF:
        return full[-n:], None
    if len(full) < n + XF:
        full = np.concatenate([np.zeros(n + XF - len(full), np.float32), full])
    seg = full[-n - XF:-XF].copy()
    if held is not None:
        seg[:XF] = held * (1 - _FADE) + seg[:XF] * _FADE
    return seg, full[-XF:].copy()


def convert(wav, phone_sim, gate=True, thr=0.5):
    """wav: 16kHz float. 조각 단위로 변환. (원본, 변환, 조각별 처리 시간 ms)
    phone_sim: 스튜디오 녹음(시험 화자 예시)을 통화 음질로 흉내 낼지. 올린 파일·마이크 녹음은 이미 통화/휴대폰 음질이라
    다시 낮추지 않는다(12/7: 통화 녹음을 다시 300Hz 아래로 자르니 낮은 남자 목소리 울림이 사라져 '필터링된' 소리가 됨)."""
    x = (phone(wav, SR) if phone_sim else np.clip(wav, -1, 1)).astype(np.float32)
    ref = None if (phone_sim or not SNAP_K) else BASE["ref"]
    pad = (-len(x)) % CH
    xp = np.concatenate([np.zeros(W, np.float32), x, np.zeros(pad, np.float32)])
    hist, vhist, out, times, held = torch.zeros(0, 1024), torch.zeros(0, 1024), [], [], None
    f0hist, phases = torch.zeros(0), [0.0]                 # NSF: 보코더 문맥 프레임의 F0, 프레임 시작 위상(처음부터 누적)
    alphas, probs = [], []                            # 조각별 실제 변환 세기, 마지막 분노 확률
    a_now, p_s, last_hot, p_last = (ALPHA if not gate else 0.0), None, -1e9, None
    with torch.inference_mode():
        for k, e in enumerate(range(W, len(xp) + 1, CH)):
            t0 = time.perf_counter()
            if gate and k % JUDGE_EVERY == 0 and e - W >= SR:   # 말이 1초 이상 쌓였으면 최근 2초로 판정(미래는 안 봄)
                p = anger_prob(xp[max(W, e - JUDGE_WIN):e])
                p_s = p if p_s is None else 0.5 * p_s + 0.5 * p
                p_last = p_s
                if p_s >= thr:
                    last_hot = (e - W) / SR
            target = ALPHA if (not gate or (e - W) / SR - last_hot < HOLD) else 0.0
            a_now += float(np.clip(target - a_now, -0.2, 0.2))   # 켜고 끌 때 0.2씩 서서히(뚝 끊기는 소리 방지)
            f = knn.get_features(torch.as_tensor(xp[e - W:e]))[-CH // HOP:]
            hist = torch.cat([hist, f])[-(CV_CTX + len(f)):]
            c = cv(hist[None])[0][-len(f):]
            c = f + a_now * (c - f)
            if ref is not None:
                c = snap(c, ref)
            alphas.append(a_now); probs.append(p_last)
            vin = torch.cat([vhist, c])
            if nsf is None:
                full = knn.hifigan(vin[None]).squeeze().numpy()
            else:
                f0 = extract_f0(xp[e - W:e], W // HOP)[-len(c):]
                f0 = f0 * 2 ** ((PITCH_ST * a_now / ALPHA if ALPHA > 0 else 0) / 12)   # 변환 세기에 맞춰 서서히
                for q in f0.tolist():
                    phases.append((phases[-1] + 2 * np.pi * q * HOP / SR) % (2 * np.pi))
                fin = torch.cat([f0hist, f0])
                ph0 = torch.tensor([phases[-1 - len(fin)]], dtype=torch.float32)
                full = nsf(vin[None], fin[None], ph0).squeeze().numpy()
                f0hist = fin[-CTX:]
            vhist = vin[-CTX:]
            v, held = join(full, len(c) * HOP, held)
            m = a_now / ALPHA if ALPHA > 0 else 1.0          # 변환이 꺼진 구간은 보코더를 거치지 않은 원래 소리를 그대로
            out.append(v if m >= 1 else (1 - m) * xp[e - len(v) - XF:e - XF] + m * v)
            times.append((time.perf_counter() - t0) * 1000)
    if held is not None:
        out.append(held * (a_now / ALPHA if ALPHA > 0 else 1.0))   # 마지막에 들고 있던 끝부분
    y = np.concatenate(out)[CH + XF:CH + XF + len(x)]  # 출력 0번 = xp[W-CH-XF] → 입력 x 시작은 CH+XF
    if phone_sim:
        y = phone(y, SR)                              # 흉내 낼 때는 상담원이 듣는 것도 전화 음질
    return x, y, times, alphas, probs


def to_b64(w):
    b = io.BytesIO(); sf.write(b, np.clip(w, -1, 1), SR, format="WAV"); return base64.b64encode(b.getvalue()).decode()


def read_audio(raw, max_sec=30):
    w, sr = sf.read(io.BytesIO(raw), dtype="float32")
    if w.ndim > 1:
        w = w.mean(1)
    if sr != SR:
        w = AF.resample(torch.from_numpy(w), sr, SR).numpy()
    return w[: SR * max_sec]                          # 변환은 최대 30초, 평소 목소리는 3분


PAGE = r"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>쿠션 데모</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:860px;margin:32px auto;padding:0 16px;color:#1f2933;background:#f7f8fa}
h1{font-size:26px;margin:0 0 4px}.sub{color:#5f6b7a;margin:0 0 24px}
.card{background:#fff;border:1px solid #e3e7ec;border-radius:12px;padding:20px;margin-bottom:16px}
h2{font-size:16px;margin:0 0 12px}.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
select{flex:1;min-width:260px;padding:8px;border-radius:8px;border:1px solid #cbd2d9}
button{padding:9px 16px;border-radius:8px;border:0;background:#2f6fed;color:#fff;font-weight:600;cursor:pointer}
button.sec{background:#e8eefc;color:#2f6fed}button.rec{background:#d64545}button:disabled{opacity:.5;cursor:default}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}.pair div{background:#f7f8fa;border-radius:10px;padding:14px}
.pair b{display:block;margin-bottom:8px}audio{width:100%}
.stat{display:flex;gap:24px;flex-wrap:wrap;margin:14px 0 8px}.stat div{min-width:120px}.stat span{display:block;font-size:22px;font-weight:700}
.stat small{color:#5f6b7a}#bars{display:flex;align-items:flex-end;gap:2px;height:80px;border-bottom:1px dashed #9aa5b1;position:relative}
#bars i{flex:1;background:#2f6fed;border-radius:2px 2px 0 0;min-width:3px}#bars i.over{background:#d64545}
#limit{position:absolute;left:0;right:0;border-top:2px solid #d64545;opacity:.6}
.note{color:#5f6b7a;font-size:13px;margin-top:8px}#status{color:#2f6fed;font-weight:600;min-height:20px}
</style></head><body>
<h1>쿠션 · 화난 목소리 → 차분한 목소리</h1>
<p class="sub">상담원이 듣기 전에 고객의 화난 말투를 실시간으로 누그러뜨립니다. 말의 내용과 말하는 사람은 그대로 둡니다.</p>
<div class="card"><h2>0. 평소 목소리 등록 (선택, 권장)</h2>
<div class="row"><input type="file" id="bfile" accept=".wav,.m4a,.mp3,audio/*"><button class="sec" onclick="baseFile()">파일로 등록</button>
<button class="rec" id="bRecBtn" onclick="toggleRec('base')">● 차분하게 녹음해서 등록</button><button class="sec" onclick="baseClear()">해제</button></div>
<p class="note">변환할 사람과 <b>같은 사람의 차분한</b> 목소리, <b>1~2분 권장</b>(최대 3분). 실제 통화에서는 통화 앞부분이 이 역할을 합니다.<br>
① 분노 판정: "평소보다 얼마나 화났나"로 봐서 보통 수준의 분노도 잡습니다(조원 녹음: 등록 전 0% → 등록 후 70%).<br>
② 전자음 줄이기: 변환 결과를 이 녹음 속 실제 목소리 조각으로 바꿔 넣습니다. 길수록 발음이 또렷합니다(10초 정도면 뭉개질 수 있음). 예시 문장에는 쓰지 않습니다(다른 사람이라).</p><div id="bstatus" style="font-weight:600;color:#5f6b7a">등록 안 됨 → 목소리만 보고 판정(강한 분노만 잡음)</div></div>
<div class="card"><h2>1. 목소리 고르기</h2>
<div class="row"><select id="ex">__OPTIONS__</select><button onclick="runExample()">예시 변환</button></div>
<div class="row" style="margin-top:10px"><input type="file" id="file" accept=".wav,.m4a,.mp3,audio/*"><button class="sec" onclick="runFile()">파일 변환</button>
<button class="rec" id="recBtn" onclick="toggleRec('conv')">● 마이크 녹음</button></div>
<p class="note">예시는 학습에 쓰지 않은 화자의 실제 화난 녹음(스튜디오 녹음이라 통화 음질로 바꿔서 처리)입니다. 올린 파일·녹음은 그대로 처리합니다. 파일은 wav·m4a·mp3, 최대 30초. 녹음은 한 번 더 누르면 멈추고 바로 변환합니다.</p>
<div class="row" style="margin-top:12px"><label><input type="checkbox" id="gate" checked> 분노가 감지될 때만 변환</label>
<select id="thr" style="flex:0;min-width:220px"><option value="basic">감지 기준: 기본 (놓침 적음)</option><option value="strict">감지 기준: 엄격 (잘못 켜짐 적음)</option></select></div>
<div id="status"></div></div>
<div class="card" id="result" style="display:none"><h2>2. 들어 보기</h2>
<div class="pair"><div><b>😠 원래 목소리</b><audio id="aIn" controls></audio></div>
<div><b>😌 쿠션을 거친 목소리</b><audio id="aOut" controls></audio></div></div>
<div class="stat"><div><span id="sAvg"></span><small>조각 평균 처리 시간</small></div>
<div><span id="sLat"></span><small>체감 지연(조각 0.24초 + 처리)</small></div><div><span id="sRt"></span><small>실시간 처리</small></div></div>
<div id="bars"><div id="limit"></div></div>
<div id="gateBox" style="margin-top:18px"><b style="font-size:14px">분노 감지 → 변환 켜짐</b> <small id="gateSum" style="color:#5f6b7a"></small> <small id="gateJ" style="color:#5f6b7a"></small>
<div id="gline" style="display:flex;gap:2px;height:26px;margin-top:6px"></div>
<p class="note">칸 하나 = 0.24초. <span style="color:#e8833a">■</span> 변환 켜짐(진할수록 세게) · <span style="color:#cbd2d9">■</span> 원래 소리 그대로 통과. 마우스를 올리면 분노 확률이 보입니다. 1초마다 최근 2초를 보고 판정하므로 켜지기까지 1~2초 걸립니다.</p></div>
<p class="note">막대 하나 = 0.24초 조각 하나의 처리 시간. 빨간 선(240ms)보다 낮으면 말하는 속도를 따라갑니다.</p></div>
<script>
const $=id=>document.getElementById(id);
async function send(body,label){$('status').textContent=label+' 변환 중...';
 try{const r=await fetch('/convert',{method:'POST',body,headers:{'X-Gate':$('gate').checked?'1':'0','X-Thr':$('thr').value}});const j=await r.json();if(j.error)throw j.error;show(j);$('status').textContent='';}
 catch(e){$('status').textContent='오류: '+e;}}
function runExample(){send(JSON.stringify({example:+$('ex').value}),'예시');}
async function fileWav(f){const c=new AudioContext();const a=await c.decodeAudioData(await f.arrayBuffer());c.close();   // m4a·mp3·wav 등은 브라우저가 풀어 wav로 보낸다
 const n=a.length,pcm=new Float32Array(n);for(let ch=0;ch<a.numberOfChannels;ch++){const d=a.getChannelData(ch);for(let i=0;i<n;i++)pcm[i]+=d[i]/a.numberOfChannels;}
 return wav(pcm,a.sampleRate);}
async function runFile(){const f=$('file').files[0];if(!f){$('status').textContent='음성 파일을 먼저 고르세요';return;}
 $('status').textContent='파일 읽는 중...';
 try{send(await fileWav(f),'파일');}catch(e){$('status').textContent='이 브라우저에서 열 수 없는 형식입니다: '+f.name;}}
async function sendBase(body){$('bstatus').textContent='등록 중...';
 try{const r=await fetch('/baseline',{method:'POST',body});const j=await r.json();
  $('bstatus').textContent=j.sec>0?'✅ 평소 목소리 '+j.sec.toFixed(1)+'초 등록됨 → 평소 대비로 판정 + 실제 목소리 조각으로 전자음 줄이기':'등록 안 됨 → 목소리만 보고 판정(강한 분노만 잡음)';}
 catch(e){$('bstatus').textContent='오류: '+e;}}
async function baseFile(){const f=$('bfile').files[0];if(!f){$('bstatus').textContent='차분한 목소리 파일을 먼저 고르세요';return;}
 try{sendBase(await fileWav(f));}catch(e){$('bstatus').textContent='이 브라우저에서 열 수 없는 형식입니다: '+f.name;}}
function baseClear(){sendBase(new ArrayBuffer(0));}
function show(j){$('result').style.display='block';$('aIn').src='data:audio/wav;base64,'+j.in;$('aOut').src='data:audio/wav;base64,'+j.out;
 const t=j.times,avg=t.reduce((a,b)=>a+b,0)/t.length,mx=Math.max(240,...t);
 $('sAvg').textContent=avg.toFixed(0)+'ms';$('sLat').textContent=(0.24+avg/1000).toFixed(2)+'초';
 const ok=t.filter(x=>x<240).length/t.length;$('sRt').textContent=ok>=0.95?'✅ 가능':'⚠️ '+Math.round(ok*100)+'%만';
 const bars=$('bars');bars.querySelectorAll('i').forEach(e=>e.remove());$('limit').style.bottom=(240/mx*100)+'%';
 t.forEach(x=>{const i=document.createElement('i');i.style.height=(x/mx*100)+'%';if(x>=240)i.className='over';i.title=x.toFixed(0)+'ms';bars.appendChild(i);});
 const g=$('gline');g.innerHTML='';$('gateBox').style.display=j.gate?'block':'none';
 const on=j.alphas.filter(a=>a>0.05).length;$('gateSum').textContent='(변환 켜진 구간 '+Math.round(on/j.alphas.length*100)+'%)';$('gateJ').textContent='· 판별기 '+j.judge;
 j.alphas.forEach((a,k)=>{const d=document.createElement('div');d.style.flex='1';d.style.borderRadius='3px';
  d.style.background=a>0.05?'rgba(232,131,58,'+(0.25+a)+')':'#e3e7ec';const p=j.probs[k];
  d.title=(k*0.24).toFixed(2)+'초 · 변환 세기 '+a.toFixed(1)+(p==null?' · (판정 전)':' · 분노 확률 '+p.toFixed(2));g.appendChild(d);});}
let ctx,src,proc,chunks=[],stream,recFor=null;
async function toggleRec(target){if(proc&&recFor!==target)return;const b=$(target==='base'?'bRecBtn':'recBtn');
 if(!proc){recFor=target;stream=await navigator.mediaDevices.getUserMedia({audio:true});ctx=new AudioContext();src=ctx.createMediaStreamSource(stream);
  proc=ctx.createScriptProcessor(4096,1,1);chunks=[];proc.onaudioprocess=e=>chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(proc);proc.connect(ctx.destination);b.textContent=target==='base'?'■ 녹음 멈추고 등록':'■ 녹음 멈추고 변환';
  $(target==='base'?'bstatus':'status').textContent=target==='base'?'녹음 중... 평소처럼 차분하게 말해 보세요':'녹음 중... 화난 말투로 말해 보세요';}
 else{proc.disconnect();src.disconnect();stream.getTracks().forEach(t=>t.stop());const sr=ctx.sampleRate;ctx.close();proc=null;b.textContent=target==='base'?'● 차분하게 녹음해서 등록':'● 마이크 녹음';recFor=null;
  const n=chunks.reduce((a,c)=>a+c.length,0),pcm=new Float32Array(n);let o=0;chunks.forEach(c=>{pcm.set(c,o);o+=c.length;});
  if(target==='base')sendBase(wav(pcm,sr));else send(wav(pcm,sr),'녹음');}}
function wav(p,sr){const b=new ArrayBuffer(44+p.length*2),v=new DataView(b),w=(o,s)=>[...s].forEach((c,i)=>v.setUint8(o+i,c.charCodeAt(0)));
 w(0,'RIFF');v.setUint32(4,36+p.length*2,true);w(8,'WAVE');w(12,'fmt ');v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);
 v.setUint32(24,sr,true);v.setUint32(28,sr*2,true);v.setUint16(32,2,true);v.setUint16(34,16,true);w(36,'data');v.setUint32(40,p.length*2,true);
 p.forEach((x,i)=>v.setInt16(44+i*2,Math.max(-1,Math.min(1,x))*32767,true));return b;}
</script></body></html>"""
OPTIONS = "".join(f'<option value="{i}">{e["name"]}</option>' for i, e in enumerate(EXAMPLES))
HTML = PAGE.replace("__OPTIONS__", OPTIONS).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        self._send(200, HTML, "text/html; charset=utf-8")

    def do_POST(self):
        try:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path == "/baseline":                  # 평소 목소리 등록(빈 요청이면 해제)
                if raw:
                    w = read_audio(raw, 180); BASE["emb"], BASE["sec"] = embed_phone(w), len(w) / SR
                    with torch.inference_mode():
                        BASE["ref"] = knn.get_features(torch.as_tensor(w))
                else:
                    BASE["emb"], BASE["sec"], BASE["ref"] = None, 0.0, None
                print(f"평소 목소리: {BASE['sec']:.1f}초 등록" if raw else "평소 목소리 해제", flush=True)
                self._send(200, json.dumps({"sec": BASE["sec"]}).encode(), "application/json"); return
            gate = self.headers.get("X-Gate", "1") == "1"
            strict = self.headers.get("X-Thr", "basic") == "strict"
            # 기준값은 판별기마다 다르다. ①: ETRI 검증 화자로 고름 / ②: 조원 녹음 1명(최현서 03~20번, 평소=차분 01·02)으로 고름 —
            #   ② 0.8: 화남 문장 83% 켜짐, 차분 문장 22%(구간 3%) 잘못 켜짐 / 0.9: 61%, 6%(1%). 화자 1명 기준이라 녹음이 더 오면 다시 고를 것
            thr = (0.9 if strict else 0.8) if BASE["emb"] is not None else (0.7 if strict else 0.5)
            if raw[:1] == b"{":
                ex = EXAMPLES[int(json.loads(raw)["example"])]
                wav, sim = sf.read(ex["path"], dtype="float32")[0], True
            else:
                wav, sim = read_audio(raw), False
            x, y, t, al, pr = convert(wav, sim, gate, thr)
            on = float(np.mean(np.array(al) > 0.05))
            print(f"변환 {len(x) / SR:.1f}초, 조각 {len(t)}개, 평균 {np.mean(t):.0f}ms, 변환 켜진 구간 {on:.0%}", flush=True)
            body = json.dumps({"in": to_b64(x), "out": to_b64(y), "times": t, "alphas": al, "probs": pr, "gate": gate,
                               "judge": ("② 평소 목소리 대비" if BASE["emb"] is not None else "① 목소리만") + f", 기준 {thr}"}).encode()
            self._send(200, body, "application/json")
        except Exception as e:                        # 화면에 오류 문구를 보여 준다
            self._send(200, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), "application/json")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"준비 완료 → 브라우저에서 http://localhost:{PORT}", flush=True)
    # 기본은 이 컴퓨터에서만 접속(WSL mirrored 모드면 Windows 브라우저도 localhost로 됨). 다른 컴퓨터에 열려면 HOST=0.0.0.0
    ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), PORT), Handler).serve_forever()
