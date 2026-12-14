# denoise: 실시간 잡음 제거

통화 소리에서 배경 잡음을 지우는 작은 인과(causal) 모델입니다. 엔진과 같은 0.24초 조각을 받아 같은 길이로 돌려주며, 미래 프레임을 보지 않습니다.
학습 데이터는 공개 자료만 씁니다(Zeroth-Korean 음성 CC BY 4.0, DEMAND CC BY 4.0, MS-SNSD MIT). AI Hub 데이터와 팀 녹음은 쓰지 않습니다.
가중치(`dn.pt`, 5.6MB)는 git에 넣지 않습니다(`.gitignore`). 묶음을 만들 때 `data/models/denoise/dn.pt`에서 가져옵니다.

| 파일 | 역할 |
|---|---|
| `denoise_stream.py` | 모델 정의 + 실시간 `push` + 파일 통째 처리 `enhance` (런타임은 이 파일 하나) |
| `train/prepare_speech.py`, `train/prepare_noise.py` | 학습 데이터 준비(음성·잡음을 int16 배열로) |
| `train/train.py` | 학습. 깨끗한 음성 + 잡음을 GPU에서 매 걸음 새로 섞음 |
| `train/scenes.py` | 상황 라이브러리: 잡음 9종 × 통화 경로 6종 합성(아래) |
| `train/evaluate.py`, `train/review.py` | 합성 시험, 깊은 검토(SI-SDR, ESTOI, DNSMOS, 발음기호 오류율, WavLM·kNN 일치도) |
| `train/bench.py`, `train/bench_scenes.py`, `train/bench_watch.py`, `train/compare.py` | 고정 벤치, 상황별 시험표, 학습 중 체크포인트 벤치, 비교표 |
| `train/df3_*.py` | 공개 모델 DeepFilterNet3 비교(별도 환경) |

## 쓰는 법

```python
from denoise_stream import Denoiser
dn = Denoiser()              # 서버 시작 때 한 번(옆의 dn.pt, 환경 변수 DN_PT로 바꿀 수 있음)
call = dn.new_call()         # 통화마다 하나
y = call.push(chunk)         # 16kHz 모노 float32 3840샘플(0.24초) → 잡음 줄인 3840샘플(16ms 늦음)
Denoiser(atten_db=15)        # 잡음을 최대 15dB까지만 줄임(기본 제한 없음)
```

엔진(`engine/stream_gpu/server.py`)에서는 `DENOISE=1`로 켭니다(기본 끔).

## 엔진 안 위치: 욕설 필터 앞에 두지 않음

```
마이크 조각 ─┬─ 욕설 필터·감정 판별 (원래 소리)
             └─ 잡음 제거 → 목소리 변환 → 상담원 (묵음이면 0)
```

잡음 제거한 소리를 욕설 필터에 넣으면 욕설을 크게 놓칩니다(demo 6개, 욕설 문턱 rate=5).

| | 잡음 제거 없이 | 잡음 제거 앞에 둠 |
|---|---|---|
| 원음 욕설 조각 가림 | 14/14 | 9 |
| 잡음 10·5·0dB 섞은 것 가림 | 117/168 | 57/168 |

그래서 필터·판별기는 원래 소리를 보고, 잡음 제거는 듣는 사람 쪽 소리에만 씁니다. 서버에서 확인한 결과, 잡음 제거를 켜도 묵음 조각은 24개 파일 모두 같았습니다.

## 구조와 속도

- STFT(32ms 창, 16ms 간격) → 합성곱 4층 → GRU 2층 → 합성곱 4층 → 복소 마스크(크기 1 이하) → 역 STFT. 파라미터 139만 개
- 출력 지연 16ms. 0.24초 조각 처리: RTX 3050 1.8ms, 노트북 CPU 4.8ms
- 시연 서버 조각 처리 중앙값: 약 109ms → 118ms(잡음 제거 켬)

## 결과 (run1, 학습에 안 쓴 화자 10명·잡음)

| 항목 | 잡음 섞인 입력 | 잡음 제거 후 |
|---|---|---|
| SI-SDR (합성 시험 300개) | 6.75dB | 13.93dB (+7.2) |
| ESTOI | | 0.79 |
| DNSMOS OVRL (깨끗한 음성 2.82) | | 2.44 |
| 발음기호 오류율(욕설 필터 CTC, 전화 음질) | 0.344 | 0.302 |
| kNN 매칭 일치도(목소리 변환 재료 선택) | 0.272 | 0.325 |

고정 벤치 개선량: 합성 +7.2dB, 전화 음질 +3.5dB, 말소리 같은 잡음(웅성거림·옆 사람) +3.5dB.

### 공개 모델 비교: DeepFilterNet3 (MIT/Apache-2.0, 48kHz)

| 항목 | 우리(run1) | DeepFilterNet3 |
|---|---|---|
| SI-SDR | **13.93** | 9.30 |
| DNSMOS OVRL | 2.44 | **2.62** |
| 발음기호 오류율 | **0.302** | 0.361 |
| kNN 매칭 일치도 | **0.325** | 0.262 |
| 전화 음질 벤치 | **+3.5dB** | −2.2dB |
| 지연 | 16ms | 40ms + 조각당 CPU 17ms |

DF3는 귀로 듣는 깔끔함 점수만 앞서고, 변환과 욕설 필터에 중요한 발음 정보는 더 망가뜨려 run1을 유지합니다. DF3는 클립마다 −26dBFS로 맞춰 넣었습니다(조용한 입력에서 1~1.5dB 손해를 봐서).

## 상황별 시험표 (scenes.py, bench_scenes.py)

상담 전화의 고객은 공장·현장, 길거리·차 안, TV 앞, 스피커폰, 블루투스, 끊기는 통화 등 다양한 환경에 있습니다. 실제 녹음이 없는 것은 합성하고, 가진 실제 잡음은 속도·음색·뒤집기·두 개 섞기로 불립니다(부트스트랩).

- 잡음 9종: 생활(실제 잡음) / 웅성거림 3~12명 / 옆 사람 말소리(SNR 3dB 이상) / 기계·공장 / 경보·신호음 / 바람·교통 / 음악·TV / 충격음 / 색 잡음·전원 험
- 통화 경로 6종: 그대로 / 전화 좁은 대역(8kHz, 절반 μ·A-law) / 잔향(RT60 0.2~1.2초) / 코덱 손상·패킷 손실 / 블루투스·싼 마이크 / 과부하·자동 음량
- 시험표: 9 × 6 × SNR 0·10dB × 6개 = 648개, 칸마다 SI-SDR 개선

| run1 | 전체 | 아래 10% 칸 | 약한 곳 |
|---|---|---|---|
| | +4.30dB | −1.24dB | 옆 사람 말소리 −0.1, 웅성거림 +0.7, 전화 좁은 대역 +2.3, 잔향 +3.3 |

`train.py --scenes 0.7 --rebalance`는 걸음의 70%를 상황 라이브러리로 섞고, 검증 때마다 약한 종류·경로를 더 자주 뽑습니다. best는 (상황 평균 + 아래 10% 칸) / 2로 고릅니다.

## 재현

```bash
export DN_DATA=~/data/cushion_denoise     # 데이터·결과 폴더(기본 D:/cushion_denoise)
python models/denoise/train/prepare_speech.py && python models/denoise/train/prepare_noise.py
python models/denoise/train/train.py --name run1                       # 약 24,000걸음에서 best
python models/denoise/train/train.py --name run3 --init <run1 best.pt> --scenes 0.7 --rebalance \
       --phone 0.4 --rumble 0.15 --babble 0.17 --asym 2 --lr 5e-4 --steps 30000
python models/denoise/train/bench_scenes.py --name run3 --ckpt <best.pt>
python models/denoise/train/review.py --ckpt <best.pt> --out <폴더>
```

`review.py`·`evaluate.py`의 발음기호·kNN·욕설 필터 지표는 시연 팩의 `filter/`·`voice/`·`demo/`가 필요합니다: `CUSHION_PACK=<팩 폴더>`.

## 한계

- 마이크 하나로는 고객보다 큰 옆 사람 목소리를 가려낼 수 없습니다(누가 고객인지 모름).
- 코덱에서 이미 사라진 소리는 되살릴 수 없습니다.
- 욕설 필터는 잡음 제거된 소리를 본 적이 없어 앞에 둘 수 없습니다. 필터의 잡음 강건성은 필터 학습 쪽 일이고, `scenes.py`를 잡음 섞기에 그대로 쓸 수 있습니다.
