"""합성 음성(Edge TTS) 목표 목소리 재료 만들기: 한국어 남·여 음성으로 차분한 문장을 읽혀 16kHz wav로 저장한다.

문장: AI Hub 낭독 라벨(data/full/labels_new/*/*.json의 origin_text) 중 10~50자, 한글 비율 70% 이상.
출력: data/team_rec/tts_m_voice/wav16, tts_f_voice/wav16 에 약 1분짜리 wav(문장 사이 0.3초 쉼).
      앞 30개(약 30분)만 재료로 쓰고 나머지는 extra/로 옮긴다. 재료가 많을수록 조각 찾기가 느려지기 때문.
      재료(pool.pt)는 demo_voice.py가 처음 실행될 때 이 wav들로 만든다.
필요: pip install edge-tts av   (Edge TTS는 인터넷 연결 필요, API 키 없음)

사용법: python models/evc/voice_tts.py [문장 수, 기본 650]
"""
import asyncio
import glob
import json
import os
import random
import re
import shutil
import sys

import av
import edge_tts
import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
DATA = os.path.join(ROOT, "data")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 650
VOICES = {"tts_m": "ko-KR-InJoonNeural", "tts_f": "ko-KR-SunHiNeural"}
KEEP = 30                     # 재료로 쓸 1분짜리 파일 수
RAW = os.path.join(DATA, "team_rec/tts_raw")

txt = []
for p in glob.glob(os.path.join(DATA, "full/labels_new/*/*.json")):
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        continue
    for item in (d if isinstance(d, list) else [d]):
        for s in item.get("sentences", []):
            t = s.get("origin_text", "").strip()
            if 10 <= len(t) <= 50 and len(re.findall("[가-힣]", t)) >= 0.7 * len(t.replace(" ", "")):
                txt.append(t)
txt = sorted(set(txt)); random.Random(0).shuffle(txt); txt = txt[:N]
print(f"문장 {len(txt)}개", flush=True)

sem = asyncio.Semaphore(6)


async def one(key, voice, i, t):
    p = f"{RAW}/{key}/{i:04d}.mp3"
    if os.path.exists(p) and os.path.getsize(p) > 1000:
        return
    async with sem:
        err = None
        for _ in range(3):
            try:
                await edge_tts.Communicate(t, voice).save(p); return
            except Exception as e:
                err = e; await asyncio.sleep(2)
        print(f"실패 {key} {i}: {err}", flush=True)


async def generate():
    for key, voice in VOICES.items():
        os.makedirs(f"{RAW}/{key}", exist_ok=True)
        await asyncio.gather(*(one(key, voice, i, t) for i, t in enumerate(txt)))


def decode(p):
    c = av.open(p); s = c.streams.audio[0]
    x = np.concatenate([f.to_ndarray().astype(np.float32).mean(0) if f.format.is_planar else f.to_ndarray().astype(np.float32).reshape(-1)
                        for f in c.decode(audio=0)])
    if np.abs(x).max() > 1.5:
        x = x / 32768.0
    return AF.resample(torch.from_numpy(x), s.rate, 16000).numpy()


asyncio.run(generate())
gap = np.zeros(4800, np.float32)
for key in VOICES:
    O = os.path.join(DATA, f"team_rec/{key}_voice/wav16"); os.makedirs(O, exist_ok=True)
    buf, n = [], 0
    for p in sorted(glob.glob(f"{RAW}/{key}/*.mp3")):
        buf += [decode(p), gap]
        if sum(map(len, buf)) >= 60 * 16000:
            sf.write(f"{O}/t{n:02d}.wav", np.concatenate(buf), 16000); buf, n = [], n + 1
    if buf:
        sf.write(f"{O}/t{n:02d}.wav", np.concatenate(buf), 16000); n += 1
    E = os.path.join(os.path.dirname(O), "extra"); os.makedirs(E, exist_ok=True)
    for k in range(KEEP, n):
        shutil.move(f"{O}/t{k:02d}.wav", f"{E}/t{k:02d}.wav")
    print(f"{key}: 1분짜리 파일 {n}개 중 {min(n, KEEP)}개를 재료로", flush=True)
