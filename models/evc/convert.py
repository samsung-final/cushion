"""검증용 배우(학습에 안 쓴 9명)의 화난 음성을 변환하고, 감정 인식 모델로 채점하고, 블라인드 청취 파일을 만든다.

사용법: python models/evc/convert.py ~/data/cremad_feats models/evc/model.pt models/evc/judge.pt samples/evc

비교는 모두 같은 보코더를 거친 소리끼리 한다. 원본 wav와 비교하면 보코더 음질 차이가 섞이기 때문이다.
  angry      화난 특징을 그대로 보코더에 넣은 것 (기준)
  converted  변환 모델을 거친 것 (실시간 구조에 넣을 후보)
  snapped    변환 결과를 그 배우의 다른 문장 차분한 특징에 kNN으로 붙인 것 (음질 참고용, 실제 통화에선 고객의 차분한 녹음이 없다)
  neutral    같은 문장을 차분하게 말한 실제 녹음 (목표치)
"""
import csv
import random
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import torch.nn.functional as F
from judge import Judge, embed
from train import Converter, is_val, load_pairs

SR = 16000
TARGET = 10 ** (-23 / 20)
VARIANTS = ["angry", "converted", "snapped", "neutral"]


def loudness_matched(x):
    # 볼륨 차이가 "덜 화남"으로 착각되지 않게 말소리 크기를 똑같이 맞춘다
    n = int(0.02 * SR)
    r = np.sqrt((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(1))
    y = x * TARGET / np.sqrt((r[r > r.max() * 0.1] ** 2).mean())
    return y / max(1.0, np.abs(y).max() / 0.98)


def snap(q, pool, k=4):
    sim = F.normalize(q, dim=1) @ F.normalize(pool, dim=1).T
    return pool[sim.topk(k, dim=1).indices].mean(1)


def main():
    feat_dir, model_path, judge_path, out = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    (out / "all").mkdir(parents=True, exist_ok=True)
    (out / "blind").mkdir(parents=True, exist_ok=True)

    knn_vc = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    model = Converter()
    model.load_state_dict(torch.load(model_path))
    model.eval()
    judge = Judge(torch.zeros(1024), torch.ones(1024))
    judge.load_state_dict(torch.load(judge_path))

    val = [p for p in load_pairs(feat_dir) if is_val(p[0])]
    scores = {v: [] for v in VARIANTS}
    rows = []
    for actor, sent, ang_p, neu_p in val:
        ang, neu = torch.load(ang_p), torch.load(neu_p)
        pool = torch.cat([torch.load(p) for p in feat_dir.glob(f"{actor}_*_NEU_XX.pt") if sent not in p.stem])
        with torch.no_grad():
            conv = model(ang[None])[0]
        feats = {"angry": ang, "converted": conv, "snapped": snap(conv, pool), "neutral": neu}
        row = {"clip": f"{actor}_{sent}"}
        for v, f in feats.items():
            wav = loudness_matched(knn_vc.vocode(f[None])[0].numpy())
            path = out / "all" / f"{actor}_{sent}__{v}.wav"
            sf.write(path, wav, SR)
            with torch.no_grad():
                p_ang = judge(embed(knn_vc.wavlm, wav)).item()
            scores[v].append(p_ang)
            row[v] = round(p_ang, 3)
        rows.append(row)
        print(row, flush=True)

    with open(out / "scores.csv", "w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=["clip"] + VARIANTS)
        w.writeheader()
        w.writerows(rows)
    print("\n분노 확률 평균 (낮을수록 덜 화남), 검증 클립", len(rows), "개")
    for v in VARIANTS:
        print(f"  {v:10s} {np.mean(scores[v]):.3f}")
    conv_lower = np.mean([r["converted"] < r["angry"] for r in rows])
    print(f"  converted가 angry보다 낮게 나온 클립 비율 {conv_lower:.0%}")

    # 블라인드 청취: 배우마다 2개씩, A/B 순서를 무작위로 섞고 정답은 key.csv에만 적는다
    random.seed(0)
    picks = []
    for actor in sorted({r["clip"].split("_")[0] for r in rows}):
        picks += random.sample([r["clip"] for r in rows if r["clip"].startswith(actor)], 2)
    with open(out / "blind" / "key.csv", "w", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(["번호", "A", "B"])
        for i, clip in enumerate(picks, 1):
            order = random.sample(["angry", "converted"], 2)
            for side, v in zip("AB", order):
                (out / "blind" / f"{i:02d}_{side}.wav").write_bytes((out / "all" / f"{clip}__{v}.wav").read_bytes())
            w.writerow([f"{i:02d}"] + order)

    # 실시간 가능성: 1초 분량 기준 단계별 CPU 처리 시간
    wav = torch.randn(1, SR) * 0.1
    t = time.time(); f = knn_vc.wavlm.extract_features(wav, output_layer=6)[0][0]; t_enc = time.time() - t
    t = time.time(); c = model(f[None]); t_conv = time.time() - t
    t = time.time(); knn_vc.vocode(c); t_voc = time.time() - t
    print(f"\n1초 음성 처리 시간(CPU): WavLM {t_enc:.3f}s, 변환 {t_conv:.3f}s, 보코더 {t_voc:.3f}s")


if __name__ == "__main__":
    main()
