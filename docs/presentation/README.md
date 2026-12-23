# 최종 발표자료

[`쿠션_최종발표.html`](쿠션_최종발표.html)을 내려받아 브라우저로 연다(32쪽, 인터넷 없이 열림). ← → 넘기기, F 전체 화면, N 발표자 노트.

**저장소의 HTML에는 녹음과 영상이 없다.** 2·21·31쪽 통화 녹음(팀원 목소리), 10쪽 시연 영상, 32쪽 소프트뱅크 공식 영상은 Git에 올리지 않는다. 발표 때는 셋이 모두 들어간 `쿠션_최종발표_발표용.html`을 쓴다(팀 안에서 전달).

| 쪽 | 내용 |
|---|---|
| 1–5 | 표지, 통화 듣기, 조원, 일정, 목차 |
| 6–9 | 기획 배경, 기존 방식과 비교 |
| 10–13 | 시연, 상황별 처리, 상담원·관리자 화면 |
| 14–18 | 아키텍처, 파이프라인, DB, 모델 동작 흐름, 성능 |
| 19–23 | 기대 효과, 한계점, 쿠션 켜고 끄기, 마무리, Q&A |
| 24–32 | 부록: 모델 4종 설명, 비용 근거, 학습·검증 데이터, RVC 비교, SoftVoice 시연 |

## 다시 만들기

파이썬 기본 라이브러리만 쓴다.

```bash
python3 docs/presentation/src/build.py --no-media   # 쿠션_최종발표.html (저장소용)
python3 docs/presentation/src/build.py              # 쿠션_최종발표_발표용.html (media/ 파일을 넣음)
```

`media/`(Git 제외)에 둘 파일: `demo.mp4`, `softvoice_anger.mp4`, `call_open.mp3`, `call_raw.mp3`, `call_cushion.mp3`, `call_rvc.mp3`

| 파일 | 역할 |
|---|---|
| `src/deck.py` | 페이지 구성·그림·글. 내용을 고칠 때 여기를 고친다 |
| `src/build.py` | 그림·글꼴·영상·녹음을 HTML 하나에 넣음 |
| `src/base_1215.html` | 12/15 발표본. 그대로 쓰는 쪽을 여기서 가져온다 |
| `src/rvc_bars.json` | 31쪽 RVC 소리의 파형 높이 |
| `src/merge.json` | 최현서 발표본에서 합친 2·21·22쪽 |
| `src/notes.json` | 쪽별 발표자 노트(발표 대본). 24–30쪽은 대본 없음 |

## 발표에 쓴 수치의 출처

| 수치 | 조건 | 출처 |
|---|---|---|
| 분노 감지 86%, 오판 2.9%·9.4% | 평소 목소리와 비교할 때, 기준 0.4, 시험 5,605개. 통화 초반(비교 전)은 67% | [models/README.md](../../models/README.md) |
| 욕설 묵음 39.8%, 협박 31/35 | 실제 통화 욕설 / 협박 낱말이 든 시험 문장 | [models/kws/README.md](../../models/kws/README.md) |
| 욕설 받아 적기 85.1%, 119 오류 20.1% | stt-v1 최종 평가 | [models/stt/README.md](../../models/stt/README.md) |
| 잡음 대비 +6dB, 지연 16ms | 실제 녹음 잡음 96개 | [models/denoise/README.md](../../models/denoise/README.md) |
| 대시보드 조회 2.6초 → 0.002초 | 가상 데이터 300명·약 1달 | [data-platform/db/bench](../../data-platform/db/bench) |

글꼴 Pretendard는 SIL OFL 1.1(`src/Pretendard-LICENSE.txt`), 제품 아이콘은 Simple Icons(CC0)이고 상표권은 각 회사에 있다.
