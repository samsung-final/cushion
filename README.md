# 쿠션(CUSHION)

**딥러닝 기반 실시간 고객 음성 감정 완화 및 상담원 보호 데이터 플랫폼**

고객의 고함과 폭언을 상담원 귀에 닿기 전에 덜 화난 목소리로 바꾸고, 그 과정에서 쌓이는 데이터를 관리자 대시보드로 제공합니다. 기획 배경과 근거는 [기획서](docs/쿠션_기획서.docx), 성공 기준·일정·위험·손익분기는 [계획서](docs/쿠션_계획서.docx)에 있습니다. 최종 발표자료는 [docs/presentation](docs/presentation/)에 있습니다.

## 전체 구조

통화 음성과 운영 데이터는 사내(온프레미스)에만 두고, 클라우드(Databricks)는 공개 데이터로 모델을 만들고 관리하는 데만 씁니다. **사내 데이터는 나가지 않고, 모델만 들어옵니다.** 사내에서 클라우드로 나가는 것은 모델 단위 성능 지표뿐입니다. 이번 프로젝트에서는 노트북이 사내 서버 역할을 합니다. 자세한 설계는 [아키텍처 문서](docs/architecture.md)에 있습니다.

```mermaid
flowchart TB
    subgraph ONP["사내 (온프레미스) · 이번 프로젝트는 노트북 WSL"]
        direction TB
        subgraph VOICE["① 음성 경로 · 0.4초 이내"]
            direction LR
            CUST(["고객 음성"])
            subgraph ENG["쿠션 엔진 · 0.24초 조각"]
                direction TB
                JUDGE{{"감정 판별기<br/>분노인가?"}}
                CONV["목소리 변환<br/>차분한 목표 목소리"]
                KWS["욕설 감지<br/>욕설은 묵음 · 협박은 알림"]
                STT["받아 적기(STT)<br/>상담원 화면 자막"]
                DN["잡음 제거<br/>듣는 소리에만"]
                JUDGE -- "분노면 켬" --> CONV
            end
            AGENT(["상담원 헤드셋"])
            REC[("기업 통화 녹음<br/>변환 전 원본")]
            CUST ==> ENG ==> AGENT
            CUST -. "녹음은 기존 시스템" .-> REC
        end
        subgraph EVENT["② 이벤트 경로 · 음성 없이 숫자만"]
            direction LR
            UI["상담원 화면<br/>신고 · 변환 설정"]
            GEN[/"가상 통화 생성기<br/>파일 재생"/]
            KAFKA[["Kafka<br/>이벤트 토픽"]]
            FLINK["Flink<br/>보호 규칙 · 집계"]
            ALERT["보호 조치 알림<br/>휴식 · 협박"]
            PG[("PostgreSQL<br/>운영 DB")]
            DASH["관리자 대시보드<br/>현황 · 추이"]
            RAW[("원본 보관소<br/>Parquet")]
            MET["모델 지표 집계<br/>버전별 숫자만"]
            UI --> KAFKA
            KAFKA --> FLINK
            FLINK -- "1초 이내" --> ALERT
            FLINK -- "수 초" --> PG
            PG -- "화면별 뷰" --> DASH
            KAFKA -. "설계만" .-> RAW
            PG --> MET
        end
        GEN --> ENG
        ENG -- "이벤트" --> KAFKA
    end

    subgraph CLOUD["클라우드 (Databricks) · 운영 데이터는 들어오지 않음"]
        direction LR
        DATA[/"공개 데이터 · 팀원 녹음 · 합성 음성"/]
        MEDAL["Bronze → Silver → Gold<br/>학습 데이터"]
        TRAIN["학습<br/>노트북 · Colab"]
        MLF[("MLflow<br/>모델 등록")]
        MDASH["모델 대시보드<br/>재학습 판단"]
        DATA --> MEDAL --> TRAIN --> MLF
    end

    MET -- "모델 지표만 나감" --> MDASH
    MLF -- "모델 파일만 들어옴" --> ENG

    classDef voice fill:#ffe9d6,stroke:#e8833a,stroke-width:2px,color:#3b2412
    classDef engine fill:#fff4c2,stroke:#c9a200,stroke-width:2px,color:#3a3000
    classDef stream fill:#dfeeff,stroke:#3a7bd5,stroke-width:2px,color:#0f2a4d
    classDef store fill:#e3f5e8,stroke:#2e9e5b,stroke-width:2px,color:#0f3a1f
    classDef screen fill:#f1e6ff,stroke:#8a5cd6,stroke-width:2px,color:#2b1652
    classDef cloud fill:#eef1f5,stroke:#6b7a90,stroke-width:1.5px,color:#1d2330
    class CUST,AGENT voice
    class JUDGE,CONV,KWS,STT,DN engine
    class KAFKA,FLINK,GEN,MET stream
    class PG,RAW,REC store
    class DASH,ALERT,UI screen
    class DATA,MEDAL,TRAIN,MLF,MDASH cloud
    style ONP fill:#fbfcfe,stroke:#9aa7ba,stroke-width:2px
    style VOICE fill:#fff8f2,stroke:#e8833a,stroke-dasharray:5 3
    style EVENT fill:#f5f9ff,stroke:#3a7bd5,stroke-dasharray:5 3
    style ENG fill:#fffbe8,stroke:#c9a200
    style CLOUD fill:#f7f8fa,stroke:#6b7a90,stroke-width:2px,stroke-dasharray:6 4
```

굵은 선은 음성, 가는 선은 이벤트, 점선은 쿠션 밖의 기존 시스템이거나 아직 만들지 않은 것입니다. 원본 보관소와 Databricks의 학습 데이터·MLflow 부분은 설계만 있습니다. 이벤트는 숫자뿐이고, 예외인 고객 말 자막은 상담원 화면에 띄우기만 하며 DB에 저장하지 않습니다(Kafka 보관 1일).

※ 원본 음성은 저장하지 않고, 고객 통화 음성으로는 재학습하지 않습니다.

### 운영 DB (PostgreSQL)

관리자 대시보드와 상담원 화면이 읽는 사내 DB입니다. 음성과 학습 데이터는 넣지 않고, 통화 중 나온 숫자 기록만 둡니다. 대시보드는 테이블을 직접 읽지 않고 화면별 뷰(`mart_*`)만 읽습니다. 테이블 16개와 뷰 6개이고, 그중 하루 분석 뷰 2개는 계산 결과를 저장해 두고 5분마다 새로 고칩니다. 칼럼·자료형·뷰는 [DB ERD 문서](docs/db_erd.md)에 있습니다.

```mermaid
erDiagram
    teams ||--o{ agents : "소속"
    agents ||--o{ calls : "받음"
    agents ||--|| agent_settings : "현재 설정"
    agents ||--|| agent_status_live : "현재 상태"
    agents ||--o{ agent_exposure_1m : "1분 집계"
    agents ||--o{ conversion_usage_1d : "하루 사용률"
    agents ||--o{ protection_actions : "대상"
    calls ||--o{ abuse_events : "욕설·협박 감지"
    calls ||--o{ agent_reports : "신고"
    calls ||--o{ agent_feedback : "오탐 신고"
    calls ||--o{ setting_changes : "설정 변경"
    calls ||--o| call_stats : "조각 집계"
    calls |o--o{ protection_actions : "근거 통화"
    kws_keywords ||--o{ abuse_events : "낱말"
    model_versions ||--o{ calls : "모델 버전"

    teams {
        smallint team_id PK
    }
    agents {
        varchar(16) agent_id PK
        smallint team_id FK
    }
    model_versions {
        varchar(32) version_id PK
    }
    calls {
        varchar(24) call_id PK
        varchar(16) agent_id FK
        varchar(128) recording_ref "기업 녹음 시스템 참조"
    }
    kws_keywords {
        smallint keyword_id PK
        abuse_action action "mute|alert"
    }
    abuse_events {
        uuid event_id PK
        varchar(24) call_id FK
        smallint keyword_id FK
        integer offset_ms
    }
    agent_reports {
        uuid event_id PK
        varchar(24) call_id FK
    }
    agent_feedback {
        uuid event_id PK
        varchar(24) call_id FK
    }
    setting_changes {
        uuid event_id PK
        varchar(24) call_id FK
    }
    call_stats {
        varchar(24) call_id PK
    }
    dead_letters {
        bigserial id PK
        text table_name "못 들어간 행의 원래 테이블"
    }
    agent_settings {
        varchar(16) agent_id PK
    }
    agent_status_live {
        varchar(16) agent_id PK
    }
    agent_exposure_1m {
        varchar(16) agent_id PK
        timestamptz(3) window_start PK
    }
    conversion_usage_1d {
        varchar(16) agent_id PK
        date day PK
    }
    protection_actions {
        char(32) action_id PK
        varchar(16) agent_id FK
        varchar(24) call_id FK
        boolean retention_hold "녹음 보존 요청"
    }
```

## 실행

| 하고 싶은 것 | 방법 |
|---|---|
| 화면만 보기(가짜 데이터, 그래픽카드 필요 없음) | [dashboard/README.md](dashboard/README.md)의 "디자인 작업" |
| Kafka·Flink까지 실시간으로 | [dashboard/README.md](dashboard/README.md)의 "전체 실행" |
| 목소리 변환·욕설 묵음 듣기(NVIDIA 그래픽카드) | [engine/README.md](engine/README.md) |
| 발표자료 열기 | [docs/presentation](docs/presentation/) |

모델 가중치, 녹음, 목표 목소리 재료는 Git에 없습니다. 팀 안에서만 전달하며, 없으면 엔진은 실행되지 않습니다.

## 폴더 구조

| 폴더 | 내용 | 주 담당 |
|---|---|---|
| [`contracts/`](contracts/) | 영역 사이의 약속(이벤트 형식, 테이블 구조) | 데이터 인프라(전원 합의) |
| [`engine/`](engine/) | 실시간 음성 처리: 시연 서버(`stream_gpu/`, 분노 감지·변환·욕설 묵음·자막·잡음 제거), Kafka 이벤트 전송(`events.py`), 가상 통화 생성기(`sim/`) | 실시간 음성 |
| [`models/`](models/) | 감정 판별·목소리 변환(`evc/`), 욕설·협박 필터(`kws/`), 받아 적기(`stt/`), 잡음 제거(`denoise/`) | 모델별 담당 |
| [`data-platform/`](data-platform/) | Kafka·Flink·PostgreSQL, 모델 지표 집계, Databricks 학습 데이터·모델 대시보드 | 데이터 인프라 |
| [`dashboard/`](dashboard/) | 상담원 화면, 관리자 상황판, Grafana 분석 화면 | 대시보드·검증 |
| [`docs/`](docs/) | 기획서, 계획서, 아키텍처, DB ERD, 최종 발표자료(`presentation/`) | 전원 |

## 협업 규칙

- `main`에는 PR로만 합칩니다. 다른 팀원 1명이 확인한 뒤 합칩니다.
- 브랜치 이름은 영역이 보이게 짓습니다. 예: `feat/engine-latency`, `fix/models-vocoder`
- 영역 사이의 약속(`contracts/`)을 바꾸는 PR은 관련 담당자 모두가 확인합니다.
- 음성 데이터, 모델 가중치(`*.pt`), 비밀 정보(`.env`)는 커밋하지 않습니다.
- 진행 상황은 Slack `#스크럼`, 실험 결과는 `#실험결과`에 공유합니다.
- 작업 중 생긴 문제(기준 미달, 인프라 장애, 문서 불일치, 확인이 필요한 질문)는 [GitHub 이슈](https://github.com/samsung-final/cushion/issues)로 기록하고, 해결되면 결과를 남기고 닫습니다.

## 현재 상태 (12/22 기준)

| 영역 | 지금 동작하는 것 | 측정값 |
|---|---|---|
| 감정 판별 | 분노 / 불안·당황 / 그 외 3단계. 분노일 때만 변환 | 분노 86% 감지, 불안·당황 오판 2.9%, 그 외 오판 9.4%(평소 목소리와 비교, 기준 0.4). 비교 전 통화 초반은 67%(기준 0.7) |
| 목소리 변환 | 차분한 목표 목소리로 바꿈(kNN-VC). 세기 조절, 조각 끝 80ms를 더 듣고 변환 | 분노 확률 0.99 → 0.22(세기 0.8), 실시간 글자 오류율 12~17%(80ms 더 듣기 전 측정) |
| 욕설·협박 필터 | `kws-v12.1`. 욕설은 묵음, 협박은 소리를 그대로 두고 알림 | 실제 통화 욕설 39.8% 묵음, 협박 낱말이 든 시험 문장 31/35 감지 |
| 자막(STT) | `stt-v1`. Whisper large-v3-turbo를 미세 조정 | 119 실제 통화 글자 오류율 28.8% → 20.1%, 욕설 그대로 적기 85.1% |
| 잡음 제거 | `denoise-v3`. 듣는 사람 쪽 소리에만 | 실제 녹음 잡음에서 약 +6dB, 지연 16ms |
| 이벤트 처리 | Kafka → Flink → PostgreSQL. 1시간 중 10분 넘게 폭언에 노출되면 휴식 권고 | 저장한 집계를 읽어 2.2초 → 0.0014초(가상 300명·약 1달) |
| 화면 | 상담원 화면, 관리자 상황판, Grafana 분석 화면 | |
| 모델 운영 | 모델 버전별 지표 → Databricks 대시보드 | |

처리 시간은 RTX 3050에서 0.24초 조각당 평균 약 116ms입니다(변환·판별·욕설 필터·자막 함께, 80ms 더 듣기를 넣기 전 측정). 노트북 CPU로는 실시간 처리가 안 됩니다. 조건과 표본은 [`models/`](models/)와 각 모델의 README에 있습니다.

### 한계

- **실제 전화 교환기(PBX)에 연결하지 못했습니다.** 마이크, 브라우저 탭 소리, 녹음 파일로만 시험했습니다.
- **여러 통화를 한꺼번에 처리하는 시험은 하지 않았습니다.** 속도는 한 통화씩 쟀습니다.
- **변환하면 발음이 뭉개지는 경우가 있습니다**([#7](https://github.com/samsung-final/cushion/issues/7)). 다양한 목소리와 문장 녹음으로 다시 학습하는 것이 다음 방향입니다.
- **실제 통화 욕설의 약 60%는 거르지 못합니다.** 실제 119 전화의 협박은 시험 12개 중 0개를 잡았습니다.
- 연기한 화난 목소리 녹음에서 분노를 거의 잡지 못한 사례가 있습니다([#58](https://github.com/samsung-final/cushion/issues/58)).

### 아직 만들지 않은 것

원본 보관소(Parquet), Databricks의 학습 데이터 계층(Bronze → Silver → Gold)과 MLflow 모델 등록, 로그인·권한은 설계만 있습니다.
