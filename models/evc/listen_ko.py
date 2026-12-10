"""한국어 변환 블라인드 청취 시험: 세트 만들기(make)와 채점(score).

ETRI 시험 화자 5명(26~30번, 학습에 안 씀)의 서로 다른 분노 문장 20개를 전화 음질로 넣고,
  O: 원본(전화 음질) / A60·A80·A100: 기존 변환 모델 + GAN 7000 보코더, 변환 세기 60·80·100%
네 조건으로 만든다. 듣는 사람이 같은 문장을 두 번 들으면 내용을 외워 받아쓰기가 쉬워지므로,
청취자마다 문장은 한 번씩만 듣고 조건은 4×4 라틴 방격으로 돌린다(청취자 4명이면 문장마다 네 조건이 한 번씩).
변환 결과도 전화 음질로 맞춰 '음질 차이'로 원본을 알아채지 못하게 한다(판별기·받아쓰기 평가와 같은 처리).

사용법
  python models/evc/listen_ko.py make  <출력폴더>      # 청취자별 폴더(음성 20개 + 응답지.csv) + key.csv(나눠 주지 않음)
  python models/evc/listen_ko.py score <출력폴더>      # 청취자별 폴더의 응답지.csv를 모아 조건별로 채점
"""
import csv
import os
import random
import re
import sys

import numpy as np
import soundfile as sf
import torch

sys.path.insert(0, os.path.dirname(__file__))
from eval_ko_utils import cer, phone  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # 저장소 맨 위(data/가 있는 곳)
DATA = os.path.join(ROOT, "data")
CONDS = ["O", "A60", "A80", "A100"]
ALPHA = {"A60": 0.6, "A80": 0.8, "A100": 1.0}
N_LIST = 4
HEAD = ["번호", "들은 문장(받아쓰기)", "화난 정도(1~5)", "자연스러움(1~5)", "메모"]


def make(out):
    import json
    from train import Converter

    knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    HUB = os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"); sys.path.insert(0, HUB)
    from hifigan.models import Generator
    from hifigan.utils import AttrDict
    g = Generator(AttrDict(json.load(open(os.path.join(HUB, "hifigan/config_v1_wavlm.json")))))
    g.load_state_dict(torch.load(os.path.join(DATA, "models/vocoder_gan/g_gan7000.pt"), map_location="cpu")["generator"])
    g.remove_weight_norm(); knn.hifigan.load_state_dict(g.state_dict()); knn.hifigan.eval()
    model = Converter(); model.load_state_dict(torch.load(os.path.join(DATA, "models/converter_ko/converter_ko.pt"))); model.eval()

    test = torch.load(os.path.join(DATA, "models/converter_ko/aligned_ko.pt"), mmap=True)["test"]
    ref = lambda d: open(d["ang"][:-4] + ".txt", "rb").read().decode("cp949").strip()
    sents = sorted({ref(d) for d in test})                       # 서로 다른 문장 20개
    spks = sorted({d["spk"] for d in test})
    pick = []                                                     # 문장마다 화자 하나(화자당 4문장)
    for i, s in enumerate(sents):
        sp = spks[i % len(spks)]
        pick.append(next(d for d in test if d["spk"] == sp and ref(d) == s))

    clips = {}                                                    # (문장 번호, 조건) → 음성
    for i, d in enumerate(pick):
        raw = phone(sf.read(d["ang"], dtype="float32")[0], 16000)
        clips[i, "O"] = raw
        x = knn.get_features(torch.tensor(raw)).clone()[None]
        with torch.inference_mode():
            y = model(x)
            for c, a in ALPHA.items():
                clips[i, c] = phone(knn.vocode(x + a * (y - x)).squeeze().numpy(), 16000)
        print(f"{i + 1}/{len(pick)} {d['spk']} '{sents[i]}'", flush=True)

    random.seed(0)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "key.csv"), "w", newline="", encoding="utf-8-sig") as fk:
        wk = csv.writer(fk); wk.writerow(["청취자", "번호", "조건", "화자", "정답 문장"])
        for L in range(N_LIST):
            order = list(range(len(pick))); random.shuffle(order)
            d_out = os.path.join(out, f"청취자{L + 1}")
            os.makedirs(d_out, exist_ok=True)
            with open(os.path.join(d_out, "응답지.csv"), "w", newline="", encoding="utf-8-sig") as fa:
                wa = csv.writer(fa); wa.writerow(HEAD)
                for n, i in enumerate(order, 1):
                    c = CONDS[(i + L) % len(CONDS)]
                    sf.write(os.path.join(d_out, f"{n:02d}.wav"), clips[i, c], 16000)
                    wa.writerow([f"{n:02d}", "", "", "", ""])
                    wk.writerow([L + 1, f"{n:02d}", c, pick[i]["spk"], sents[i]])
    print("완료:", out)


def score(out):
    key = {(r["청취자"], r["번호"]): r for r in csv.DictReader(open(os.path.join(out, "key.csv"), encoding="utf-8-sig"))}
    res = {c: dict(cer=[], ang=[], nat=[]) for c in CONDS}
    for L in range(1, N_LIST + 1):
        p = os.path.join(out, f"청취자{L}", "응답지.csv")
        if not os.path.exists(p):
            continue
        for r in csv.DictReader(open(p, encoding="utf-8-sig")):
            k = key[str(L), r["번호"].strip().zfill(2)]; c = k["조건"]   # 엑셀이 01을 1로 저장함
            if r[HEAD[1]].strip():
                res[c]["cer"].append(cer(k["정답 문장"], r[HEAD[1]]))
            for col, name in ((HEAD[2], "ang"), (HEAD[3], "nat")):
                if re.fullmatch(r"[1-5]", r[col].strip()):
                    res[c][name].append(int(r[col]))
    print("조건      받아 적은 문장 수 | 받아쓰기 정확(오류율 10% 이하) | 평균 오류율 | 화난 정도 | 자연스러움")
    for c in CONDS:
        v = res[c]
        if not v["cer"]:
            continue
        print(f"{c:6s} {len(v['cer']):4d} | {np.mean([e <= .1 for e in v['cer']]):5.0%} | {np.mean(v['cer']):5.1%}"
              f" | {np.mean(v['ang']) if v['ang'] else float('nan'):.2f} | {np.mean(v['nat']) if v['nat'] else float('nan'):.2f}")


if __name__ == "__main__":
    {"make": make, "score": score}[sys.argv[1]](sys.argv[2])
