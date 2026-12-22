"""쿠션 실시간 변환 서버 (단독 실행판, 그래픽카드 지원).

화난 목소리 → 미리 등록한 조원의 차분한 목소리. 0.24초 조각마다 WavLM → 변환 모델(세기) → 평균 맞추기
→ 목표 목소리 녹음에서 가장 비슷한 실제 조각 8개 평균(kNN 매칭) → 보코더 → 20ms 겹쳐 잇기.
evc/demo_stream.py와 같은 계산(그 파일에서 모델·화면만 떼어 냄). 입력은 마이크 또는 크롬/엣지 탭 소리(Meet 통화).

실행: 실행.bat 더블클릭 (처음 한 번은 설치·모델 내려받기로 10~20분)
환경 변수: DEVICE(cuda/cpu, 기본 자동), CTX_SEC(WavLM 앞쪽 문맥, 기본 GPU 3초·CPU 1초), PORT(기본 7862)
더 듣고 바꾸기: LOOK_MS(기본 80, 20의 배수). 조각 끝소리를 뒤 80ms까지 듣고 바꿔 발음이 덜 뭉개지게 한다(출력도 그만큼 늦음, 0이면 끔)
통합 시연: CUSHION_ALL=1이면 감정 판별기(models/judge3_full.pt)와 옆 kws/ 폴더(models/kws)의 욕설 필터를 같은 조각에 함께 돌린다
  (분노면 자동으로 변환 켜기, 욕설 조각 묵음, 협박은 알림만). KWS_RATE(욕설 문턱, 기본 10), JUDGE_EARLY·JUDGE_BASE(분노 기준, 기본 0.7·0.4), JUDGE_RMS(말로 볼 최소 음량, 기본 0.01)
통화 받아 적기(통합 시연에서만): STT=1이면 옆 stt/ 폴더(models/stt)로 고객 말을 덩어리마다 받아 적어, 화면(X-Ctx)과
  이벤트(call.transcript, KAFKA_BOOTSTRAP이 있을 때)로 보낸다. 욕도 그대로 적고 욕설 필터가 끈 말은 abuse="profanity".
  STT_PT(미세조정 가중치, 기본 stt/stt-v1.pt), STT_MODEL(원래 Whisper 폴더, 기본 stt/whisper-large-v3-turbo). 인터넷에서 받지 않는다.
이벤트 보내기(통합 시연에서만): KAFKA_BOOTSTRAP(예: localhost:9092)이 있으면 조각마다 contracts/events.md 형식으로 Kafka에 보낸다.
  AGENT_ID(기본 agent-001)로 상담원을 정한다. 세션 하나 = 통화 하나(/start에서 시작, /end 또는 10분 무응답이면 종료).
잡음 제거: DENOISE=1이면 옆 denoise/ 폴더(models/denoise)의 잡음 제거를 듣는 사람 쪽 소리(변환·그대로 내보내기)에만 쓴다
  (기본 끔, 출력 16ms 더 늦음). 욕설 필터·감정 판별에는 계속 원래 소리를 넣는다. DN_ATTEN(잡음을 최대 몇 dB까지 줄일지, 기본 제한 없음),
  DN_PT(가중치 경로, 기본 denoise/ 폴더의 denoise-v3.pt). 대시보드 설정을 따를 때는 상담원 화면 스위치(denoise_enabled)로 통화 중 끄고 켬
대시보드 설정 따르기: KAFKA_BOOTSTRAP이 있으면 agent.control 토픽에서 이 상담원(AGENT_ID)의 설정을 받아, 상담원 화면에서 고른
  변환 방식(화날 때만·항상·끄기)·세기·목소리를 이 화면의 버튼보다 우선해 쓴다. 대시보드에서 한 번도 안 바꿨으면 이 화면 버튼대로.
  끄려면 FOLLOW_DASHBOARD=0. "화날 때만"은 감정 판별기가 있어야 하므로(CUSHION_ALL=1) 없으면 "항상"으로 돈다.
"""
import contextlib
import json
import os
from urllib.parse import quote
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

HERE = os.path.dirname(os.path.abspath(__file__))
DEVICE = os.environ.get("DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
SR, CH, HOP, CTX, CV_CTX, XF, K, N0 = 16000, 3840, 320, 8, 32, 320, 8, 100
WIN = int(float(os.environ.get("CTX_SEC", 3 if DEVICE == "cuda" else 1)) * SR)
LOOK = int(os.environ.get("LOOK_MS", 80)) // 20               # 조각 끝 뒤로 더 듣는 프레임 수(20ms씩). 12/16 거친 말투 시험 파일 글자 오류 23% → 13%
PORT = int(os.environ.get("PORT", 7862))
NAMES = {"kim": "김정찬", "choi": "최현서", "bang": "방현수", "cha": "차희성", "tts_m": "TTS 남성(인준)", "tts_f": "TTS 여성(선희)"}
FADE = np.linspace(0, 1, XF, dtype=np.float32)
if DEVICE == "cpu":
    torch.set_num_threads(int(os.environ.get("THREADS", 4)))


class CausalConv(nn.Conv1d):
    def forward(self, x):
        return super().forward(F.pad(x, ((self.kernel_size[0] - 1) * self.dilation[0], 0)))


class Converter(nn.Module):
    """evc/train.py의 변환 모델과 같은 구조(미래 프레임을 보지 않음, 입력에 변화량만 더함)."""

    def __init__(self, dim=1024, hidden=512, dilations=(1, 2, 4, 8)):
        super().__init__()
        self.inp = nn.Conv1d(dim, hidden, 1)
        self.blocks = nn.ModuleList(CausalConv(hidden, hidden, 3, dilation=d) for d in dilations)
        self.out = nn.Conv1d(hidden, dim, 1)

    def forward(self, x):
        h = self.inp(x.transpose(1, 2))
        for blk in self.blocks:
            h = h + F.gelu(blk(h))
        return x + self.out(h).transpose(1, 2)


print(f"모델 불러오는 중... (장치 {DEVICE}" + (f": {torch.cuda.get_device_name(0)}" if DEVICE == "cuda" else "") + f", 문맥 {WIN / SR:.0f}초)", flush=True)
knn = torch.hub.load(os.path.join(HERE, "knnvc"), "knn_vc", source="local", prematched=True, pretrained=True, device=DEVICE)
cv = Converter().to(DEVICE)
cv.load_state_dict(torch.load(os.path.join(HERE, "models/converter_ko.pt"), map_location=DEVICE)); cv.eval()
PRIOR = torch.load(os.path.join(HERE, "models/prior_mean.pt"), map_location=DEVICE)
VOICES = {}
PD = torch.float16 if DEVICE == "cuda" else torch.float32   # GPU에선 재료를 반정밀도로: 목소리 6개(약 58만 프레임)면 float32로 4.8GB라 6~8GB GPU가 넘친다
for key in NAMES:
    p = os.path.join(HERE, f"voices/{key}.pt")
    if not os.path.exists(p):
        print(f"목표 목소리 {NAMES[key]}: voices/{key}.pt 파일이 없어 건너뜀 (압축을 끝까지 풀었는지 확인)", flush=True)
        continue
    pool = torch.load(p, map_location="cpu")
    VOICES[key] = dict(name=NAMES[key], pool=pool.to(DEVICE, PD), pool_n=F.normalize(pool, dim=-1).to(DEVICE, PD), mean=pool.mean(0).to(DEVICE))
    print(f"목표 목소리 {chr(64 + len(VOICES))} {NAMES[key]}: {len(pool) / 50 / 60:.1f}분", flush=True)

# ---- 통합 시연(CUSHION_ALL=1): 같은 0.24초 조각에 감정 판별기와 욕설 필터(방현수·차희성, 옆 kws/ 폴더)를 함께 돌린다 ----
ALL = os.environ.get("CUSHION_ALL") == "1"
if ALL:
    sys.path[:0] = [os.path.join(HERE, "kws"), os.path.join(HERE, "..", "..", "models", "kws")]   # 묶음: 옆 kws/, 저장소: models/kws
    import kws_stream
    import torchaudio.functional as AF

    # 욕설 묵음 + 협박 알림(kws-v12.1). 변환과 같은 WavLM을 넘겨 GPU에 두 번 올리지 않음. KWS_RATE: 실제 통화에서 잘못된 묵음 시간당 횟수(1·5·10·20, 확정 10)
    KWS = kws_stream.KwsFilter(rate=int(os.environ.get("KWS_RATE", 10)), device=DEVICE, wavlm=knn.wavlm)
    JUDGE = torch.load(os.path.join(HERE, "models/judge3_full.pt"), map_location=DEVICE)
    # 판별은 최근 3초 창을 통째로 WavLM에 넣어 12층 전체 평균(학습 때 한 마디 평균과 같게). 조각 끝 프레임만 모으면 분노를 못 잡았다(12/11: 통째 0.84 → 0.00).
    # 0.48초마다 판단 · 통화 초반 기준 0.7 · 차분한 창 6개(약 3초) 모이면 평소와 비교 · 분노를 잡으면 2초 동안 변환 유지
    J_SEC, J_EVERY, J_BASE_N, J_HOLD = 3, 2, 6, 8
    # 분노 기준(12/11 낮춤, 시험 세트 기준 분노 검출 / 다급한 목소리 오해 / 평범한 목소리 오해):
    #   통화 초반 ① 0.9 → 0.7: 51%/1.1%/3.8% → 67%/4.0%/6.7%    평소 비교 ② 0.5 → 0.4: 84%/2.1%/7.9% → 86%/2.9%/9.4%
    J_EARLY = float(os.environ.get("JUDGE_EARLY", 0.7))
    J_BASE = float(os.environ.get("JUDGE_BASE", 0.4))
    J_RMS = float(os.environ.get("JUDGE_RMS", 0.01))          # 이보다 조용한 조각에서는 판단하지 않음
    RAMP = np.linspace(1, 0, 80, dtype=np.float32)            # 묵음 앞뒤 5ms 페이드
    print(f"통합 시연: 감정 판별기 + 욕설 필터 {kws_stream.VERSION}(문턱 rate={os.environ.get('KWS_RATE', 10)}) 켜짐", flush=True)
STT = None
if ALL and os.environ.get("STT") == "1":
    sys.path[:0] = [os.path.join(HERE, "stt"), os.path.join(HERE, "..", "..", "models", "stt")]   # 묶음: 옆 stt/, 저장소: models/stt
    import stt_stream
    STT = stt_stream.SttStream(device=DEVICE, path=os.environ.get("STT_PT"), model_dir=os.environ.get("STT_MODEL"))
    print(f"통화 받아 적기 켜짐: Whisper turbo + {STT.weights or '미세조정 없음(원래 Whisper)'}", flush=True)
EMIT, AGENT_ID = None, os.environ.get("AGENT_ID", "agent-001")
if ALL and os.environ.get("KAFKA_BOOTSTRAP"):
    sys.path[:0] = [HERE, os.path.join(HERE, "..")]   # 묶음에서는 옆 events.py, 저장소에서는 engine/events.py
    from datetime import datetime, timezone
    import events
    EMIT = events.Emitter()
    print(f"이벤트 보내기 켜짐: {os.environ['KAFKA_BOOTSTRAP']} ({AGENT_ID})", flush=True)

# ---- 잡음 제거(DENOISE=1): 듣는 사람 쪽 소리에만. 욕설 필터 앞에 두면 욕설을 크게 놓쳐서
#      (demo 6개에 잡음 섞은 것 가림 117/168 → 57/168, models/denoise/README.md) 필터·판별기에는 원래 소리를 넣는다 ----
DN = None
if os.environ.get("DENOISE") == "1":
    sys.path[:0] = [os.path.join(HERE, "denoise"), os.path.join(HERE, "..", "denoise")]   # 묶음: 옆 denoise/, 시연 팩: ../denoise/
    import denoise_stream
    _at = os.environ.get("DN_ATTEN")
    DN = denoise_stream.Denoiser(path=os.environ.get("DN_PT"), device=DEVICE, atten_db=float(_at) if _at else None)
    print(f"잡음 제거 {DN.version} 켜짐(변환·내보내기 쪽만, 16ms 늦음" + (f", 최대 {_at}dB" if _at else "") + ")", flush=True)
DN_LAG = DN.HOP if DN else 0                                 # 잡음 제거 출력이 늦는 샘플 수(256 = 16ms)


# ---- 대시보드 설정 따르기: 상담원 화면 → 백엔드 → Kafka agent.control → 여기 ----
REMOTE = {}            # 이 상담원의 마지막 설정. 비어 있으면 이 화면 버튼대로. 통째로 바꿔 끼워 읽는 쪽이 반쯤 바뀐 값을 보지 않게 함


def follow_dashboard():
    """agent.control을 처음부터 읽어 마지막 설정을 REMOTE에 둔다(토픽이 곧 설정 기록. 켜질 때 지금 설정을 되살림)."""
    global REMOTE
    from confluent_kafka import Consumer
    c = Consumer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP"], "group.id": f"cushion-engine-{AGENT_ID}-{uuid.uuid4().hex[:6]}",
                  "auto.offset.reset": "earliest", "enable.auto.commit": False})
    c.subscribe(["agent.control"])
    caught_up, last_t = False, ""   # 켜질 때 지난 기록을 따라잡는 동안은 조용히, 다 읽으면 지금 설정을 한 번 알림
    while True:
        m = c.poll(1.0)
        if m is None and not caught_up and c.assignment():   # 토픽을 받은 뒤 1초 동안 새 기록이 없으면 다 따라잡은 것
            caught_up = True
            print(f"대시보드 설정 따름: {remote_mode(REMOTE) if REMOTE else '아직 없음(이 화면 버튼대로)'}", flush=True)
        if m is None or m.error():
            continue
        try:
            e = json.loads(m.value())
        except ValueError:
            continue
        if e.get("agent_id") != AGENT_ID or e.get("event_type") != "control":
            continue
        # 백엔드는 통화 번호로 파티션을 나누므로 파티션 사이 순서가 섞여 온다 → 보낸 시각이 가장 늦은 설정만 씀
        t = str(e.get("event_time", ""))
        if t < last_t:
            continue
        last_t = t
        new = {k: e[k] for k in ("conversion_enabled", "auto_mode", "strength", "voice_id", "denoise_enabled") if k in e}
        if new != REMOTE:
            REMOTE = new
            if caught_up:
                print(f"대시보드 설정 받음: {remote_mode(new)} 세기 {new.get('strength')} 목소리 {new.get('voice_id')} 잡음 제거 {new.get('denoise_enabled', True)}", flush=True)


def remote_mode(r):
    if not r.get("conversion_enabled", True):
        return "off"
    return "auto" if r.get("auto_mode") else "always"


def controls(h):
    """이번 조각에 쓸 (목소리, 세기, 켜기, 자동, 대시보드 방식 auto/always/off 또는 None). 대시보드 설정이 있으면 그것을, 없으면 화면 버튼(요청 머리글)을."""
    voice = VOICES.get(h.get("X-Voice"), next(iter(VOICES.values())))
    alpha = float(np.clip(float(h.get("X-Alpha", 0)), 0.0, 0.8))
    on, auto = h.get("X-On", "1") == "1", h.get("X-Auto", "0") == "1"
    r = REMOTE
    if not r:
        return voice, alpha, on, auto, None
    mode = remote_mode(r)
    if mode == "auto" and not ALL:          # 판별기 없이 "화날 때만"은 못 하므로 항상 켬
        mode = "always"
    voice = VOICES.get(r.get("voice_id"), voice)
    if "strength" in r:
        alpha = round(float(np.clip(float(r["strength"]), 0.0, 1.0)) * 0.8, 2)   # 대시보드 0~100% = 이 엔진 세기 0~0.8
    return voice, alpha, mode == "always", mode == "auto", mode


def phone(x):
    """판별기 학습(judge3_full.py)과 같은 전화 음질: 8kHz·300~3400Hz·창 최대값으로 음량 맞춤·μ-law → 16kHz"""
    x = AF.resample(torch.as_tensor(x), SR, 8000)
    x = AF.lowpass_biquad(AF.highpass_biquad(x, 8000, 300.0), 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    return AF.resample(AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256), 8000, SR)


def judge_prob(m, z):
    st = JUDGE[f"model{m}"]
    return float(torch.softmax(((z - st["mu"]) / st["sd"]) @ st["state"]["weight"].T + st["state"]["bias"], -1)[0])


if DEVICE == "cuda":
    print(f"GPU 메모리 사용 {torch.cuda.memory_allocated() / 2**30:.1f}GB / 전체 {torch.cuda.get_device_properties(0).total_memory / 2**30:.1f}GB", flush=True)


def snap(q, voice):
    s = F.normalize(q, dim=-1).to(PD) @ voice["pool_n"].T
    return voice["pool"][s.topk(K, dim=-1).indices].float().mean(1)


def join(full, n, held):
    """조각 경계 틱 없애기: 이번 조각 앞 20ms를 지난 조각 끝과 겹쳐 서서히 넘어간다(출력 20ms 늦음)."""
    if len(full) < n + XF:
        full = np.concatenate([np.zeros(n + XF - len(full), np.float32), full])
    seg = full[-n - XF:-XF].copy()
    if held is not None:
        seg[:XF] = held * (1 - FADE) + seg[:XF] * FADE
    return seg, full[-XF:].copy()


class Stream:
    """한 사람의 실시간 변환 상태. step()에 0.24초(CH샘플)씩 넣으면 같은 길이의 출력이 나온다."""

    def __init__(self, emit=True):
        self.buf = np.zeros(WIN, np.float32)
        self.hist = torch.zeros(0, 1024, device=DEVICE); self.vhist = torch.zeros(0, 1024, device=DEVICE); self.held = None
        self.acc, self.n, self.on, self.last = torch.zeros(1024, device=DEVICE), 0, 1.0, time.time()
        if ALL:
            self.call, self.jraw, self.k = KWS.new_call(), np.zeros(0, np.float32), 0
            self.bsum, self.bn, self.hold, self.muted, self.info = torch.zeros(1024, device=DEVICE), 0, 0, False, {}
            self.stt, self.texts = (STT.new_call() if STT is not None else None), []   # texts: 아직 화면·이벤트로 안 보낸 받아 적기
        self.dn = DN.new_call() if DN else None                     # 통화마다 잡음 제거 상태(지난 샘플·GRU 상태)
        self.dn_on, self.dprev = bool(REMOTE.get("denoise_enabled", True)), np.zeros(DN_LAG, np.float32)  # 상담원 화면 스위치 상태, 원래 소리를 같은 16ms 늦추는 데 쓸 지난 256샘플
        self.ev = None
        if EMIT is not None and emit:
            self.ev = events.CallEvents(EMIT, AGENT_ID, f"call-{time.strftime('%m%d%H%M%S')}-{uuid.uuid4().hex[:4]}")
            self.ev.start(datetime.now(timezone.utc))

    def emit(self, enabled, alpha, ms):
        """조각 하나의 이벤트(call.anger, 묵음이면 call.abuse). 소리 처리 뒤에 보낸다."""
        st = self.info
        self.ev.segment(datetime.now(timezone.utc), st.get("p"), {"early": "early", "base": "baseline"}.get(st.get("mode"), "wait"),
                        self.bn >= J_BASE_N, st["conv"], enabled, self.on >= 0.5, alpha, ms, mute=st["mute"], kws_score=st["kws"],
                        threat=st["threat"], threat_score=st["threat_score"], threat_kid=st["threat_kid"])

    def denoise(self, chunk):
        """잡음 제거. 상담원 화면에서 끄면(대시보드 denoise_enabled=false) 원래 소리를 같은 16ms 늦춰 내보내고,
        켜고 끄는 조각은 0.24초 동안 섞어 바꿔서 소리가 밀리거나 튀지 않게 한다. 꺼져 있어도 모델 상태는 계속 갱신."""
        d = self.dn.push(chunk)
        raw = np.concatenate([self.dprev, chunk[:len(chunk) - DN_LAG]])
        self.dprev = np.array(chunk[len(chunk) - DN_LAG:], np.float32)
        on = bool(REMOTE.get("denoise_enabled", True))
        if on != self.dn_on:
            w = np.linspace(0.0, 1.0, len(d), dtype=np.float32) if on else np.linspace(1.0, 0.0, len(d), dtype=np.float32)
            out = w * d + (1 - w) * raw
        else:
            out = d if on else raw
        self.dn_on = on
        return out.astype(np.float32)

    def close(self):
        if self.ev is not None:
            self.ev.end(datetime.now(timezone.utc)); EMIT.flush(); self.ev = None

    def judge(self, chunk):
        """욕설 필터는 조각마다, 감정 판별은 0.48초마다 최근 3초 창으로."""
        r = self.call.push(chunk)
        self.jraw = np.concatenate([self.jraw, chunk])[-J_SEC * SR:]
        self.hold, self.k, info = max(0, self.hold - 1), self.k + 1, self.info
        if self.k % J_EVERY == 0 and len(self.jraw) >= SR and float(np.sqrt(np.mean(chunk ** 2))) >= J_RMS:
            with torch.inference_mode():
                emb = knn.wavlm.extract_features(phone(self.jraw)[None].to(DEVICE), output_layer=12)[0][0].mean(0)
            p1 = judge_prob(1, emb)
            if self.bn >= J_BASE_N:      # 평소 목소리가 있으면 ② 평소와 비교(J_BASE) 또는 ① J_EARLY (judge3_full.py의 '둘 중 하나'와 같음)
                p, thr, mode = judge_prob(2, torch.cat([emb, emb - self.bsum / self.bn])), J_BASE, "base"
                angry = p >= thr or p1 >= J_EARLY
            else:                        # 통화 초반: 소리만 보고 더 엄격하게(① J_EARLY)
                p, thr, mode = p1, J_EARLY, "early"
                angry = p1 >= J_EARLY
            if angry:
                self.hold = J_HOLD
            elif p1 < 0.5:               # 차분하다고 본 창만 평소 목소리로 모음
                self.bsum += emb; self.bn += 1
            info = dict(p=p, p1=p1, thr=thr, mode=mode)
        self.info = dict(info, mute=r["mute"], kws=r["score"], conv=self.hold > 0,
                         threat=r["threat"], threat_score=r["threat_score"], threat_kid=r["threat_kid"])
        if self.stt is not None:                                      # 받아 적기는 원래 소리로(욕설 필터가 끈 조각인지만 같이 넘김)
            self.texts += self.stt.push(chunk, r["mute"], r["threat"])["texts"]
        return self.info

    def step(self, chunk, voice, alpha, match_mean, enabled, auto=False):
        if ALL:
            st = self.judge(chunk)
            if auto:
                enabled = st["conv"]
        if self.dn is not None:                                      # 여기부터(변환·그대로 내보내기)만 잡음 제거된 소리
            chunk = self.denoise(chunk)
        self.buf = np.concatenate([self.buf, chunk])[-WIN:]
        with torch.inference_mode():
            f = knn.get_features(torch.as_tensor(self.buf))
            f = f[len(f) - CH // HOP - LOOK:len(f) - LOOK]           # 마지막 LOOK프레임은 뒤 소리로만 쓰고 다음 조각에서 바꿈
            self.hist = torch.cat([self.hist, f])[-(CV_CTX + len(f)):]
            c = f + alpha * (cv(self.hist[None])[0][-len(f):] - f)
            self.acc += c.sum(0); self.n += len(c)
            if match_mean:
                c = c - (self.acc + N0 * PRIOR) / (self.n + N0) + voice["mean"]
            c = snap(c, voice)
            vin = torch.cat([self.vhist, c])
            v, self.held = join(knn.hifigan(vin[None]).squeeze().float().cpu().numpy(), len(c) * HOP, self.held)
            self.vhist = vin[-CTX:]
        self.on += float(np.clip((1.0 if enabled else 0.0) - self.on, -0.25, 0.25))
        lag = XF + LOOK * HOP                                        # 원래 소리도 변환된 소리와 같은 만큼 늦춰 섞음
        seg = self.buf[len(self.buf) - len(v) - lag:len(self.buf) - lag]
        self.last = time.time()
        y = (v if self.on >= 1 else (1 - self.on) * seg + self.on * v).astype(np.float32)
        if ALL:                                                      # 욕설 조각은 소리를 끔(앞뒤 5ms 페이드)
            mute = self.info["mute"]
            if mute:
                y = np.concatenate([y[:len(RAMP)] * (RAMP if not self.muted else 0), np.zeros(len(y) - len(RAMP), np.float32)])
            elif self.muted:                                         # 잡음 제거(DN_LAG)·더 듣기(LOOK)로 늦어진 앞부분은 아직 욕설 조각의 끝이라 끔
                late = DN_LAG + LOOK * HOP
                y[:late] = 0
                y[late:late + len(RAMP)] *= RAMP[::-1]
            self.muted = mute
        return y


LOCK, SESSIONS = threading.Lock(), {}
_w = Stream(emit=False)                                       # 첫 조각이 느리지 않게 미리 한 번 돌려 둠
for _ in range(3):
    _w.step(np.zeros(CH, np.float32), next(iter(VOICES.values())), 0.4, True, True)
VOICE_OPTS = "".join(f'<option value="{k}">{chr(65 + i)} · {v["name"]}</option>' for i, (k, v) in enumerate(VOICES.items()))
HTML = open(os.path.join(HERE, "page.html"), encoding="utf-8").read().replace("__VOICES__", VOICE_OPTS).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        self._send(200, HTML, "text/html; charset=utf-8", {"Cache-Control": "no-store"})   # 목소리 목록이 바뀌어도 예전 화면이 남지 않게

    def do_POST(self):
        try:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path == "/start":
                for k in [k for k, s in SESSIONS.items() if time.time() - s.last > 600]:
                    SESSIONS.pop(k).close()
                sid = uuid.uuid4().hex; SESSIONS[sid] = Stream()
                print("새 세션 시작", flush=True)
                self._send(200, json.dumps({"sid": sid}).encode(), "application/json"); return
            sid = self.path.split("sid=")[-1]
            if self.path.startswith("/end"):
                if sid in SESSIONS:
                    SESSIONS.pop(sid).close()
                self._send(200, b"ok", "text/plain"); return
            chunk = np.frombuffer(raw, dtype=np.float32)
            if sid not in SESSIONS or len(chunk) != CH:
                self._send(400, b"bad request", "text/plain"); return
            voice, alpha, on, auto, remote = controls(self.headers)
            t0 = time.perf_counter()
            with LOCK, (STT.busy() if STT is not None else contextlib.nullcontext()):   # 받아 적기는 이 조각이 끝날 때까지 쉼
                y = SESSIONS[sid].step(chunk, voice, alpha, self.headers.get("X-Mean", "1") == "1", on, auto)
            ms = (time.perf_counter() - t0) * 1000
            if SESSIONS[sid].ev is not None:
                SESSIONS[sid].emit(on or auto, alpha, ms)
            texts = SESSIONS[sid].texts if ALL else []
            if texts:
                SESSIONS[sid].texts = []
                if SESSIONS[sid].ev is not None:
                    for j in texts:
                        SESSIONS[sid].ev.transcript(datetime.now(timezone.utc), j["text"], j["offset_ms"], j["duration_ms"], j["abuse"])
            extra = {"X-Ms": f"{ms:.0f}", "X-Look": str(LOOK * 20)}
            if remote:                                               # 화면이 버튼을 대시보드 설정에 맞춰 보여 주게
                extra.update({"X-Remote": remote, "X-Remote-Alpha": f"{alpha:.2f}",
                              "X-Remote-Voice": next(k for k, v in VOICES.items() if v is voice)})
            if ALL:                                                  # 화면 표시용: 분노 확률·기준·판단 방식·변환 켜짐·묵음
                st = SESSIONS[sid].info
                extra.update({"X-Anger": f"{st.get('p', -1):.3f}", "X-Thr": f"{st.get('thr', J_EARLY):.2f}", "X-Mode": st.get("mode", "wait"),
                              "X-Conv": "1" if st["conv"] else "0", "X-Mute": "1" if st["mute"] else "0"})
            if texts:                                                # 받아 적기(한글은 헤더에 못 실어 URL 인코딩)
                extra["X-Ctx"] = quote(json.dumps([{k: j[k] for k in ("offset_ms", "duration_ms", "text", "abuse", "stt_ms")} for j in texts],
                                                  ensure_ascii=False))
            k = SESSIONS[sid].n // (CH // HOP)
            if k % 20 == 1:
                print(f"{time.strftime('%H:%M:%S')} 조각 {k}개째: 처리 {ms:.0f}ms, {voice['name']} 세기 {alpha}", flush=True)
            self._send(200, y.tobytes(), "application/octet-stream", extra)
        except Exception as e:
            self._send(500, str(e).encode(), "text/plain")

    def log_message(self, *a):
        pass


def open_browser(url):
    """BROWSER(브라우저 실행 파일 경로, 예: Aside) → 크롬 → 기본 브라우저 순으로 연다."""
    import subprocess
    cands = [os.environ.get("BROWSER", "")]
    for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("LOCALAPPDATA", "")):
        cands.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for exe in cands:
        if exe and os.path.isfile(exe):
            subprocess.Popen([exe, url]); print(f"브라우저: {exe}", flush=True); return
    webbrowser.open(url)


if __name__ == "__main__":
    url = f"http://localhost:{PORT}"
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"   # 윈도우는 이게 켜져 있으면 예전 서버가 같은 포트를 잡고 있어도 조용히 같이 열린다
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)   # 포트를 먼저 잡은 뒤에 "준비 완료"를 띄운다
    except OSError:
        print(f"⚠ 포트 {PORT}을 이미 다른 프로그램(예전 쿠션 서버 창)이 쓰고 있습니다. 다른 검은 창을 모두 닫고 다시 실행하세요.", flush=True)
        try:
            input("엔터를 누르면 닫힙니다...")
        except EOFError:
            pass
        sys.exit(1)
    if os.environ.get("KAFKA_BOOTSTRAP") and os.environ.get("FOLLOW_DASHBOARD", "1") != "0":
        threading.Thread(target=follow_dashboard, daemon=True).start()
        print(f"대시보드 설정 따르기 켜짐: agent.control의 {AGENT_ID} 설정을 화면 버튼보다 우선", flush=True)
    print(f"준비 완료 → {url} (이 창을 닫으면 서버가 꺼집니다)", flush=True)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: open_browser(url)).start()
    srv.serve_forever()
