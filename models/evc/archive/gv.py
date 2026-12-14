"""변화 폭 보정(global variance, GV) 후처리: 변환 출력이 시간 축으로 밋밋해지는 것(기계음 원인 후보)을 되돌린다.

12/7 측정: 실제 중립 녹음의 시간 축 변화 폭(차원별 표준편차 평균) 2.43, 변환 출력 1.85(−24%).
방법: 차원별 배율 r_d = 평균(실제 정렬 목표의 std_d) / 평균(변환 출력의 std_d)을 학습 쌍에서 한 번 구해 두고,
     a' = μ + (a − μ) · (1 + k·(r − 1))   (μ: 발화 평균, k: 보정 세기 0~1).
     학습이 필요 없다. 실시간에서는 μ를 지난 구간 이동 평균으로 바꿔 쓸 수 있다.

사용법
  python models/evc/archive/gv.py fit  <변환모델.pt> <배율 저장 .pt>            # 학습 쌍 300개로 배율 계산
  python models/evc/archive/gv.py eval <변환모델.pt> <배율.pt>                   # 검증 화자: k별 왕복 불일치·변환량·변화 폭
  python models/evc/archive/gv.py clips <변환모델.pt> <배율.pt> <출력폴더> k...   # 시험 5문장 클립(GAN7000)
"""
import os
import random
import sys

import numpy as np
import soundfile as sf
import torch
import torch.nn.functional as F

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]   # archive/ 와 위 evc/(train·judge·demo_web)
from train import Converter  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # 저장소 맨 위(data/가 있는 곳)
DATA = os.path.join(ROOT, "data")
ALPHA = 0.8


def gv(a, r, k, speech=None):
    """a: (T, D) 변환 특징, r: (D,) 배율, k: 보정 세기.
    speech: (T,) bool, 말소리 프레임. 주면 평균은 말소리 구간으로만 내고 무음 프레임은 보정하지 않는다
    (12/7 청취: 전부 보정하면 말 시작 전 무음 부분이 과하게 늘어 도입부에 기계음)."""
    if speech is None or speech.sum() < 2:
        mu = a.mean(0, keepdim=True)
        return mu + (a - mu) * (1 + k * (r - 1))
    mu = a[speech].mean(0, keepdim=True)
    out = mu + (a - mu) * (1 + k * (r - 1))
    return torch.where(speech[:, None], out, a)


def gv_self(a, x, k, speech, ramp=8, rmax=1.6):
    """화자 본인 기준 보정: 배율을 학습 데이터(81%가 한 화자) 대신 이 발화의 입력 x에서 구한다
    (r_d = 말소리 구간 std(x)_d / std(a)_d, 1~rmax로 제한). 12/7 청취: 전역 배율은 5번 화자 목소리를 바꿔 놓았다.
    무음↔말소리 경계는 ramp 프레임에 걸쳐 서서히 바꾼다(경계에서 특징이 뚝 바뀌어 1초 부근 기계음)."""
    s = speech if speech.sum() >= 2 else torch.ones_like(speech)
    r = (x[s].std(0) / a[s].std(0).clamp(min=1e-6)).clamp(1.0, rmax)
    mu = a[s].mean(0, keepdim=True)
    out = mu + (a - mu) * (1 + k * (r - 1))
    w = s.float()[None, None]
    w = F.avg_pool1d(F.pad(w, (ramp // 2, ramp - ramp // 2 - 1), mode="replicate"), ramp, 1)[0, 0]   # 부드러운 가중치
    return a + w[:, None] * (out - a)


def warm_convert(m, x, warm=32):
    """변환 모델은 과거 프레임만 보는데 문장 맨 앞에서는 과거를 0으로 채운다(수용 영역 약 31프레임 ≈ 0.6초).
    첫 프레임을 warm번 반복해 앞에 붙여 돌리고 그 부분은 버린다(12/7 청취: 시작할 때 지지직)."""
    xp = torch.cat([x[:1].expand(warm, -1), x])
    return m(xp[None])[0, warm:]


def keep_mean(a, x, speech, beta=0.5):
    """말소리 구간의 발화 평균(음색이 많이 담기는 성분)을 입력 쪽으로 beta만큼 되돌린다.
    12/7: 5번 화자는 변환 후 화자 유사도 0.91(실제 차분한 본인 녹음은 0.94)로, 변환이 음색을 끌고 감."""
    s = speech if speech.sum() >= 2 else torch.ones_like(speech)
    return a + beta * (x[s].mean(0, keepdim=True) - a[s].mean(0, keepdim=True))


def silence_gate(a, x, speech, ramp=8):
    """무음 프레임은 변환하지 않고 입력 특징 x를 그대로 쓴다(경계는 ramp 프레임에 걸쳐 섞음).
    12/7 측정: 변환을 거친 모든 버전에서 말 시작 전 0.6초 에너지가 원본보다 1~5dB 커짐(보코더만은 0 이하) →
    변환 모델이 무음에도 무언가를 만들어 지지직 소리가 남."""
    w = speech.float()[None, None]
    w = F.avg_pool1d(F.pad(w, (ramp // 2, ramp - ramp // 2 - 1), mode="replicate"), ramp, 1)[0, 0]
    return x + w[:, None] * (a - x)


def speech_frames(wav, T, hop=320, floor_db=35.0):
    """프레임(20ms)별 에너지가 가장 큰 프레임보다 floor_db 이상 작으면 무음으로 본다."""
    w = torch.as_tensor(wav, dtype=torch.float32)
    e = torch.stack([w[i * hop:(i + 1) * hop].pow(2).mean() if i * hop < len(w) else torch.tensor(0.0) for i in range(T)])
    db = 10 * torch.log10(e + 1e-10)
    return db > db.max() - floor_db


def spread(f):
    return f.std(0).mean().item()


def load_model(p):
    m = Converter(); m.load_state_dict(torch.load(p)); m.eval()
    return m


def aligned():
    return torch.load(os.path.join(DATA, "models/converter_ko/aligned_ko.pt"), mmap=True)


def fit(model_path, out):
    m, data = load_model(model_path), aligned()
    random.seed(0)
    sy, sa = [], []
    with torch.no_grad():
        for d in random.sample(data["train"], 300):
            x, y = d["x"].float(), d["y"].float()
            a = x + ALPHA * (m(x[None])[0] - x)
            sy.append(y.std(0)); sa.append(a.std(0))
    r = torch.stack(sy).mean(0) / torch.stack(sa).mean(0).clamp(min=1e-6)
    torch.save(r, out)
    print(f"배율 저장 {out}: 평균 {r.mean():.3f}, 범위 {r.min():.2f}~{r.max():.2f}")


def knn_with_gan7000():
    import naturalness
    knn = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    sys.path.insert(0, os.path.join(torch.hub.get_dir(), "bshall_knn-vc_master"))
    knn.hifigan.load_state_dict(naturalness.load_vocoder(knn, os.path.join(DATA, "models/vocoder_gan/g_gan7000.pt")))
    return knn


def evaluate(model_path, r_path, ks=(0.0, 0.5, 1.0)):
    from eval_ko_utils import phone
    import naturalness
    m, r, knn = load_model(model_path), torch.load(r_path), knn_with_gan7000()
    pick, cnt = [], {}
    for d in aligned()["val"]:
        if d["spk"].startswith("etri") and cnt.get(d["spk"], 0) < 4:
            cnt[d["spk"]] = cnt.get(d["spk"], 0) + 1; pick.append(d)
    xs = [knn.get_features(torch.tensor(phone(sf.read(d["ang"], dtype="float32")[0], 16000))).clone() for d in pick]
    print(f"검증 화자 {len(cnt)}명 {len(pick)}문장 | 입력 변화 폭 {np.mean([spread(x) for x in xs]):.3f}")
    with torch.inference_mode():
        for k in ks:
            g, mv, sp = [], [], []
            for x in xs:
                a = gv(x + ALPHA * (m(x[None])[0] - x), r, k)
                g.append(naturalness.roundtrip_gap(knn, a[None])); mv.append((1 - F.cosine_similarity(x, a, dim=-1)).mean().item()); sp.append(spread(a))
            print(f"보정 세기 k={k:.1f}: 왕복 불일치 {np.mean(g):.4f} | 변환량 {np.mean(mv):.4f} | 변화 폭 {np.mean(sp):.3f}", flush=True)


def clips(model_path, r_path, out, ks):
    from eval_ko_utils import phone
    m, r, knn = load_model(model_path), torch.load(r_path), knn_with_gan7000()
    pick, seen = [], set()
    for d in aligned()["test"]:                      # 기계음_출처확인과 같은 5문장
        if d["spk"] not in seen:
            seen.add(d["spk"]); pick.append(d)
    with torch.inference_mode():
        for i, d in enumerate(pick, 1):
            raw = phone(sf.read(d["ang"], dtype="float32")[0], 16000)
            x = knn.get_features(torch.tensor(raw)).clone()
            a = x + ALPHA * (warm_convert(m, x) - x)
            sp = speech_frames(raw, len(a))
            for k in ks:
                g = gv_self(a, x, k, sp)
                g = keep_mean(g, x, sp, beta=1.0)
                g = silence_gate(g, x, sp)
                w = knn.vocode(g[None]).squeeze().numpy()
                sf.write(os.path.join(out, f"{i}_13_변환80_GAN7000_보정{k:g}_평균전부유지_무음은원본.wav"), phone(w, 16000), 16000)
            print(i, d["spk"], f"무음 프레임 {int((~sp).sum())}/{len(sp)}", flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fit":
        fit(sys.argv[2], sys.argv[3])
    elif cmd == "eval":
        evaluate(sys.argv[2], sys.argv[3])
    else:
        clips(sys.argv[2], sys.argv[3], sys.argv[4], [float(k) for k in sys.argv[5:]])
