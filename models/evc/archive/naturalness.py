"""기계음 자동 지표 후보 두 가지를 비교 클립에 매긴다.

1) UTMOS(음성 자연스러움 예측 모델, 1~5): 12/7 확인 결과 귀와 맞지 않음(깨끗한 '보코더만_영어'가 가장 낮음). 참고용.
2) 왕복 불일치(roundtrip): 보코더에 넣은 WavLM 특징 f와, 나온 소리에서 다시 뽑은 특징 f'의 프레임별 코사인 거리 평균.
   보코더가 소리로 '그대로 실현할 수 있는' 특징이면 작고, 실제 목소리에 없는 뭉개진 특징이면 크다.
   여기서는 클립만 있으므로 같은 화자 번호의 조건끼리가 아니라, 변환 과정을 다시 돌려 f를 만든다(conv_clips 설정과 같음).

사용법: python models/evc/archive/naturalness.py roundtrip   → 기계음_출처확인과 같은 5문장, 조건별 왕복 불일치
       python models/evc/archive/naturalness.py converters <변환모델.pt ...>  → 검증 화자로 변환 모델 비교(GAN7000)
       python models/evc/archive/naturalness.py utmos <wav 폴더>
"""
import glob
import json
import os
import sys
from collections import defaultdict

import numpy as np
import soundfile as sf
import torch
import torch.nn.functional as F

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # 저장소 맨 위(data/가 있는 곳)
DATA = os.path.join(ROOT, "data")
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]   # archive/ 와 위 evc/(train·judge·demo_web)


def utmos_folder(folder):
    predictor = torch.hub.load("tarepan/SpeechMOS:v1.2.0", "utmos22_strong", trust_repo=True).eval()
    scores = defaultdict(list)
    for p in sorted(glob.glob(os.path.join(folder, "*.wav"))):
        w, sr = sf.read(p, dtype="float32")
        with torch.inference_mode():
            scores[os.path.basename(p)[:-4].split("_", 1)[1]].append(predictor(torch.as_tensor(w)[None], sr).item())
    for c, v in scores.items():
        print(f"{c:28s} {np.mean(v):.2f}")


def load_vocoder(knn, path):
    from hifigan.models import Generator
    from hifigan.utils import AttrDict
    hub = os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master")
    g = Generator(AttrDict(json.load(open(os.path.join(hub, "hifigan/config_v1_wavlm.json")))))
    g.load_state_dict(torch.load(path, map_location="cpu")["generator"]); g.remove_weight_norm(); g.eval()
    return g.state_dict()


def roundtrip_gap(knn, f):
    """f: (1, T, D) → 보코더 → 소리 → 특징 f'. 프레임별 (1 − 코사인) 평균."""
    w = knn.vocode(f).squeeze()
    g = knn.get_features(w)
    T = min(len(g), f.shape[1])
    return (1 - F.cosine_similarity(f[0, :T], g[:T], dim=-1)).mean().item()


def roundtrip():
    from eval_ko_utils import phone
    from train import Converter
    knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    sys.path.insert(0, os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"))
    vocs = {"영어": {k: v.clone() for k, v in knn.hifigan.state_dict().items()},
            "GAN7000": load_vocoder(knn, os.path.join(DATA, "models/vocoder_gan/g_gan7000.pt")),
            "새보코더": load_vocoder(knn, os.path.join(DATA, "models/vocoder_conv/g_ko_best.pt"))}
    model = Converter(); model.load_state_dict(torch.load(os.path.join(DATA, "models/converter_ko/converter_ko.pt"))); model.eval()
    test = torch.load(os.path.join(DATA, "models/converter_ko/aligned_ko.pt"), mmap=True)["test"]
    pick, seen = [], set()
    for d in test:
        if d["spk"] not in seen:
            seen.add(d["spk"]); pick.append(d)
    res = defaultdict(list)
    with torch.inference_mode():
        for d in pick:
            x = knn.get_features(torch.tensor(phone(sf.read(d["ang"], dtype="float32")[0], 16000))).clone()[None]
            y = model(x); a80 = x + 0.8 * (y - x)
            for vn, sd in vocs.items():
                knn.hifigan.load_state_dict(sd)
                res[f"보코더만_{vn}"].append(roundtrip_gap(knn, x))
                res[f"변환80_{vn}"].append(roundtrip_gap(knn, a80))
    for c, v in res.items():
        print(f"{c:18s} {np.mean(v):.4f}  (", " ".join(f"{s:.3f}" for s in v), ")", flush=True)


def converters(paths, n_per_spk=4, alpha=0.8):
    """변환 모델 여러 개를 GAN7000 보코더로 비교한다. 검증 화자(ETRI 21~25번)만 쓴다(시험 화자는 최종 평가 한 번에만).
    왕복 불일치: 낮을수록 보코더가 소리로 실현할 수 있는 특징. 변환량(1 − 코사인(입력, 변환)): 너무 작아지면 변환을 안 하는 쪽으로
    무너진 것이니 왕복 불일치와 함께 본다."""
    from eval_ko_utils import phone
    from train import Converter
    knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    sys.path.insert(0, os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"))
    knn.hifigan.load_state_dict(load_vocoder(knn, os.path.join(DATA, "models/vocoder_gan/g_gan7000.pt")))
    val = torch.load(os.path.join(DATA, "models/converter_ko/aligned_ko.pt"), mmap=True)["val"]
    pick, cnt = [], defaultdict(int)
    for d in val:
        if d["spk"].startswith("etri") and cnt[d["spk"]] < n_per_spk:
            cnt[d["spk"]] += 1; pick.append(d)
    xs = [knn.get_features(torch.tensor(phone(sf.read(d["ang"], dtype="float32")[0], 16000))).clone()[None] for d in pick]
    with torch.inference_mode():
        base = np.mean([roundtrip_gap(knn, x) for x in xs])
    print(f"검증 화자 {len(cnt)}명 {len(pick)}문장, 변환 세기 {alpha} | 변환 안 함(보코더만) 왕복 불일치 {base:.4f}", flush=True)
    for p in paths:
        m = Converter(); m.load_state_dict(torch.load(p)); m.eval()
        gaps, moves = [], []
        with torch.inference_mode():
            for x in xs:
                a = x + alpha * (m(x) - x)
                gaps.append(roundtrip_gap(knn, a)); moves.append((1 - F.cosine_similarity(x[0], a[0], dim=-1)).mean().item())
        print(f"{os.path.relpath(p, DATA):48s} 왕복 불일치 {np.mean(gaps):.4f} | 변환량 {np.mean(moves):.4f}", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "roundtrip":
        roundtrip()
    elif sys.argv[1] == "converters":
        converters(sys.argv[2:])
    else:
        utmos_folder(sys.argv[2])
