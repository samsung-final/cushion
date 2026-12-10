"""쿠션 실시간 변환 서버 (단독 실행판, 그래픽카드 지원).

화난 목소리 → 미리 등록한 조원의 차분한 목소리. 0.24초 조각마다 WavLM → 변환 모델(세기) → 평균 맞추기
→ 목표 목소리 녹음에서 가장 비슷한 실제 조각 4개 평균(kNN 매칭) → 보코더 → 20ms 겹쳐 잇기.
models/evc/demo_stream.py와 같은 계산(그 파일에서 모델·화면만 떼어 냄). 입력은 마이크 또는 크롬/엣지 탭 소리(Meet 통화).

실행: 실행.bat 더블클릭 (처음 한 번은 설치·모델 내려받기로 10~20분)
환경 변수: DEVICE(cuda/cpu, 기본 자동), CTX_SEC(WavLM 앞쪽 문맥, 기본 GPU 3초·CPU 1초), PORT(기본 7862)
"""
import json
import os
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
SR, CH, HOP, CTX, CV_CTX, XF, K, N0 = 16000, 3840, 320, 8, 32, 320, 4, 100
WIN = int(float(os.environ.get("CTX_SEC", 3 if DEVICE == "cuda" else 1)) * SR)
PORT = int(os.environ.get("PORT", 7862))
NAMES = {"kim": "김정찬", "choi": "최현서", "bang": "방현수", "cha": "차희성", "tts_m": "TTS 남성(인준)", "tts_f": "TTS 여성(선희)"}
FADE = np.linspace(0, 1, XF, dtype=np.float32)
if DEVICE == "cpu":
    torch.set_num_threads(int(os.environ.get("THREADS", 4)))


class CausalConv(nn.Conv1d):
    def forward(self, x):
        return super().forward(F.pad(x, ((self.kernel_size[0] - 1) * self.dilation[0], 0)))


class Converter(nn.Module):
    """models/evc/train.py의 변환 모델과 같은 구조(미래 프레임을 보지 않음, 입력에 변화량만 더함)."""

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

    def __init__(self):
        self.buf = np.zeros(WIN, np.float32)
        self.hist = torch.zeros(0, 1024, device=DEVICE); self.vhist = torch.zeros(0, 1024, device=DEVICE); self.held = None
        self.acc, self.n, self.on, self.last = torch.zeros(1024, device=DEVICE), 0, 1.0, time.time()

    def step(self, chunk, voice, alpha, match_mean, enabled):
        self.buf = np.concatenate([self.buf, chunk])[-WIN:]
        with torch.inference_mode():
            f = knn.get_features(torch.as_tensor(self.buf))[-CH // HOP:]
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
        seg = self.buf[len(self.buf) - len(v) - XF:len(self.buf) - XF]
        self.last = time.time()
        return (v if self.on >= 1 else (1 - self.on) * seg + self.on * v).astype(np.float32)


LOCK, SESSIONS = threading.Lock(), {}
_w = Stream()                                             # 첫 조각이 느리지 않게 미리 한 번 돌려 둠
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
                    del SESSIONS[k]
                sid = uuid.uuid4().hex; SESSIONS[sid] = Stream()
                print("새 세션 시작", flush=True)
                self._send(200, json.dumps({"sid": sid}).encode(), "application/json"); return
            sid = self.path.split("sid=")[-1]
            chunk = np.frombuffer(raw, dtype=np.float32)
            if sid not in SESSIONS or len(chunk) != CH:
                self._send(400, b"bad request", "text/plain"); return
            voice = VOICES.get(self.headers.get("X-Voice"), next(iter(VOICES.values())))
            alpha = float(np.clip(float(self.headers.get("X-Alpha", 0)), 0.0, 0.8))
            t0 = time.perf_counter()
            with LOCK:
                y = SESSIONS[sid].step(chunk, voice, alpha, self.headers.get("X-Mean", "1") == "1", self.headers.get("X-On", "1") == "1")
            ms = (time.perf_counter() - t0) * 1000
            k = SESSIONS[sid].n // (CH // HOP)
            if k % 20 == 1:
                print(f"{time.strftime('%H:%M:%S')} 조각 {k}개째: 처리 {ms:.0f}ms, {voice['name']} 세기 {alpha}", flush=True)
            self._send(200, y.tobytes(), "application/octet-stream", {"X-Ms": f"{ms:.0f}"})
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
    print(f"준비 완료 → {url} (이 창을 닫으면 서버가 꺼집니다)", flush=True)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: open_browser(url)).start()
    srv.serve_forever()
