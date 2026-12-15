# denoise: 실시간 잡음 제거

통화 소리에서 배경 잡음을 지우는 작은 인과(causal) 모델입니다. 엔진과 같은 0.24초 조각을 받아 같은 길이로 돌려주며, 미래 프레임을 보지 않습니다.
학습 데이터는 공개 자료만 씁니다(Zeroth-Korean 음성 CC BY 4.0, DEMAND CC BY 4.0, MS-SNSD MIT). AI Hub 데이터와 팀 녹음은 쓰지 않습니다.
가중치는 git에 넣지 않습니다(`.gitignore`, 팀 안에서 zip으로 전달). 파일 이름이 버전입니다: 지금은 `denoise-v3.pt`(5.6MB, run3 28,000걸음,
sha256 `d461c7ffcb7251b6ee8149db32dc50e3fa6579a40a7b1e650969886874ff84b5`). 저장소의 `data/models/denoise/denoise-v3.pt`에 두면 묶음을 만들 때 가져갑니다
(12/15 전까지는 같은 파일을 `dn.pt`라고 불렀음).

| 파일 | 역할 |
|---|---|
| `denoise_stream.py` | 모델 정의 + 실시간 `push` + 파일 통째 처리 `enhance` (런타임은 이 파일 하나) |
| `train/prepare_speech.py`, `train/prepare_noise.py` | 학습 데이터 준비(음성·잡음을 int16 배열로) |
| `train/prepare_ext.py`, `train/prepare_fsd50k.py` | 실제 녹음 잡음·방 울림 준비(MUSAN, RIRS_NOISES, FSD50K. 아래) |
| `train/train.py` | 학습. 깨끗한 음성 + 잡음을 GPU에서 매 걸음 새로 섞음 |
| `train/scenes.py` | 상황 라이브러리: 잡음 9종 × 통화 경로 6종 합성(아래) |
| `train/evaluate.py`, `train/review.py` | 합성 시험, 깊은 검토(SI-SDR, ESTOI, DNSMOS, 발음기호 오류율, WavLM·kNN 일치도) |
| `train/bench.py`, `train/bench_scenes.py`, `train/bench_real.py`, `train/bench_watch.py`, `train/compare.py` | 고정 벤치, 상황별 시험표, 실제 녹음 시험, 학습 중 체크포인트 벤치, 비교표 |
| `train/bench_engine.py` | 엔진 전달용 숫자: 서버와 같은 `push`로 조각당 처리 시간(평균·상위 5%), GPU 메모리 증가량 |
| `train/df3_*.py` | 공개 모델 DeepFilterNet3 비교(별도 환경) |

## 쓰는 법

```python
from denoise_stream import Denoiser
dn = Denoiser(device="cuda") # 서버 시작 때 한 번(옆의 denoise-v3.pt, 다른 파일은 path=)
call = dn.new_call()         # 통화마다 하나
y = call.push(chunk)         # 16kHz 모노 float32 3840샘플(0.24초) → 잡음 줄인 3840샘플(16ms 늦음)
Denoiser(atten_db=15)        # 잡음을 최대 15dB까지만 줄임(기본 제한 없음)
```

엔진(`engine/stream_gpu/server.py`)에서는 `DENOISE=1`로 켭니다(기본 끔). 세부 설정은 server.py만 환경 변수로 읽어 인자로 넘깁니다:
`DN_ATTEN`(→ `atten_db`), `DN_PT`(→ `path`, 다른 버전 가중치를 시험할 때). 출력이 늦는 샘플 수는 `Denoiser.HOP`(256 = 16ms)입니다.

## 엔진 전달 (쿠션 엔진 모델 전달 규칙)

| 항목 | 값 |
|---|---|
| 버전 | `denoise-v3` (run3 28,000걸음) |
| 가중치 | `data/models/denoise/denoise-v3.pt` 5.6MB, sha256 `d461c7ffcb7251b6ee8149db32dc50e3fa6579a40a7b1e650969886874ff84b5` (git에 없음, 팀 안에서 zip으로) |
| 입력 → 출력 | numpy float32, 16kHz 모노 3,840샘플(0.24초) → 같은 길이 float32. 256샘플(16ms) 늦음 = `Denoiser.HOP` |
| 켜기 | `DENOISE=1`(안 주면 기존 동작 그대로). 세부 `DN_ATTEN`, `DN_PT`는 server.py만 읽어 인자로 넘김. 통화 중에는 상담원 화면 스위치(`denoise_enabled`)로 끄고 켬(끄면 원래 소리를 같은 16ms 늦춰 냄) |
| 처리 시간 (RTX 3050, 조각 하나, 1,000번) | GPU 평균 1.98ms · 상위 5% 2.77ms / CPU 평균 5.4ms · 상위 5% 5.9ms (`train/bench_engine.py`) |
| GPU 메모리 | +0.02GB |
| 성능 (SI-SDR 개선) | 합성 시험 +7.45dB·ESTOI 0.807(`bench.py`), 상황별 시험표 648개 +6.28dB(`bench_scenes.py`), 실제 녹음 잡음 96개 +5.97dB(`bench_real.py`). 모두 학습에 안 쓴 Zeroth 화자 10명·시험 잡음 |
| 시험 방법 | `python -I -X utf8 models/denoise/denoise_stream.py --pt data/models/denoise/denoise-v3.pt --out out 녹음.wav` → `out/녹음_dn.wav` |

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

12/14 확정 필터 v4(V12 + CTC run3, `KWS_RATE=10`)도 같습니다(run3 모델, `KWS_RATE=10 evaluate.py`): 원음 욕설 조각 가림 3/3 → 1/3, 잡음 10·5·0dB 섞은 것 20/36 → 4/36. run1도 20/36 → 4/36이었습니다.

그래서 필터·판별기는 원래 소리를 보고, 잡음 제거는 듣는 사람 쪽 소리에만 씁니다. 서버에서 확인한 결과(run1, 필터 v2), 잡음 제거를 켜도 묵음 조각은 24개 파일 모두 같았습니다. 서버 코드에서 필터가 잡음 제거보다 먼저 원래 조각을 받으므로 가중치를 바꿔도 묵음 판정은 그대로입니다.

## 구조와 속도

- STFT(32ms 창, 16ms 간격) → 합성곱 4층 → GRU 2층 → 합성곱 4층 → 복소 마스크(크기 1 이하) → 역 STFT. 파라미터 139만 개
- 출력 지연 16ms. 0.24초 조각 처리(서버와 같은 `push`, RTX 3050 노트북): GPU 평균 1.98ms·상위 5% 2.77ms, CPU 평균 5.4ms·상위 5% 5.9ms
- 시연 서버 조각 처리 중앙값: 약 109ms → 118ms(잡음 제거 켬)

## 결과 (학습에 안 쓴 화자 10명·잡음)

| 항목 | 잡음 섞인 입력 | run1 | run3 (지금) |
|---|---|---|---|
| SI-SDR (합성 시험 300개) | 6.75dB | 13.93dB (+7.2) | **14.20dB (+7.4)** |
| 깨끗한 음성만 넣었을 때 SI-SDR(말소리 손상, 높을수록 덜 망가뜨림) | | 18.1dB | **19.8dB** |
| 잡음 줄인 양 | | **12.0dB** | 10.7dB |
| ESTOI | 0.73 | 0.79 | **0.80** |
| DNSMOS OVRL (깨끗한 음성 2.82) | 1.85 | 2.44 | **2.46** |
| 발음기호 오류율(욕설 필터 CTC, 전화 음질) | 0.344 | 0.302 | **0.299** |
| WavLM 6층 코사인 | 0.750 | 0.826 | **0.831** |
| kNN 매칭 일치도(목소리 변환 재료 선택) | 0.272 | 0.325 | **0.338** |

고정 벤치 개선량(run1 → run3): 합성 +7.2 → +7.4dB, 전화 음질 +3.5 → +4.5dB, 말소리 같은 잡음(웅성거림·옆 사람) +3.5 → +4.1dB.
run3는 잡음을 조금 덜 깎는 대신 말소리를 덜 건드립니다. 시연 녹음 6개(실제 통화)에서 발음기호가 바뀐 비율도 0.100 → 0.082로 줄었습니다.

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

| 모델 | 전체 | 아래 10% 칸 | 약한 곳 |
|---|---|---|---|
| run1 | +4.30dB | −1.24dB | 옆 사람 말소리 −0.1, 웅성거림 +0.7, 전화 좁은 대역 +2.3, 잔향 +3.3 |
| run3 | **+6.28dB** | **+0.41dB** | 옆 사람 말소리 +1.3, 웅성거림 +2.6, 전화 좁은 대역 +4.8, 잔향 +4.9 |

run3 종류별: 생활 +6.0, 웅성거림 +2.6, 옆 사람 +1.3, 기계·공장 +7.6, 경보·신호음 +10.3, 바람·교통 +7.1, 음악·TV +5.7, 충격음 +8.0, 색 잡음·험 +7.8.
경로별: 그대로 +8.6, 전화 좁은 대역 +4.8, 잔향 +4.9, 코덱·패킷 손실 +5.7, 블루투스·싼 마이크 +5.8, 과부하·자동 음량 +8.0.

`train.py --scenes 0.7 --rebalance`는 걸음의 70%를 상황 라이브러리로 섞고, 검증 때마다 약한 종류·경로를 더 자주 뽑습니다. best는 (상황 평균 + 아래 10% 칸) / 2로 고릅니다.
run3는 검증에서 best(12,000걸음)보다 마지막 저장(28,000걸음)이 시험표·고정 벤치·깊은 검토 모두에서 앞서 28,000걸음을 씁니다.

## 실제 녹음 잡음·방 울림 (run4)

합성만으로는 실제 소리의 결을 다 못 담아서, 공개 실제 녹음을 더합니다. `train.py --ext <폴더>`를 주면 생활 잡음·음악·웅성거림 등의 절반을 실제 녹음으로, 잔향의 절반을 실제·모의 방 울림으로 바꿉니다.

| 자료 | 라이선스 | 쓰는 것 |
|---|---|---|
| MUSAN | CC BY 4.0 | 잡음 912개, 음악(곡마다 앞 60초, 최대 4시간). jamendo 음악은 일부가 CC BY-ND라 통째로 뺌 |
| RIRS_NOISES | Apache 2.0 | 실제 방 울림 325개, 방 전체 잡음 92개, 모의 방 울림 8,000개 |
| FSD50K | CC0·CC BY만 | 사람 목소리 라벨 제외, 라벨로 9종에 나눔. 쓴 파일과 저작자는 `fsd50k_used.csv`에 남김 |

- 나누기: 파일 이름 해시로 train 80% / val 10% / test 10%. FSD50K는 원래 dev/eval 나눔을 따름
- 잡음 배열은 학습 중 메모리에 다 올리지 않고 디스크에서 바로 읽습니다(mmap). 폴더는 SSD에 두세요
- `bench_real.py`: 실제 녹음 잡음 3종(MUSAN 잡음·음악, 방 전체 잡음) × (방 울림 없이/있게) × SNR 0·10dB × 8개 = 96개 시험. RIRS 점 잡음은 MUSAN 잡음과 같은 녹음이라 뺌
- Windows에서는 GPU에 잡아 둔 메모리도 시스템 commit에 잡혀, 큰 모델 학습이 메모리 부족으로 멈출 수 있습니다. `--accum k`는 배치를 k번에 나눠 계산합니다(결과는 같고 GPU 메모리는 1/k). run4는 8까지 올려 끝까지 돌았습니다

run4는 run3보다 4배 큰 모델(5.63M, 채널 32·64·96·128, 은닉 512)에 실제 녹음 잡음 17.4시간을 섞어 70,000걸음 학습했습니다. 시험 세트(SI-SDR 개선 dB):

| 항목 | run3 28k (시연 팩) | run4 64k (best) | run4 70k |
|---|---|---|---|
| 실제 녹음 잡음 | +5.97 | **+6.42** | +6.36 |
| 54가지 상황 평균 / 아래 10% 칸 | **+6.28 / +0.41** | +5.88 / +0.11 | +5.84 / +0.06 |
| 기존 합성 / 전화 | **+7.45 / +4.46** | +7.16 / +4.02 | +7.15 / +3.89 |
| 배경이 다른 사람 말소리 | **+4.07** | +2.99 | +3.01 |
| 발음기호 오류율 / 화자 유사도 | **0.299 / 0.831** | 0.317 / 0.819 | 0.312 / 0.820 |
| CPU 처리 시간(0.24초 조각당) | **6.0ms** | 8.4ms | 11.0ms |

실제 녹음 잡음에만 강해지고 나머지는 모두 run3보다 낮아서, 시연 팩은 run3 28k를 그대로 둡니다.

## 재현

```bash
export DN_DATA=~/data/cushion_denoise     # 데이터·결과 폴더(기본 D:/cushion_denoise)
python models/denoise/train/prepare_speech.py && python models/denoise/train/prepare_noise.py
python models/denoise/train/train.py --name run1                       # 약 24,000걸음에서 best
python models/denoise/train/train.py --name run3 --init <run1 best.pt> --scenes 0.7 --rebalance \
       --phone 0.4 --rumble 0.15 --babble 0.17 --asym 2 --lr 5e-4 --steps 30000
python models/denoise/train/bench_scenes.py --name run3 --ckpt <best.pt>
python models/denoise/train/prepare_ext.py --musan <musan> --rirs <RIRS_NOISES> --out <SSD 폴더>
python models/denoise/train/prepare_fsd50k.py --src <FSD50K zip 폴더> --out <SSD 폴더>
python models/denoise/train/train.py --name run2 --ch 32,64,96,128 --hidden 512 \
       --phone 0.4 --rumble 0.15 --babble 0.17 --asym 2       # 큰 모델 출발점, 4,000걸음쯤에서 멈춤
python models/denoise/train/train.py --name run4 --ch 32,64,96,128 --hidden 512 --init <run2 last.pt> \
       --scenes 0.7 --rebalance --phone 0.4 --rumble 0.15 --babble 0.17 --asym 2 --lr 1e-3 --steps 70000 \
       --bs 32 --accum 8 --data <SSD 폴더> --mmap --ext <SSD 폴더>/data_ext
python models/denoise/train/review.py --ckpt <best.pt> --out <폴더>
```

`review.py`·`evaluate.py`의 발음기호·kNN·욕설 필터 지표는 시연 팩의 `filter/`·`voice/`·`demo/`가 필요합니다: `CUSHION_PACK=<팩 폴더>`.

## 한계

- 마이크 하나로는 고객보다 큰 옆 사람 목소리를 가려낼 수 없습니다(누가 고객인지 모름).
- 코덱에서 이미 사라진 소리는 되살릴 수 없습니다.
- 욕설 필터는 잡음 제거된 소리를 본 적이 없어 앞에 둘 수 없습니다. 필터의 잡음 강건성은 필터 학습 쪽 일이고, `scenes.py`를 잡음 섞기에 그대로 쓸 수 있습니다.
