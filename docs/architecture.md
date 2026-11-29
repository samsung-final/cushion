# 쿠션(CUSHION) 아키텍처

> 상태 (2026-11-29): 설계 초안. 1주 차 검증(아래 9절)에 따라 바뀔 수 있습니다.

## 1. 핵심 원칙

1. **음성은 사내에 둔다.** 통화 음성과 실명 데이터는 사내(온프레미스)를 벗어나지 않는다.
2. **데이터는 나가고, 모델은 들어온다.** 클라우드(Databricks)로는 가명 처리된 이벤트만 나가고, 학습된 모델 파일만 사내로 들어온다.
3. **지연 시간에 따라 경로를 나눈다.**

| 경로 | 목표 지연 | 용도 |
|---|---|---|
| 음성 경로 (쿠션 엔진 내부) | 0.5초 이내 | 목소리 변환. Kafka를 거치지 않는다 |
| 이벤트 경로 (Kafka → Flink → PostgreSQL) | 1~5초 | 실시간 운영 현황, 보호 조치 판단 |
| 분석 경로 (Databricks) | 10~30분 | 추이 분석, 보고, 학습 데이터 |

## 2. 배포 가정: 하이브리드

Databricks는 기업용도 클라우드(AWS·Azure·GCP)에서만 실행되고, 회사 하드웨어에 설치하는 방식은 확인되지 않았다. 그래서 "사내 + 회사 전용 클라우드 계정" 하이브리드를 가정한다.

| 구분 | 실제 도입 시 | 이번 프로젝트 구현 |
|---|---|---|
| 사내 영역 | 사내 서버 | 노트북 (WSL) 이 사내 서버 역할 |
| 클라우드 영역 | 기업용 Databricks, 회사 AWS 계정의 VPC, 서울 리전 | Databricks Free Edition |
| 사내 ↔ 클라우드 연결 | 전용선(Direct Connect)·VPN + PrivateLink. Databricks가 사내 Kafka를 직접 읽을 수도 있음 | Free Edition은 외부 접근이 막혀 있어 **파일 업로드**로 대신 |
| 반출 통제 | 반출 게이트 (연결 방식과 무관하게 유지) | 반출 게이트 |

## 3. 전체 구조

```
┌──────────────────────────── 사내 (온프레미스) ────────────────────────────┐
│                                                                          │
│  고객 음성 ─▶ 쿠션 엔진 ─▶ 상담원 헤드셋        ※ 시연 때는 별도 노트북 권장     │
│                │                                                         │
│                ▼ 이벤트 (상담원 ID 포함, UTC 시각, 구간 길이)                   │
│  가상 통화 생성기 ─▶ Kafka ──┬──▶ Flink ──────────────▶ PostgreSQL ─▶ 실시간 운영 화면
│  (부하 시험용)              │      │ (규칙, 1분 집계)                          │
│                           │      └──▶ protection.action 토픽 ─┐            │
│                           │                                  │            │
│                           └──▶ 원본 수집기 (모든 토픽 그대로) ◀───┘            │
│                                     │                                    │
│                                     ▼                                    │
│                              사내 원본 보관소 (실명, Parquet)                   │
│                                     │                                    │
│                                     ▼                                    │
│                              반출 게이트 (가명 처리, 허용 항목만)                 │
│                                     │                                    │
│  쿠션 엔진 ◀─ 모델 파일 ────────────────┼─────────────────────┐              │
└─────────────────────────────────────┼─────────────────────┼──────────────┘
                                      ▼ 단방향 업로드         │
┌──────────────────────── 클라우드 (Databricks) ─────────────┼──────────────┐
│  Volume ─▶ Auto Loader(10~30분마다 실행 후 종료)            │              │
│        ─▶ Bronze(가명 원본) ─▶ Silver ─▶ Gold ─▶ 분석·보고 대시보드         │
│  공개 음성 데이터셋 ─▶ Bronze ─▶ Silver ─▶ Gold(학습 쌍) ─▶ 학습(노트북·Colab) │
│  MLflow: 실험 기록, 모델 버전 ───────────────────────────────┘              │
└──────────────────────────────────────────────────────────────────────────┘
```

## 4. 구성 요소

| 구성 요소 | 저장소 폴더 | 담당 |
|---|---|---|
| 쿠션 엔진 | `engine/` | 실시간 음성 |
| Kafka·Flink·PostgreSQL·원본 수집기·반출 게이트 | `data-platform/` | 데이터 인프라 |
| 이벤트 형식, 테이블 구조 | `contracts/` | 데이터 인프라(전원 합의) |
| 감정 변환·판별 모델 학습 | `models/` | 감정 변환 모델 |
| 대시보드, 비용 계산기 | `dashboard/` | 대시보드·검증 |

### 4.1 쿠션 엔진 (담당: 실시간 음성)

- 음성을 0.2~0.3초 조각으로 잘라 처리한다.
- 분노 점수가 낮으면 원래 목소리를 그대로 넘기고, 높을 때만 변환한다(WavLM → 변환 모델 → 보코더).
- 변환이 늦거나 음질이 깨지면 **볼륨 낮추기**로 즉시 전환한다.
- 처리 결과는 이벤트로만 Kafka에 보낸다. **원본 음성은 저장하지 않는다.**
- 사전 시험에서 1초 음성 처리에 약 0.42초(노트북 CPU)가 걸렸다. 조각 단위 스트리밍 지연은 아직 측정하지 않았다.
- **CPU 경합 주의:** 변환은 CPU를 많이 쓴다. 같은 노트북에서 Kafka·Flink·부하 시험이 같이 돌면 0.5초 목표가 깨질 수 있다. 시연 때는 엔진을 별도 노트북에 두거나, Flink 병렬도와 엔진 스레드 수를 나눠 제한한다.

### 4.2 Kafka

- KRaft 모드 단일 브로커(Zookeeper 불필요).
- 모든 토픽의 키는 `call_id`. 한 통화의 이벤트 순서를 보장한다.
- 보관 기간 7일. 처리 로직을 고친 뒤 다시 흘려 처리(replay)할 수 있다.

| 토픽 | 보내는 곳 | 내용 | 빈도 |
|---|---|---|---|
| `call.lifecycle` | 엔진 | 통화 시작·종료 | 통화당 2건 |
| `call.anger` | 엔진 | 구간별 분노 점수 | 0.25초마다 |
| `call.conversion` | 엔진 | 변환 적용 여부, 세기, 처리 지연 | 변환할 때마다 |
| `agent.feedback` | 상담원 화면 | "오탐" 신고 | 가끔 |
| `protection.action` | Flink | 휴식 권고, 업무 전환 권고 | 규칙에 걸릴 때 |

이벤트 양 추정: 동시 통화 500건이어도 `call.anger`는 초당 약 2,000건이다.

### 4.3 이벤트 형식

스키마 레지스트리 없이 JSON을 쓰므로 아래 공통 필드를 필수로 둔다. 확정본은 `contracts/`에 두고, 바꿀 때는 주는 쪽과 받는 쪽 담당자가 모두 확인한다.

| 필드 | 설명 |
|---|---|
| `schema_version` | 형식이 바뀌면 올린다 |
| `event_id` | UUID. 중복 제거 기준 |
| `event_type` | `anger_score`, `conversion`, `call_start` 등 |
| `event_time` | **UTC**, ISO 8601, 밀리초까지 |
| `call_id`, `agent_id` | 엔진이 직접 넣는다. Flink에서 통화 정보와 조인할 필요가 없다 |
| `segment_seq`, `duration_ms` | 구간 순번과 길이. 폭언 노출 시간 계산에 필요 |

```json
{
  "schema_version": 1,
  "event_id": "4f9c1e2a-...",
  "event_type": "anger_score",
  "event_time": "2026-11-29T05:12:03.250Z",
  "call_id": "call-000123",
  "agent_id": "agent-007",
  "segment_seq": 41,
  "duration_ms": 250,
  "anger_score": 0.87,
  "model_version": "anger-v1"
}
```

### 4.4 Flink (담당: 데이터 인프라)

- **버전:** 1.20 계열 권장. PostgreSQL에 쓰는 JDBC 커넥터 호환이 안정적이다(설치 시 재확인).
- **방식:** Flink SQL 위주. 한 명이 맡으므로 자바 코드보다 빠르다.
- **필수 설정**
  - 이벤트 시간 처리, 늦게 온 이벤트는 5초까지 허용(watermark).
  - `table.exec.source.idle-timeout`: 통화가 적으면 빈 파티션 때문에 시간이 흐르지 않아 집계가 안 나온다. 일정 시간 뒤 빈 파티션을 무시한다.
  - 체크포인트 활성화.

**작업 1. 보호 조치 규칙 (몇 초 안에 판단)**

이벤트가 들어올 때마다 직전 10분을 계산하는 OVER 창을 쓴다. 1분 간격 슬라이딩 창을 쓰면 판단이 최대 1분 늦는다.

```sql
SELECT agent_id, event_time,
       SUM(CASE WHEN anger_score >= 0.8 THEN duration_ms ELSE 0 END) OVER (
         PARTITION BY agent_id ORDER BY event_time
         RANGE BETWEEN INTERVAL '10' MINUTE PRECEDING AND CURRENT ROW
       ) AS abuse_ms_10m
FROM call_anger
```

- `abuse_ms_10m >= 60000`이면 **휴식 권고**.
- 하루 누적 노출(상담원·날짜별 집계, 상태 보관 2일)이 30분 이상이면 **업무 전환 권고**.
- **기준값(0.8, 60초, 30분)은 근거 없는 예시다.** 시연하며 조정한다.
- 같은 상담원에게 권고가 반복 생성되지 않도록, `action_id = 해시(agent_id, rule_id, 10분 단위 시간 구간)`로 키를 만들어 덮어쓴다. 법적 조치 기록이라 **중복이 남으면 안 된다.**

**작업 2. 노출 집계**

- 상담원별 1분 단위: 폭언 노출 시간, 평균·최대 분노 점수, 변환 적용 비율
- 상담원별 현재 상태(최근 10분)

출력은 PostgreSQL(같은 키로 덮어쓰기, upsert)과 `protection.action` 토픽.

### 4.5 PostgreSQL (실시간 운영용)

Flink가 재시작해서 같은 결과를 두 번 써도 망가지지 않게 모든 테이블에 기본 키를 둔다.

| 테이블 | 기본 키 | 내용 |
|---|---|---|
| `agents` | `agent_id` | 상담원 정보 (가상 데이터) |
| `calls` | `call_id` | 통화 시작·종료, 상담원 |
| `agent_exposure_1m` | `agent_id, window_start` | 상담원별 1분 집계 |
| `agent_status_live` | `agent_id` | 상담원별 현재 상태 |
| `protection_actions` | `action_id` | 보호 조치 이력 (시각, 상담원, 종류, 근거 수치) |

### 4.6 원본 수집기와 사내 원본 보관소

- Kafka의 **모든 토픽을 가공 없이** Parquet 파일로 떨군다. Flink와 별도로 둔다.
- 이유: 클라우드 Bronze가 "Flink 결과"가 아니라 "원본"이어야 하고, Kafka 보관 기간(7일)이 지나도 원본이 남아야 한다.
- 실명이 붙은 원본은 사내에만 둔다.

### 4.7 반출 게이트 (담당: 데이터 인프라)

| 구분 | 항목 |
|---|---|
| 내보냄 | 분노 점수, 시각, 구간 길이, 변환 여부·세기, 처리 지연, 보호 조치 종류·근거 수치, 모델 버전 |
| 내보내지 않음 | 음성, 대화 내용, 고객 전화번호, 상담원 실명 |
| 가명 처리 | `agent_id`, `call_id`는 사내에만 있는 비밀값으로 해시(HMAC)해 바꾼다. 클라우드에서는 원래 ID를 알 수 없다 |

허용 목록(allow-list) 방식: 목록에 없는 필드는 자동으로 빠진다.

### 4.8 Databricks (담당: 데이터 인프라, 학습은 감정 변환 모델 담당과 협업)

**통화 이벤트**

| 계층 | 내용 |
|---|---|
| Bronze | 반출 게이트를 통과한 가명 원본 이벤트 |
| Silver | 중복 제거(`event_id`), 형식 검증, 통화·상담원 단위 정리 |
| Gold | 상담원·팀별 일·주 집계, 보호 조치 통계, 비용 계산용 지표 |

**학습 데이터**

| 계층 | 내용 |
|---|---|
| Bronze | 공개 음성 데이터셋 파일 목록과 원본 라벨 |
| Silver | 감정 라벨 통일(4종·7종 → 공통 기준), 음질·길이 검사, 빈 파일 제외 |
| Gold | "화남-차분" 학습 쌍(같은 화자·같은 문장), 학습·검증 분리(화자 기준) |

- **수집:** Auto Loader를 `Trigger.AvailableNow`로 10~30분마다 실행하고 끝낸다. 계속 켜 두면 Free Edition 일일 사용 한도를 다 쓸 수 있다.
- **학습:** WavLM 특징 추출과 학습은 노트북이나 Colab에서 한다. 실험 기록과 모델 버전은 MLflow에 남긴다.
- **배포:** 확정된 모델 파일을 사내 쿠션 엔진이 내려받는다.

### 4.9 대시보드 (담당: 대시보드·검증, 구성 검토 중)

| 화면 | 후보 도구 | 보는 것 | 갱신 |
|---|---|---|---|
| 실시간 운영 화면 | Grafana (PostgreSQL 연결) | 통화 중 상담원, 분노 점수, 보호 조치 알림 | 1~5초 |
| 분석·보고 화면 | Databricks AI/BI 대시보드 | 일·주 추이, 팀별 노출, 비용 계산 | 10~30분 |

Grafana를 쓰면 대시보드가 두 곳이 된다. 어느 쪽을 메인으로 보여 줄지 정해야 한다.

## 5. 개인정보와 학습 데이터 원칙

- 원본 음성은 저장하지 않는다.
- 실제 통화 음성으로는 학습하지 않는다. **학습은 공개 데이터셋으로만** 한다.
- "오탐" 신고는 음성 없이 이벤트로만 남기고, **오탐률 모니터링**에 쓴다.
  - WavLM 특징값만 저장하는 방식도 쓰지 않는다. 우리가 쓰는 보코더가 그 특징값을 다시 목소리로 바꿀 수 있어 사실상 음성 저장과 같다.
  - 실제 통화로 재학습하려면, 신고 구간만 짧게 동의를 받아 저장하는 별도 정책이 필요하다(이번 범위 밖).

## 6. 설치와 자원 (사내 영역 = 노트북 WSL)

Docker는 설치돼 있지 않다. Java 17이 있어 Kafka와 Flink는 바이너리로 직접 실행한다.

| 구성 요소 | 방식 | 메모리 추정 |
|---|---|---|
| Kafka | KRaft 단일 브로커 | 약 1GB |
| Flink | JobManager 1 + TaskManager 1 | 약 2~3GB |
| PostgreSQL | apt 설치 (sudo 필요) | 약 0.5GB |
| 쿠션 엔진 | Python | 약 2~3GB |
| 합계 | | 약 6~8GB / WSL 14GB |

## 7. 구현 우선순위 (데이터 인프라 1인)

1. Kafka → Flink → PostgreSQL (시연의 핵심)
2. 학습 데이터 파이프라인 (모델 담당이 기다린다)
3. 원본 수집기 → 반출 게이트 → Databricks 이벤트 계층
4. 재학습 관련 확장

## 8. "왜 Kafka, 왜 Flink?"

- **Kafka:** 엔진, 가상 통화 생성기, Flink, 원본 수집기, 상담원 화면이 서로를 몰라도 되게 분리한다. 7일 보관으로 다시 흘려 처리할 수 있다.
- **Flink:** "최근 10분 누적 60초" 같은 시간 창 기반 상태 계산을 이벤트 시간 기준으로 정확히 하고, 늦게 온 이벤트도 제자리에 넣어 계산한다. 보호 조치 판단의 핵심이다.
- 이벤트 양만 보면 Python 프로그램으로도 처리할 수 있다. Flink를 쓰는 근거는 양이 아니라 위의 시간·상태 처리다.

## 9. 1주 차에 확인할 것

- [ ] Databricks Free Edition에서 노트북 → Volume 업로드가 되는지
- [ ] Free Edition에서 Auto Loader(`AvailableNow`)가 도는지
- [ ] Flink 1.20 + JDBC 커넥터 + PostgreSQL 연결
- [ ] 쿠션 엔진의 조각 단위 스트리밍 지연, Kafka·Flink와 같이 돌릴 때의 지연
- [ ] 대시보드 메인 도구 결정 (Grafana / Databricks)
- [ ] 보호 조치 규칙 기준값을 정할 근거

## 10. 설계 검토에서 고친 점

| 초안 | 문제 | 수정 |
|---|---|---|
| 오탐 구간으로 재학습 | 원본 음성을 저장하지 않으면 재학습 불가 | 학습은 공개 데이터셋, 신고는 오탐률 모니터링에만 |
| Flink 결과를 Bronze로 전송 | Bronze가 원본이 아니고, 7일 뒤 원본 소실 | 원본 수집기를 별도로 둠 |
| 기본 워터마크 설정 | 통화가 적으면 집계가 영원히 안 나옴 | 빈 파티션 무시 설정 |
| 한 노트북에 모두 실행 | 음성 지연이 깨질 수 있음 | 시연 때 엔진 분리, 자원 제한 |
| Databricks 스트리밍 상시 실행 | 일일 사용 한도 소진 | `AvailableNow`로 주기 실행 |
| Flink에서 통화 정보 조인 | 불필요한 상태 관리 | 엔진이 상담원 ID를 직접 넣음 |
| 1분 슬라이딩 창으로 규칙 판단 | 판단이 최대 1분 늦음 | OVER 창으로 이벤트마다 판단 |
| 보호 조치 단순 삽입 | 재시작 시 중복 기록 | 고유 키로 덮어쓰기 |

## 참고 자료

- [Configure a customer-managed VPC (Databricks)](https://docs.databricks.com/aws/en/security/network/classic/customer-managed-vpc.html)
- [Enable private connectivity using AWS PrivateLink (Databricks)](https://docs.databricks.com/aws/security/network/classic/privatelink)
- [Configure inbound PrivateLink (Databricks)](https://docs.databricks.com/aws/en/security/network/front-end/front-end-private-connect)
- [Supported regions (Databricks)](https://docs.databricks.com/aws/en/resources/supported-regions.html)
- [Features with limited regional availability (Databricks)](https://docs.databricks.com/resources/feature-region-support)
- [Databricks Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations)
