"""평가 스크립트들이 같이 쓰는 함수: 전화 음질 변환, 글자 오류율."""
import re

import torch
import torchaudio.functional as AF


def phone(x, sr):
    """판별기와 같은 전화 음질(8kHz·300~3400Hz·μ-law)."""
    x = torch.as_tensor(x, dtype=torch.float32)
    x = AF.resample(x, sr, 8000) if sr != 8000 else x
    x = AF.lowpass_biquad(AF.highpass_biquad(x, 8000, 300.0), 8000, 3400.0)
    x = x / (x.abs().max() + 1e-6) * 0.9
    return AF.resample(AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256), 8000, 16000).numpy()


def cer(ref, hyp):
    """글자 오류율(한글·숫자만). Whisper가 짧은 말을 반복 출력하면 수십 배가 되므로 100%로 자른다."""
    norm = lambda t: re.sub(r"[^가-힣0-9]", "", t)
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return min(1.0, d[len(h)] / max(1, len(r)))
