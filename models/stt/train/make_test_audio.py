"""받아 적기 확인용 음성 파일 4개 + 정답 글(C:/final/stt/test_audio). 학습에 안 쓴 발화만 이어 붙인다(최종 평가 set119·set571 아님).

1_119실제통화: dev 119 통화 몇 개(통화 순서대로)  2_571상담전화: dev 571 통화 몇 개
3_팀목소리: 팀 녹음 떼어 둔 문장(4명)            4_욕설: setprof 욕 발화
발화 사이 1초 쉼. 정답 파일에 시작 시각(받아 적기 화면의 시각과 거의 같음)과 정답 글.
"""
import collections
import csv
import os
import random

import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF

O = "C:/final/stt/test_audio"
os.makedirs(O, exist_ok=True)
GAP = np.zeros(16000, np.float32)


def load(p):
    x, sr = sf.read(p, dtype="float32", always_2d=True)
    x = x.mean(1)
    if sr != 16000:
        x = AF.resample(torch.from_numpy(x), sr, 16000).numpy()
    return x


def build(name, rows, title):
    parts, lines, t = [], [f"# {title}", "# 시각  정답"], 0.0
    for r in rows:
        x = load(r["path"])
        lines.append(f"{int(t // 60)}:{t % 60:04.1f}  {r['text']}")
        parts += [x, GAP]
        t += (len(x) + len(GAP)) / 16000
    sf.write(f"{O}/{name}.wav", np.concatenate(parts), 16000)
    open(f"{O}/{name}_정답.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(name, len(rows), "발화", f"{t:.0f}초")


def calls(src, sec):
    R = [r for r in csv.DictReader(open("D:/stt_cache/train/dev.csv", encoding="utf-8-sig")) if r["src"] == src]
    by = collections.defaultdict(list)
    for r in R:
        by[r["call"]].append(r)
    out = []
    for c in sorted(by, key=lambda c: -len(by[c])):       # 발화가 많은 통화부터: 대화처럼 이어지게
        out += sorted(by[c], key=lambda r: r["path"])
        if sum(sf.info(r["path"]).duration + 1 for r in out) > sec:
            break
    return out


build("1_119실제통화", calls("119", 120), "119 실제 신고 전화(학습에 안 쓴 통화). 시끄럽고 흥분한 말이 많아 가장 어려움")
build("2_571상담전화", calls("571", 120), "571 상담 전화(학습에 안 쓴 통화)")
T = list(csv.DictReader(open("D:/stt_cache/train/dev_team.csv", encoding="utf-8-sig")))
random.Random(0).shuffle(T)
build("3_팀목소리", sorted(T[:30], key=lambda r: r["call"]), "팀원 4명 녹음 중 학습에 안 쓴 문장(사람별로 모음)")
P = [r for r in csv.DictReader(open("D:/stt_cache/setprof/list.csv", encoding="utf-8-sig")) if r["prof"]]
random.Random(1).shuffle(P)
build("4_욕설", P[:30], "욕이 든 실제 통화 발화(119·571). 욕을 그대로 적는지 보기")
