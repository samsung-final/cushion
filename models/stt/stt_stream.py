"""통화 받아 적기(STT). 고객이 한 말을 덩어리마다 받아 적는다. 욕설 필터가 소리를 끈 말도 글로는 그대로 적는다.

엔진에서 쓰는 법(engine/stream_gpu/server.py, STT=1):
    stt = SttStream(device="cuda")        # 서버 켤 때 한 번. 인터넷 없이 옆 폴더의 Whisper와 stt-v1.pt를 읽음
    call = stt.new_call()                 # 통화마다
    r = call.push(chunk, mute=False, threat=False)   # 0.24초 조각(float32, 16kHz, 3840샘플)마다. 욕설 필터가 이 조각을 껐는지·협박인지
    r["texts"]                            # 지난 push 이후 받아 적기가 끝난 말: [{offset_ms, duration_ms, text, abuse, stt_ms}]
    with stt.busy():  ...0.24초 조각 처리...  # 이 동안 받아 적기는 쉰다(같은 GPU를 나눠 써서 조각이 240ms를 넘지 않게)

말 덩어리 나누기: 조각 음량이 바닥 소음보다 voice_db(12dB) 넘게 크면(또는 묵음 조각이면) 말로 본다. 바닥 소음은 더 조용한
조각이 오면 바로 내리고 올릴 때는 조각마다 0.09dB씩만 올린다(쉬지 않는 긴 말이 바닥이 되지 않게). 말 뒤에 조용한 조각이
end_sil개(3개 = 0.72초) 이어지거나 12초가 되면 끊어서, 앞 조각 pre_ch개(2개 = 0.48초)를 붙여 받아 적는다.
받아 적기: Whisper large-v3-turbo(809M, fp16 1.6GB, 입력 창 30초 → 15초로 줄임) + 팀 미세조정 LoRA(stt-v1.pt), 전화 음질(8kHz)로 깎아서 넣고,
같은 말 되풀이가 나오면 온도를 올려 다시 뽑는다. 별도 스레드에서 돈다.
글은 상담원 화면에만 보낸다(contracts/events.md call.transcript). 학습·평가: models/stt/README.md
"""
import collections
import contextlib
import gzip
import os
import queue
import threading
import time

import numpy as np
import torch
import torchaudio.functional as AF

SR, SEC, CH = 16000, 15, 3840
MIN_RMS = 0.003                      # 말로 볼 최소 음량
MAX_SEC = 12                         # 덩어리 최대 길이(입력 창 15초 안)
FLOOR0, RISE = 0.001, 10 ** (0.09 / 20)
KEEP = 20 * SR                       # 통화마다 원래 소리 보관 길이
BASE = "whisper-large-v3-turbo"      # 원래 Whisper 폴더 이름(build_package.sh가 Hugging Face에서 한 번 받아 둠)


class _Yield:
    """generate()의 글자 하나마다 불림: 그 글자 계산이 GPU에서 끝날 때까지 기다리고, 조각 처리 중이면 끝날 때까지 쉰다."""

    def __init__(self, owner):
        self.o = owner

    def __call__(self, input_ids, scores):
        if self.o.stream is not None:
            self.o.stream.synchronize()
        self.o._wait()
        return scores


class SttStream:
    VERSION = "stt-v1"
    WEIGHTS = "stt-v1.pt"            # 이 파일 옆. LoRA 차이값만(110MB), 원래 Whisper는 처음 한 번 내려받음

    def __init__(self, device="cuda", path=None, model_dir=None, voice_db=12.0, end_sil=3, pre_ch=2):
        from transformers import WhisperForConditionalGeneration, WhisperProcessor
        self.dev, self.dtype = device, torch.float16 if device == "cuda" else torch.float32
        self.voice_db, self.end_sil, self.pre_ch = voice_db, end_sil, pre_ch
        here = os.path.dirname(os.path.abspath(__file__))
        repo = os.path.join(here, "..", "..", "data", "models", "stt")                          # 저장소: data/models/stt/
        dirs = [model_dir] if model_dir else [os.path.join(here, BASE), os.path.join(repo, BASE)]   # 엔진 묶음: 옆 stt/
        self.model_dir = next((os.path.normpath(d) for d in dirs if os.path.isfile(os.path.join(d, "model.safetensors"))), None)
        if not self.model_dir:   # 시연 PC가 켤 때 인터넷에서 받지 않게: 없으면 바로 알림
            raise FileNotFoundError(f"원래 Whisper 폴더가 없음: {dirs}. build_package.sh가 data/models/stt/{BASE}에 받아 둔다")
        self.proc = WhisperProcessor.from_pretrained(self.model_dir, local_files_only=True)
        m = WhisperForConditionalGeneration.from_pretrained(self.model_dir, torch_dtype=self.dtype, local_files_only=True)
        n = SEC * 50                  # 인코더 창 30초 → 15초(학습과 같게): 위치 임베딩 앞쪽만 남김
        enc = m.model.encoder
        w = enc.embed_positions.weight.data[:n].clone()
        enc.embed_positions = torch.nn.Embedding(n, w.shape[1]).to(w.dtype)
        enc.embed_positions.weight.data.copy_(w)
        m.config.max_source_positions = enc.config.max_source_positions = n
        cands = [path] if path else [os.path.join(here, self.WEIGHTS), os.path.join(repo, self.WEIGHTS)]
        self.weights = next((os.path.normpath(c) for c in cands if os.path.isfile(c)), None)
        if path and not self.weights:
            raise FileNotFoundError(f"받아 적기 가중치가 없음: {path}")
        if self.weights:
            self._merge(m, torch.load(self.weights, map_location="cpu", weights_only=True))
        self.model = m.to(device, self.dtype).eval()
        self.stream = torch.cuda.Stream() if device == "cuda" else None
        self._rt = threading.Event()
        self.jobs = queue.Queue()
        threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def _merge(m, ck):
        """LoRA를 가중치에 더함: W += B·A·(alpha/r). peft 없이."""
        mods = dict(m.named_modules())
        s = ck["alpha"] / ck["r"]
        for name, (a, b) in ck["lora"].items():
            w = mods[name].weight
            w.data = (w.data.float() + (b.float() @ a.float()) * s).to(w.dtype)   # 더하기는 fp32로

    @contextlib.contextmanager
    def busy(self):
        """서버가 0.24초 조각을 처리하는 동안 감싼다. 받아 적기는 그동안 다음 계산을 미룬다."""
        self._rt.set()
        try:
            yield
        finally:
            self._rt.clear()

    def _wait(self):
        while self._rt.is_set():
            time.sleep(0.002)

    def new_call(self):
        return SttCall(self)

    def _decode(self, f, **kw):
        # 12/15 시연 방식(test_audio)으로 재 봄: 빔 서치 4개·앞 덩어리 글 힌트 모두 나아지지 않아 매 글자 가장 그럴듯한 하나만 고름
        from transformers import LogitsProcessorList
        self._wait()                                       # 인코더(가장 큰 계산)는 조각 처리가 끝난 직후에 시작
        out = self.model.generate(f, language="ko", task="transcribe", max_new_tokens=200,
                                  logits_processor=LogitsProcessorList([_Yield(self)]), **kw)
        return self.proc.batch_decode(out, skip_special_tokens=True)[0].strip()

    @torch.inference_mode()
    def _one(self, y):
        f = self.proc(y, sampling_rate=SR, return_tensors="pt").input_features[..., : SEC * 100].to(self.dev, self.dtype)
        t = self._decode(f)
        for temp in (0.2, 0.4, 0.6, 0.8, 1.0):   # 같은 말 되풀이(gzip 압축률 > 2.4)면 온도를 올려 다시 뽑는다
            b = t.encode("utf-8")
            if len(b) < 20 or len(b) / len(gzip.compress(b)) <= 2.4:
                break
            torch.manual_seed(0)
            t = self._decode(f, do_sample=True, temperature=temp)
        return t

    def transcribe(self, x):
        """16kHz 소리 → 글. 전화 음질(8kHz)로 깎아 학습과 맞추고, 15초보다 길면 같은 길이로 나눠 이어 붙인다."""
        y = AF.resample(AF.resample(torch.from_numpy(np.ascontiguousarray(x, np.float32)), SR, 8000), 8000, SR).numpy()
        k = int(np.ceil(len(y) / (SEC * SR)))
        step = int(np.ceil(len(y) / k))
        with torch.cuda.stream(self.stream) if self.stream is not None else contextlib.nullcontext():
            t = " ".join(self._one(y[a:a + step]) for a in range(0, len(y), step))
        if self.stream is not None:
            self.stream.synchronize()
        return t

    def _loop(self):
        while True:
            call, job = self.jobs.get()
            t0 = time.perf_counter()
            try:
                text = self.transcribe(job.pop("audio"))
            except Exception as e:   # 받아 적기가 실패해도 통화 처리는 계속
                text = ""
                print(f"받아 적기 실패: {e}", flush=True)
            call.done.append(dict(job, text=text, stt_ms=round((time.perf_counter() - t0) * 1000)))
            self.jobs.task_done()


class SttCall:
    """한 통화의 원래 고객 소리를 말 덩어리로 나눠 받아 적게 보낸다."""

    def __init__(self, stt):
        self.stt, self.raw, self.n = stt, np.zeros(0, np.float32), 0      # n: 통화 시작부터 넣은 샘플 수
        self.floor = FLOOR0
        self.utt, self.mutes, self.sil, self.nv = None, [], 0, 0          # 지금 덩어리 시작, 그 안 묵음 구간, 조용한 조각 수, 말 조각 수
        self.threat = False                                                # 지금 덩어리에 협박 조각이 있었는지
        self.done = collections.deque()                                    # 받아 적기 스레드가 넣고 push()가 꺼냄

    def push(self, chunk, mute=False, threat=False):
        s = self.stt
        a = self.n
        self.raw = np.concatenate([self.raw, chunk])[-KEEP:]
        self.n += len(chunk)
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms > 0:
            self.floor = min(rms, self.floor * RISE)
        voiced = mute or threat or rms > max(MIN_RMS, self.floor * 10 ** (s.voice_db / 20))
        if voiced:
            if self.utt is None:
                self.utt, self.mutes, self.nv, self.threat = max(0, a - s.pre_ch * CH, self.n - len(self.raw)), [], 0, False
            self.sil, self.nv, self.threat = 0, self.nv + 1, self.threat or threat
            if mute:
                if self.mutes and self.mutes[-1][1] == a:
                    self.mutes[-1][1] = self.n
                else:
                    self.mutes.append([a, self.n])
        elif self.utt is not None:
            self.sil += 1
        if self.utt is not None and (self.sil >= s.end_sil or self.n - self.utt >= MAX_SEC * SR):
            if self.nv >= 2 or self.mutes or self.threat:                  # 조각 하나짜리 잡음은 버림
                b = self.utt
                s.jobs.put((self, dict(audio=self.raw[b - self.n + len(self.raw):].copy(), offset_ms=b * 1000 // SR,
                                       duration_ms=(self.n - b) * 1000 // SR,
                                       abuse="threat" if self.threat else "profanity" if self.mutes else None,
                                       mute_ms=[[x * 1000 // SR, y * 1000 // SR] for x, y in self.mutes])))
            self.utt = None
        out = []
        while self.done:
            j = self.done.popleft()
            if j["text"]:
                out.append(j)
        return {"texts": out}


if __name__ == "__main__":
    # 시험: python models/stt/stt_stream.py <wav> [cuda|cpu]  → 엔진처럼 0.24초씩 넣어 받아 적은 말을 시각과 함께 찍는다
    import sys
    import soundfile as sf
    x, sr = sf.read(sys.argv[1], dtype="float32", always_2d=True)
    x = x.mean(1)
    if sr != SR:
        x = AF.resample(torch.from_numpy(x), sr, SR).numpy()
    stt = SttStream(device=sys.argv[2] if len(sys.argv) > 2 else ("cuda" if torch.cuda.is_available() else "cpu"))
    print(f"가중치: {stt.weights or '없음(원래 Whisper)'}", flush=True)
    call, z = stt.new_call(), np.zeros(CH, np.float32)
    show = lambda r: [print(f"{j['offset_ms'] // 60000}:{j['offset_ms'] // 1000 % 60:02d}  {j['text']}", flush=True) for j in r["texts"]]
    for a in range(0, len(x) - CH + 1, CH):
        show(call.push(x[a:a + CH]))
    for _ in range(stt.end_sil):
        show(call.push(z))
    while stt.jobs.unfinished_tasks:                  # 남은 받아 적기가 끝날 때까지
        time.sleep(0.2)
        show(call.push(z))
