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

## 한국어 3단계 감정 판별기 (분노 / 불안·당황 / 그 외)

영어로 학습한 판별기는 한국어 분노를 거의 구별하지 못해(같은 문장에서 분노가 중립보다 높게 나온 비율 59%) 한국어로 다시 만들었습니다. 엔진에서 "분노일 때만 변환, 불안·당황은 그대로" 판단에 쓰고, 변환 모델의 채점에도 씁니다.

| 파일 | 역할 |
|---|---|
| `evc/judge3_phone.py` | [예비] 소량 데이터로 전화 음질 통일 효과 확인. 이 결과 특징값(ETRI·감정 음성합성·119)을 아래 정식 학습이 다시 씀 |
| `evc/judge3_full.py` | 정식 학습·평가. 모델 ① 소리만, 모델 ② 소리 + (소리 − 그 사람의 평소 목소리) |
| `evc/judge3_ensemble.py` | 같은 데이터로 ①·② 함께 쓰는 규칙(둘 다 넘김, 가중 평균, ② 불안 확률로 거부) 비교 |
| `evc/train_ko.py` | 한국어 변환 모델 학습. 판별기 ②로 변환 전후 분노 확률 채점, 청취 샘플 생성 |

### 평가 원칙

- **화자(또는 통화) 단위로** 학습·검증·시험을 나눕니다. 한 사람은 한 세트에만 들어갑니다.
- 판정 기준은 **검증 세트로만** 고르고(불안·당황 → 분노 오판 10% 이하 중 분노 검출 최대), 시험 세트는 마지막에 한 번만 봅니다.
- 기준선(그 사람의 평소 목소리)은 같은 화자의 **다른** 차분한 녹음 평균입니다. 평가하는 녹음은 넣지 않습니다. 119 신고는 신고자의 첫 두 발화를 씁니다.
- 모든 음성을 **전화 음질(8kHz·300~3400Hz·μ-law)로 통일**합니다. 통일 전에는 유일한 8kHz 데이터인 119가 음질만으로 100% 불안으로 판정되는 문제가 있었습니다.

### 데이터 (모두 AI Hub, ETRI 제외)

| 데이터 | 쓰는 감정 | 분할 기준 |
|---|---|---|
| 감성 및 발화 스타일별 음성합성 (검증용 묶음 + 학습용 묶음의 당황, 당황×구연체·대화체) | 분노, 불안·당황, 그 외 | 화자 |
| 감성 및 발화 스타일 동시 고려 음성합성 | 분노, 그 외 | 낭독자 |
| 문학작품 낭송·낭독 음성 (47명) | 분노, 불안·당황, 그 외 | 화자 |
| 자유대화 음성(성인, 185명) | 그 외(평범한 통화) | 화자 |
| 복지 분야 콜센터 상담 (샘플) | 그 외 | 화자 |
| 감정 음성합성 데이터셋 (성우 1명) | 분노, 그 외 | 학습 전용 |
| 119 신고 접수 음성 (샘플) | 불안·당황 | 통화 |
| ETRI KESDy18 (30명) | 분노, 그 외 | 1~20 학습, 21~25 검증, 26~30 시험 |

받는 방법은 [`data-platform/ingest/`](../data-platform/ingest/)에 있습니다.

### 결과 (2026-12-03, 시험 세트 = 처음 보는 화자)

표본: 학습 29,871개 / 검증 7,266개 / 시험 5,605개 (불안·당황 시험 1,422개)

| 설정 | 분노 검출 | 불안·당황 → 분노 오판 | 그 외 → 분노 오판 |
|---|---|---|---|
| **② 소리 + 기준선, 기준 0.5 (확정)** | **84%** | **2.1%** | **8%** |
| ① 소리만, 기준 0.5 | 77% | 8% | 10% |
| ①·② 가중 평균 ≥ 0.3 | 90% | 9% | 13% |

- 다시 실행하면 학습 초기값 차이로 1%p 안팎 달라집니다(같은 코드 재실행: ② 85% / 2.4% / 8%, 선택 기준 동일).
- 처음 보는 사람의 당황(대화체): ② 1%. 119 실제 신고자 0%, 평범한 통화(자유대화) 1%
- 가장 효과가 컸던 것: 당황·불안 **화자 수를 늘린 것**(같은 사람 데이터를 늘리는 것보다 효과가 큼)
- 남은 약점: 기쁨·흥분한 목소리 오판(ETRI 그 외 29%), 존댓말로 억누른 분노 검출 69%, 실제 상담 폭언(반말·욕설·고함)은 데이터가 없어 미시험

### 재현

```bash
export CUSHION_DATA=~/cushion-data          # 데이터 폴더 (기본값: 저장소의 data/, Git 제외)
python models/evc/judge3_phone.py  $CUSHION_DATA/models/judge3/cache   # 예비: ETRI·감정 음성합성·119 특징값
python models/evc/judge3_full.py     $CUSHION_DATA/models/judge3         # → judge3_full.pt
python models/evc/judge3_ensemble.py $CUSHION_DATA/models/judge3         # → judge3_ensemble.pt
python models/evc/train_ko.py        $CUSHION_DATA/models/converter_ko samples/ko
```
