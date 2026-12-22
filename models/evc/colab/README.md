# 시연 음성 만들기 (Colab GPU)

두 사람 통화 녹음 하나에서 화난 쪽(생산) 목소리만 바꾸고 욕설을 묵음한다. 대사 시각(`DES`, `GATE`)은 이 녹음에 맞춰 적은 값이라, 다른 녹음에 쓰려면 고쳐야 한다.

| 파일 | 방식 |
|---|---|
| `run_split.py` | **최종.** 생산 대사만 이어 붙여 엔진 변환 모델에 한 번에 넣고, 설계 대사는 원래 소리로 다시 붙임. 비슷한 조각 8개. `ALPHAS='0:0,30:0.4,60:0.8'`로 시간별 세기 |
| `run_cushion.py` | 엔진 변환 모델로 통화 전체를 바꾸고 섞음. 말이 바뀌는 자리에서 첫소리가 안 바뀌는 문제가 있어 `run_split.py`로 바꿈 |
| `run_rvc.py` | RVC만. 발음은 정확하지만 화난 말투가 그대로 남음 |
| `run_combo.py` | 엔진으로 차분하게 바꾼 뒤 RVC를 입힘(`run_cushion.py` 다음에 실행) |

드라이브 `쿠션_변환작업` 폴더에 이 파일들과 `models/evc/train.py`, `models/kws/kws_stream.py`, 가중치(`converter_ko.pt`, `prior_mean.pt`, `kws-v12.1.pt`, RVC `bang_200e.pth`·`bang.index`), 목표 목소리 녹음(`bang_wav16/`), 통화 녹음(`2.m4a`)을 둔다. **가중치와 녹음은 팀 안에서만 전달하고 Git에 올리지 않는다.**
