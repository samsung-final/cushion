"""보코더 기계음 없이 화난 목소리 누그러뜨리기 시험(학습 없음).

A. 대역별 음량 옮기기: 변환 모델+보코더 출력에서 '대역별·시간별 음량 변화'만 뽑아(주파수·시간으로 부드럽게 한 비율)
   원래 녹음의 STFT 크기에 곱한다. 위상·성대 떨림은 원래 녹음 그대로라 보코더 기계음이 원리상 없다. 음높이는 안 바뀜.
B. 신호 처리: 큰 소리 압축 + 2~5kHz 날카로움 낮추기 + 음높이 낮추기(평소 목소리 음높이 쪽으로).
A+B: A 뒤에 음높이만 낮추기.

사용법: python models/evc/archive/soften_dsp.py   (조원 녹음 17~20번 화남 → samples/listen_ko/기계음_새방법/)
"""
import os
import sys

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

sys.argv = sys.argv[:1]
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]   # archive/ 와 위 evc/(train·judge·demo_web)
import demo_web as D  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # 저장소 맨 위(data/가 있는 곳)
SR, NFFT, HOP = 16000, 512, 128
WIN = torch.hann_window(NFFT)
D.cv.load_state_dict(torch.load(os.path.join(ROOT, "data/models/converter_ko_team2/converter_ko.pt")))


def stft(w):
    return torch.stft(torch.as_tensor(w, dtype=torch.float32), NFFT, HOP, window=WIN, return_complex=True)


def smooth_env(mag, f_bins=9, t_frames=5):
    """크기 스펙트럼의 대략적인 모양(포락선): 주파수 약 280Hz, 시간 약 40ms 폭으로 평균."""
    m = mag[None, None]
    m = torch.nn.functional.avg_pool2d(torch.nn.functional.pad(m, (t_frames // 2, t_frames // 2, f_bins // 2, f_bins // 2), mode="replicate"),
                                       (f_bins, t_frames), 1)
    return m[0, 0]


def transfer(x, y, lo_db=-15.0, hi_db=4.0):
    """A: y(변환 결과)의 대역별 음량 변화를 x(원래 녹음)에 입힌다."""
    X, Y = stft(x), stft(y)
    T = min(X.shape[1], Y.shape[1]); X, Y = X[:, :T], Y[:, :T]
    g = smooth_env(Y.abs() + 1e-5) / smooth_env(X.abs() + 1e-5)
    g = g.clamp(10 ** (lo_db / 20), 10 ** (hi_db / 20))
    out = torch.istft(X * g, NFFT, HOP, window=WIN, length=len(x)).numpy()
    return out


def compress(w, thr_db=-22.0, ratio=3.0):
    """큰 소리만 줄이는 압축기(20ms 단위, 앞뒤로 부드럽게)."""
    fr = 320; n = len(w) // fr + 1
    rms = np.array([np.sqrt(np.mean(w[i * fr:(i + 1) * fr] ** 2) + 1e-10) for i in range(n)])
    db = 20 * np.log10(rms)
    gain_db = np.where(db > thr_db, (thr_db - db) * (1 - 1 / ratio), 0.0)
    gain_db = np.convolve(gain_db, np.ones(5) / 5, "same")
    g = np.repeat(10 ** (gain_db / 20), fr)[: len(w)]
    return w * g


def dsp(w, semitones):
    w = compress(w)
    t = torch.as_tensor(w, dtype=torch.float32)
    t = AF.equalizer_biquad(t, SR, 3200.0, -5.0, Q=0.8)          # 날카로운 대역 낮추기
    if semitones:
        t = AF.pitch_shift(t[None], SR, semitones)[0]
    return t.numpy()


def f0(w):
    f = AF.detect_pitch_frequency(torch.as_tensor(w), SR, frame_time=0.02, win_length=15, freq_low=60, freq_high=500).numpy()
    hop = len(w) // len(f); e = np.array([np.mean(w[i * hop:(i + 1) * hop] ** 2) for i in range(len(f))])
    return float(np.median(f[e > e.max() * 10 ** -2.5]))


def level(w, ref):
    """출력 크기를 원래 녹음과 비슷하게(최대값 기준) 맞춘다."""
    return w * (np.abs(ref).max() / (np.abs(w).max() + 1e-9))


if __name__ == "__main__":
    out = os.path.join(ROOT, "samples/listen_ko/기계음_새방법"); os.makedirs(out, exist_ok=True)
    for who, kr in (("kim", "김정찬"), ("choi", "최현서")):
        W = os.path.join(ROOT, f"data/team_rec/{who}/wav16")
        calm_f0 = np.median([f0(sf.read(f"{W}/{who}_{i:02d}_neu.wav", dtype="float32")[0]) for i in (1, 2)])   # 평소 목소리(통화 첫 2문장)
        for i in range(17, 21):
            x = sf.read(f"{W}/{who}_{i}_ang.wav", dtype="float32")[0]
            _, y, *_ = D.convert(x, False, False)
            st = float(np.clip(12 * np.log2(calm_f0 / f0(x)), -4, 0))     # 평소 음높이까지, 최대 4음
            a = transfer(x, y)
            outs = {"0_원본_화남": x, "1_기존_보코더변환": y, "2_A_대역별음량옮기기": level(a, x),
                    "3_B_신호처리": level(dsp(x, st), x), "4_A+음높이": level(AF.pitch_shift(torch.as_tensor(a)[None], SR, st)[0].numpy(), x)}
            for k, v in outs.items():
                sf.write(os.path.join(out, f"{kr}_{i}_{k}.wav"), np.clip(v, -1, 1), SR)
            print(f"{kr} {i}: 음높이 {f0(x):.0f}Hz → 평소 {calm_f0:.0f}Hz, {st:+.1f}음", flush=True)
