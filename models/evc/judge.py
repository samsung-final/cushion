"""변환 결과를 채점할 "화남 vs 차분" 판별기.

공개 감정 인식 모델(superb/wav2vec2-base-superb-er)은 CREMA-D의 차분한 녹음도 분노 0.9 이상으로 판정해서 쓸 수 없었다.
그래서 학습용 배우의 실제 녹음으로 직접 학습하고, 검증용 배우의 실제 녹음으로 정확도를 확인한다.
변환 모델이 WavLM 6번째 층을 바꾸므로, 판별기는 소리에서 다시 뽑은 12번째 층 평균을 써서 서로 겹치지 않게 한다.

사용법: python models/evc/judge.py ~/data/cremad models/evc/judge.pt
"""
import sys
from pathlib import Path

import soundfile as sf
import torch

from train import is_val

LAYER = 12


def load_wavlm():
    knn_vc = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device="cpu")
    return knn_vc.wavlm


@torch.inference_mode()
def embed(wavlm, wav):
    """wav: 16kHz float numpy -> (1024,) 12번째 층 시간 평균"""
    x = torch.as_tensor(wav, dtype=torch.float32)[None]
    return wavlm.extract_features(x, output_layer=LAYER)[0][0].mean(0)


class Judge(torch.nn.Module):
    def __init__(self, mean, std):
        super().__init__()
        self.register_buffer("mean", mean)
        self.register_buffer("std", std)
        self.lin = torch.nn.Linear(1024, 1)

    def forward(self, e):  # 분노일 확률
        return torch.sigmoid(self.lin((e - self.mean) / self.std)).squeeze(-1)


def main():
    wav_dir, out = Path(sys.argv[1]).expanduser(), Path(sys.argv[2])
    wavlm = load_wavlm()
    data = {"train": ([], []), "val": ([], [])}
    files = [p for p in sorted(wav_dir.glob("*.wav")) if p.stat().st_size > 0]
    for i, p in enumerate(files):
        actor, _, emo = p.stem.split("_")[:3]
        x, _ = sf.read(p, dtype="float32")
        split = "val" if is_val(actor) else "train"
        data[split][0].append(embed(wavlm, x))
        data[split][1].append(float(emo == "ANG"))
        if i % 300 == 0:
            print(f"{i}/{len(files)}", flush=True)
    Xtr, ytr = torch.stack(data["train"][0]), torch.tensor(data["train"][1])
    Xva, yva = torch.stack(data["val"][0]), torch.tensor(data["val"][1])

    judge = Judge(Xtr.mean(0), Xtr.std(0) + 1e-5)
    opt = torch.optim.AdamW(judge.parameters(), lr=1e-2, weight_decay=1e-2)
    for _ in range(300):
        loss = torch.nn.functional.binary_cross_entropy(judge(Xtr), ytr)
        opt.zero_grad()
        loss.backward()
        opt.step()
    with torch.no_grad():
        acc_tr = ((judge(Xtr) > 0.5).float() == ytr).float().mean()
        p = judge(Xva)
        acc_va = ((p > 0.5).float() == yva).float().mean()
    print(f"정확도 train {acc_tr:.1%}, val(학습 안 한 배우 9명) {acc_va:.1%}")
    print(f"val 분노 확률 평균: 실제 화남 {p[yva == 1].mean():.3f}, 실제 차분 {p[yva == 0].mean():.3f}")
    torch.save(judge.state_dict(), out)


if __name__ == "__main__":
    main()
