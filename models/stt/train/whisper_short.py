"""Whisper 인코더 입력 창을 30초에서 짧게(예: 15초) 줄이는 도구. 발화가 짧아 30초를 다 채울 필요가 없을 때
학습·추론 계산을 줄인다. 위치 임베딩 앞쪽만 쓰고, 멜 특징도 같은 길이로 자른다.

shorten(model, sec): model.config.max_source_positions를 sec*50으로, embed_positions를 앞쪽 sec*50개로 바꾼다.
feats(proc, y, sec): 16kHz 음성 -> 멜 특징 (sec*100 프레임). 음성이 sec보다 길면 None.
"""
import torch


def shorten(model, sec):
    n = int(sec * 50)
    enc = model.model.encoder
    w = enc.embed_positions.weight.data[:n].clone()
    enc.embed_positions = torch.nn.Embedding(n, w.shape[1]).to(w.device, w.dtype)
    enc.embed_positions.weight.data.copy_(w)
    enc.embed_positions.requires_grad_(False)
    model.config.max_source_positions = n
    enc.config.max_source_positions = n
    return model


def feats(proc, y, sec):
    if len(y) > sec * 16000:
        return None
    f = proc.feature_extractor(y, sampling_rate=16000, return_tensors="pt").input_features
    return f[..., : int(sec * 100)]
