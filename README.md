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
            DASH["관리자 대시보드<br/>현황 · 추이 · 비용"]
            RAW[("원본 보관소<br/>Parquet")]
            MET["모델 지표 집계<br/>버전별 숫자만"]
            UI --> KAFKA
            KAFKA --> FLINK
            FLINK -- "1초 이내" --> ALERT
            FLINK -- "수 초" --> PG
            PG -- "화면별 뷰" --> DASH
            KAFKA --> RAW
            KAFKA --> MET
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
    class JUDGE,CONV,KWS engine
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

굵은 선은 음성, 가는 선은 이벤트(숫자), 점선은 저장하지 않고 참조만 하는 것입니다.

※ 원본 음성은 저장하지 않고, 고객 통화 음성으로는 재학습하지 않습니다.

### 운영 DB (PostgreSQL)

관리자 대시보드와 상담원 화면이 읽는 사내 DB입니다. 음성과 학습 데이터는 넣지 않고, 통화 중 나온 숫자 기록만 둡니다. 대시보드는 테이블을 직접 읽지 않고 화면별 뷰(`mart_*`)만 읽습니다. 칼럼·자료형·뷰는 [DB ERD 문서](docs/db_erd.md)에 있습니다.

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

## 폴더 구조

| 폴더 | 내용 | 주 담당 |
|---|---|---|
| [`contracts/`](contracts/) | 영역 사이의 약속(이벤트 형식, 테이블 구조) | 데이터 인프라(전원 합의) |
| [`engine/`](engine/) | 실시간 음성 처리: 시연 서버(`stream_gpu/`, 분노 감지·변환·욕설 묵음), Kafka 이벤트 전송(`events.py`), 가상 통화 생성기(`sim/`) | 실시간 음성 |
| [`models/`](models/) | 감정 변환·판별 모델 학습과 평가(`evc/`), 버린 시도 보관(`evc/archive/`) | 감정 변환 모델 |
| [`data-platform/`](data-platform/) | Kafka·Flink·PostgreSQL, 모델 지표 집계, Databricks 학습 데이터·모델 대시보드 | 데이터 인프라 |
| [`dashboard/`](dashboard/) | 관리자 대시보드, 비용 계산기 | 대시보드·검증 |
| [`docs/`](docs/) | 기획서, 계획서, 아키텍처, 결정 기록 | 전원 |

## 협업 규칙

- `main`에는 PR로만 합칩니다. 다른 팀원 1명이 확인한 뒤 합칩니다.
- 브랜치 이름은 영역이 보이게 짓습니다. 예: `feat/engine-latency`, `fix/models-vocoder`
- 영역 사이의 약속(`contracts/`)을 바꾸는 PR은 관련 담당자 모두가 확인합니다.
- 음성 데이터, 모델 가중치(`*.pt`), 비밀 정보(`.env`)는 커밋하지 않습니다.
- 진행 상황은 Slack `#스크럼`, 실험 결과는 `#실험결과`에 공유합니다.
- 작업 중 생긴 문제(기준 미달, 인프라 장애, 문서 불일치, 확인이 필요한 질문)는 [GitHub 이슈](https://github.com/samsung-final/cushion/issues)로 기록하고, 해결되면 결과를 남기고 닫습니다.

## 현재 상태 (12/11 기준)

- 감정 변환 사전 검증 완료(영어 공개 데이터 CREMA-D 기준). 재현 방법은 [`models/`](models/)에 있습니다.
- **한국어 3단계 감정 판별기 확정(12/3).** 처음 보는 화자에서 분노 84% 검출, 불안·당황 → 분노 오판 2.1%(성공 기준 10% 이하), 그 외 오판 8%. 기준선(그 고객의 평소 목소리) 판별이 기본이고, 기준선이 없는 통화 초반에만 엄격한 기준(0.9)을 함께 씁니다.
- AI Hub 한국어 데이터 수집 완료(16kHz로 줄여 약 22만 개 파일). 받는 방법은 [`data-platform/ingest/`](data-platform/ingest/)에 있습니다.
- **감정 변환은 "목표 목소리" 방식으로 전환(12/8).** 1차 변환 모델은 받아쓰기 수치는 좋았지만 블라인드 청취에서 자연스러움이 4.4 → 1.8점으로 떨어졌고(기계음), 보코더 재학습·발음 보존 학습도 해결하지 못했습니다. 지금은 차분한 실제 녹음 조각으로 바꿔 끼웁니다(kNN-VC). 분노 확률 0.99 → 0.22(세기 0.8), 목표 목소리 유사도 약 0.92, 실시간 글자 오류율 12~17%([#7](https://github.com/samsung-final/cushion/issues/7)). 상담원은 고객 본인이 아닌 차분한 목표 목소리(팀원 4명, TTS 남·여)를 듣습니다. 자세한 내용은 [`models/`](models/#목표-목소리-방식-128-현재-채택)에 있습니다.
- **처리 시간:** 0.24초 조각당 RTX 3050 105~140ms, T4 약 24ms. 노트북 CPU는 실시간 불가라 시연은 그래픽카드 PC 패키지(`engine/stream_gpu/`)로 합니다.
- **욕설 필터(방현수·차희성):** 소리 느낌 판별(WavLM)과 발음 받아 적기(CTC)를 합친 구조, 지금 모델 V12. 문턱을 실제 119 통화에서 잘못 묵음 시간당 10회에 맞추면 실제 전화 욕 46.2% 묵음(이전 모델 26.9%), 동물 뜻 "새끼" 묵음 16%. 존나·졸라는 강조어라 묵음하지 않습니다. 감정 판별과 독립으로 돕니다. 전화 음성으로 다시 학습(V13·CTC)하는 중입니다. 가중치와 자료는 팀 안에서만 공유합니다.
- **협박 알림(설계):** 협박 낱말은 묵음하지 않고 관리자 알림과 녹음 보존 요청으로 다룹니다. 낭독 녹음 기준 83% 감지, 실제 통화 오탐 시간당 0.55회지만, 실제 전화 음성의 협박은 아직 거의 못 잡아(0/12) 성능 숫자로 쓰지 않습니다.
- **통합 시연(12/11):** 한 서버에서 감정 판별기가 분노를 알아채면 자동으로 변환을 켜고, 욕설 조각은 묵음합니다. 시연 기준은 통화 초반 0.7, 평소 비교 0.4입니다(실시간에서 분노를 놓쳐 낮춤). CPU로 동작을 확인했고, 그래픽카드 속도는 아직 재지 않았습니다. 자세한 내용은 [`models/`](models/#통합-시연-감정-판별기--목소리-변환--욕설-묵음-1211)에 있습니다.
- **운영 DB 설계(12/11):** 관리자·상담원 화면 기준 테이블 14개와 화면별 뷰. 위 ERD와 [DB ERD 문서](docs/db_erd.md)에 있습니다.
- 모델 가중치, 녹음, 목표 목소리 재료는 Git에 올리지 않습니다.
- Kafka·Flink 파이프라인, DB 구축, 대시보드는 진행 전입니다.
