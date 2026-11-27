# models

감정 변환 모델과 평가용 판별기의 학습·평가 코드입니다.

## evc: 감정 변환 사전 검증

화난 음성의 WavLM 특징을 같은 화자·같은 문장의 차분한 특징으로 바꾸는 작은 인과(causal) 변환 모델입니다. 미래 프레임을 보지 않아 스트리밍 구조에 넣을 수 있습니다. 소리 합성에는 kNN-VC의 사전학습 HiFi-GAN 보코더를 씁니다.

| 파일 | 역할 |
|---|---|
| `evc/extract.py` | wav마다 WavLM 6번째 층 특징 추출 |
| `evc/train.py` | DTW로 화남-차분 프레임 정렬 후 변환 모델 학습 |
| `evc/judge.py` | 채점용 "화남 vs 차분" 판별기 학습(WavLM 12번째 층) |
| `evc/convert.py` | 검증 화자 변환, 판별기 채점, 블라인드 청취 파일 생성 |

### 재현

```bash
pip install -r models/requirements.txt

# 1. CREMA-D의 화남(ANG)·차분(NEU) wav를 ~/data/cremad에 받기
#    https://github.com/CheyneyComputerScience/CREMA-D
python models/evc/extract.py ~/data/cremad ~/data/cremad_feats
python models/evc/train.py   ~/data/cremad_feats models/evc/model.pt
python models/evc/judge.py   ~/data/cremad models/evc/judge.pt
python models/evc/convert.py ~/data/cremad_feats models/evc/model.pt models/evc/judge.pt samples/evc
```

처음 실행할 때 `torch.hub`가 GitHub 저장소 `bshall/knn-vc`의 코드와 사전학습 가중치(WavLM-Large 약 1.2GB 포함)를 내려받아 실행합니다.

### 결과 (2026-11-24, 학습에 쓰지 않은 배우 9명)

| 항목 | 결과 |
|---|---|
| 판별기 정확도(실제 녹음) | 98.6% |
| 분노 확률 평균 | 0.995 → 0.476 |
| 분노 점수가 내려간 클립 | 108개 중 98% |
| 블라인드 청취 | 18개 중 16개에서 변환본이 덜 화나게 들림, 오답 0개 |
| 처리 속도(노트북 CPU) | 1초 음성에 약 0.42초 |

한계: 영어·배우 연기 데이터, 청취자 1명, 강한 고함 일부에서 음질 깨짐, 스트리밍 지연은 미측정.
공개 감정 인식 모델(`superb/wav2vec2-base-superb-er`)은 이 데이터의 차분한 음성도 분노로 판정해 채점에 쓰지 않았습니다.
