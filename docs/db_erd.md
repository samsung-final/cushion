# 쿠션 운영 DB ERD (2026-12-11)

사내 PostgreSQL. 관리자 대시보드와 상담원 화면이 읽는 테이블만 둔다.
음성, 0.25초마다 나오는 분노 점수 원본, 학습 데이터는 넣지 않는다(원본 이벤트는 Parquet 보관소, 음성은 기업 녹음 시스템, 학습은 Databricks).

## 원칙 (자료형을 좁게)

| 항목 | 규칙 |
|---|---|
| 시각 | `timestamptz(3)`, UTC 저장. 밀리초까지 |
| 길이 | 밀리초 `integer` + `CHECK (>= 0)`. 1분 창은 `CHECK (<= 60000)` |
| 점수·비율 | `real` + `CHECK (BETWEEN 0 AND 1)` |
| 정해진 값 | PostgreSQL `ENUM` (오타·새 값이 몰래 들어오지 않게) |
| 식별자 | 이벤트 형식의 문자열을 그대로, `varchar(n)` + 형식 `CHECK` (예: `^agent-[0-9]{3,6}$`) |
| 이벤트 키 | `uuid` (`event_id` 그대로, 중복 제거 기준) |
| 보호 조치 키 | `char(32)` = md5(agent_id, rule, 10분 구간). 같은 조치가 두 번 남지 않게 |
| NULL | 기본은 `NOT NULL`. NULL 허용은 "아직 없음"이 뜻이 있을 때만(통화 종료 전 `ended_at` 등) |
| 쓰기 | 화면은 DB에 직접 쓰지 않는다. 버튼·설정은 Kafka 토픽으로 보내고 Flink가 넣는다 |

## ERD

```mermaid
erDiagram
    teams ||--o{ agents : "소속"
    agents ||--o{ calls : "받음"
    agents ||--|| agent_settings : "현재 설정"
    agents ||--|| agent_status_live : "현재 상태"
    agents ||--o{ agent_exposure_1m : "1분 집계"
    agents ||--o{ conversion_usage_1d : "하루 사용률"
    agents ||--o{ protection_actions : "대상"
    calls ||--o{ abuse_events : "감지"
    calls ||--o{ agent_reports : "신고"
    calls ||--o{ agent_feedback : "오탐 신고"
    calls ||--o{ setting_changes : "통화 중 변경"
    calls |o--o{ protection_actions : "근거 통화"
    kws_keywords ||--o{ abuse_events : "낱말"
    model_versions ||--o{ calls : "판별기·변환·보코더·욕설 버전"

    teams {
        smallint team_id PK
        varchar(40) name "NOT NULL UNIQUE"
    }
    agents {
        varchar(16) agent_id PK "agent-007"
        smallint team_id FK
        varchar(40) display_name "가상 이름"
        date hired_on
        boolean active "DEFAULT true"
    }
    model_versions {
        varchar(32) version_id PK "judge3-v1, conv-ko-v1, kws-v12"
        model_component component "judge|converter|vocoder|kws"
        timestamptz(3) released_at
    }
    calls {
        varchar(24) call_id PK "call-000123"
        varchar(16) agent_id FK
        timestamptz(3) started_at
        timestamptz(3) ended_at "NULL = 통화 중"
        call_end_reason end_reason "normal|customer_hangup|warned_termination, NULL = 통화 중"
        run_mode run_mode "live|replay"
        varchar(32) judge_ver FK
        varchar(32) converter_ver FK
        varchar(32) vocoder_ver FK
        varchar(32) kws_ver FK
        varchar(128) recording_ref "기업 녹음 시스템의 통화 번호, 음성은 저장 안 함"
    }
    kws_keywords {
        smallint keyword_id PK
        varchar(16) word "씨발, 죽여버려 ..."
        abuse_kind kind "profanity|threat"
        abuse_action action "mute|alert"
        boolean active
    }
    abuse_events {
        uuid event_id PK
        varchar(24) call_id FK
        varchar(16) agent_id FK
        smallint keyword_id FK "NULL = 낱말 미상"
        abuse_kind kind "profanity|threat"
        timestamptz(3) event_time
        integer offset_ms "통화 시작부터, 녹음 구간 찾기용"
        integer segment_seq
        smallint duration_ms "CHECK 0~1000"
        real score "모델 점수"
        abuse_action action "mute|alert"
    }
    agent_reports {
        uuid event_id PK
        varchar(24) call_id FK
        varchar(16) agent_id FK
        timestamptz(3) event_time
        report_source source "button|termination_system"
        report_reason reason "abuse|threat|sexual|other"
    }
    agent_feedback {
        uuid event_id PK
        varchar(24) call_id FK
        varchar(16) agent_id FK
        timestamptz(3) event_time
        feedback_target target "conversion|mute|threat_alert"
        integer segment_seq
    }
    setting_changes {
        uuid event_id PK
        varchar(24) call_id FK "NULL = 통화 밖에서 변경"
        varchar(16) agent_id FK
        timestamptz(3) event_time
        boolean conversion_enabled
        real strength "CHECK 0~1"
        varchar(16) voice_id
    }
    agent_settings {
        varchar(16) agent_id PK
        boolean conversion_enabled
        boolean auto_mode "분노면 자동 변환"
        real strength "CHECK 0~1"
        varchar(16) voice_id "kim|choi|bang|cha|tts_m|tts_f"
        timestamptz(3) updated_at
    }
    agent_status_live {
        varchar(16) agent_id PK
        varchar(24) call_id "NULL = 통화 없음"
        agent_state state "idle|in_call|resting"
        real anger_now "CHECK 0~1, 최근 판단"
        boolean baseline_ready
        boolean conversion_on
        integer abuse_ms_10m "CHECK 0~600000"
        timestamptz(3) updated_at
    }
    agent_exposure_1m {
        varchar(16) agent_id PK
        timestamptz(3) window_start PK
        integer abuse_ms "CHECK 0~60000"
        real anger_avg "CHECK 0~1"
        real anger_max "CHECK 0~1"
        real converted_ratio "CHECK 0~1"
    }
    conversion_usage_1d {
        varchar(16) agent_id PK
        date day PK "Asia/Seoul 기준 날짜"
        integer anger_ms
        integer converted_ms "CHECK <= anger_ms"
        integer off_ms "상담원이 변환을 끈 시간"
    }
    protection_actions {
        char(32) action_id PK "md5(agent, rule, 10분 구간)"
        varchar(16) agent_id FK
        varchar(24) call_id FK "NULL = 하루 누적 규칙"
        timestamptz(3) created_at
        protection_rule rule "exposure_10m|exposure_daily|report|termination|threat"
        protection_kind kind "rest|task_switch|preserve_recording|notify_manager"
        integer evidence_ms "근거 노출 시간, NULL 허용"
        real evidence_score "근거 점수, NULL 허용"
        action_status status "open|acknowledged|done"
        timestamptz(3) acknowledged_at
        boolean retention_hold "녹음 보존 요청"
    }
```

## 화면 층 (뷰)

대시보드는 테이블을 직접 읽지 않고 아래 뷰만 읽는다. 테이블 구조가 바뀌어도 뷰만 맞추면 화면이 깨지지 않고, 권한도 뷰 단위로 나눈다.

| 층 | 무엇 | 쓰는 곳 |
|---|---|---|
| 원본 | `calls`, `abuse_events`, `agent_reports`, `agent_feedback`, `setting_changes` | Flink만 쓴다 |
| 집계 (Gold) | `agent_status_live`, `agent_exposure_1m`, `conversion_usage_1d`, `protection_actions`, `agent_settings` | Flink가 미리 계산해 넣는다 |
| 화면 (뷰) | 아래 표 | 대시보드는 여기만 읽는다 |

| 뷰 | 종류 | 읽는 테이블 | 화면 |
|---|---|---|---|
| `mart_admin_live` | 일반 뷰 | `agent_status_live`, `agents`, `teams`, `calls`(통화 중) | 관리자 실시간 운영 (수 초) |
| `mart_admin_protection` | 일반 뷰 | `protection_actions`, `agents`, `calls.recording_ref` | 관리자 보호 조치·협박 기록 (open 먼저) |
| `mart_admin_daily` | 구체화 뷰, 5분마다 새로 고침 | `agent_exposure_1m`(날짜별 합), `conversion_usage_1d`, `agent_reports`, `teams` | 관리자 분석·보고 |
| `mart_admin_abuse` | 구체화 뷰, 5분마다 새로 고침 | `abuse_events`, `kws_keywords` (날짜·종류·낱말별 횟수) | 관리자 욕설·협박 추이 |
| `mart_agent_me` | 일반 뷰 + 행 단위 보안(RLS) | 자기 `agent_status_live`, `agent_settings`, 오늘 `agent_exposure_1m` 합, open 상태 휴식 조치 | 상담원 화면 |

- 실시간 화면(`mart_admin_live`, `mart_agent_me`)은 구체화 뷰를 쓰지 않는다. 새로 고칠 때까지 옛날 값이라 늦어진다.
- 보호 조치 알림(1초 이내)은 뷰를 거치지 않고 `protection.action` 토픽을 바로 받는다.
- `mart_agent_me`에는 욕설 낱말 칸을 넣지 않는다. 상담원이 들은 욕을 화면에 다시 띄우지 않기 위해서다.
- Grafana 접속 계정은 관리자용·상담원용을 나누고, 각 계정에는 해당 뷰의 `SELECT` 권한만 준다.

## 화면별로 읽고 보내는 것

| 화면 | 읽는 뷰 | 보내는 토픽 (DB에 직접 쓰지 않음) |
|---|---|---|
| 관리자: 보호 조치 알림 | `protection.action` 토픽을 바로 받음, 기록은 `mart_admin_protection` | 확인 처리 → `status`, `acknowledged_at` |
| 관리자: 실시간 운영 | `mart_admin_live` | - |
| 관리자: 분석·보고 | `mart_admin_daily`, `mart_admin_abuse` | - |
| 관리자: 협박 알림 | `mart_admin_protection`(rule = threat), `mart_admin_abuse`(kind = threat) | - |
| 상담원: 내 상태·휴식 안내 | `mart_agent_me` | - |
| 상담원: 변환 설정 | `mart_agent_me` | `agent.control` |
| 상담원: 신고·오탐 버튼 | - | `agent.report`, `agent.feedback` |

## 정할 것

1. 보관 기간: 1분 집계와 이벤트 표를 얼마나 둘지(예: 1분 집계 90일, 보호 조치는 삭제하지 않음).
2. 아키텍처 4.6절 표에 없는 새 테이블: `teams`, `model_versions`, `kws_keywords`, `abuse_events`, `agent_reports`, `agent_feedback`, `setting_changes`. 확정되면 `contracts/`에 넣는다.

## 구현 (12/13)

- 실제 SQL: `data-platform/db/sql/` (01 스키마, 02 화면 뷰, 03 기준 정보). 이벤트 형식: `contracts/events.md`. Flink 작업: `data-platform/flink/jobs/cushion.sql`.
- 설계에서 바꾼 점
  - `agent_exposure_1m`에서 묵음·협박·신고·종료 횟수 칸을 뺐다. `mart_admin_daily`가 `abuse_events`·`agent_reports`에서 바로 센다(Flink 1.20에서 시간 칸이 있는 UNION ALL이 플래너 오류를 내서, 여러 토픽을 한 집계로 합치지 않았다).
  - `abuse_events.keyword_id`는 NULL 허용, `kind` 칸 추가. 지금 욕설 필터는 조각마다 묵음 여부·점수만 알려 주고 낱말은 알려 주지 않는다.
  - `agent_status_live`는 통화 중 조각으로만 갱신한다. 통화가 끝났는지는 화면 뷰가 `calls.ended_at`으로 판단해 대기로 보여 준다.
  - `protection_actions`는 트리거가 처음 시각과 관리자가 처리한 상태를 지킨다(Flink가 같은 조치를 다시 보내도 되돌아가지 않음).

