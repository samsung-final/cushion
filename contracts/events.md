# 통화 이벤트 형식 (schema_version 1)

`engine/`·상담원 화면 → Kafka → `data-platform/`(Flink) 사이의 약속. 설계 배경은 [아키텍처 4.2~4.3절](../docs/architecture.md), DB는 [db_erd.md](../docs/db_erd.md).
바꿀 때는 주는 쪽과 받는 쪽 담당자가 모두 확인하고, 필드 의미가 바뀌면 `schema_version`을 올린다.

## 공통 규칙

- JSON 한 줄 = 이벤트 하나. Kafka 메시지 키는 `call_id`(통화 밖 설정 변경은 `agent_id`).
- 시각은 **UTC, ISO 8601, 밀리초, `Z`로 끝남**: `2026-12-12T03:15:20.250Z`
- 음성·글자(받아 적기)·고객 정보는 넣지 않는다. **예외는 `call.transcript` 하나**: 상담원 화면에 띄우기만 하는 토픽이라 하루만 보관하고, Flink·DB·클라우드는 읽지 않는다.

| 공통 필드 | 형식 | 설명 |
|---|---|---|
| `schema_version` | 정수 | 지금 1 |
| `event_id` | UUID 문자열 | 중복 제거 기준 |
| `event_type` | 문자열 | 아래 토픽별 값 |
| `event_time` | 시각 | 일이 일어난 시각(엔진 기준) |
| `call_id` | `call-…` | 통화 밖 이벤트는 `null` |
| `agent_id` | `agent-…` | |
| `run_mode` | `live` \| `replay` | 파일 재생·가상 통화는 `replay` |
| `models` | 객체 | `{"judge","converter","vocoder","kws"}` 부품별 버전. `model_versions` 테이블에 있는 값 |

`models`와 `run_mode`는 엔진이 보내는 토픽(`call.*`)에만 넣는다.

## 토픽

| 토픽 | `event_type` | 보내는 곳 | 빈도 |
|---|---|---|---|
| `call.lifecycle` | `call_start`, `call_end` | 엔진 | 통화당 2건 |
| `call.anger` | `anger_score` | 엔진 | 조각마다(0.24초) |
| `call.abuse` | `abuse` | 엔진(욕설 필터) | 묵음·협박 감지 때 |
| `call.transcript` | `transcript` | 엔진(STT) | 고객 말 한 마디마다 |
| `call.termination` | `termination` | 기존 종료 시스템, 상담원 화면 | 경고 후 종료 때 |
| `agent.report` | `report` | 상담원 화면 | 신고 버튼 |
| `agent.feedback` | `feedback` | 상담원 화면 | "잘못 바뀜/잘못 묵음" 버튼 |
| `agent.control` | `control` | 상담원 화면 | 설정을 바꿀 때 |
| `protection.action` | `protection` | Flink | 규칙에 걸릴 때(1초 이내) |

예전 초안의 `call.conversion`은 `call.anger`에 합쳤다(조각마다 변환 여부·지연을 같이 보냄).

### call.lifecycle

| 필드 | 형식 | 설명 |
|---|---|---|
| `started_at` | 시각 | 두 이벤트 모두. `call_end`만 받아도 통화 행을 완성할 수 있게 |
| `ended_at` | 시각 | `call_end`만 |
| `end_reason` | `normal` \| `customer_hangup` \| `warned_termination` | `call_end`만 |
| `recording_ref` | 문자열 \| null | 기업 녹음 시스템의 통화 번호(음성은 쿠션이 저장하지 않음) |

### call.anger

| 필드 | 형식 | 설명 |
|---|---|---|
| `segment_seq` | 정수 ≥ 0 | 통화 안 조각 순번 |
| `duration_ms` | 정수 1~1000 | 조각 길이(지금 240) |
| `anger_score` | 0~1 \| null | 가장 최근 판단의 분노 확률(판단은 0.48초마다, 조용한 조각은 직전 값 유지). 첫 판단 전(통화 첫 1초)만 `null` |
| `judge_rule` | `early` \| `baseline` \| `wait` | `early`: 평소 목소리 전, 모델 ①을 엄격한 기준(시연 0.7)으로. `baseline`: 평소 목소리와 비교하는 모델 ②(0.4) 또는 ①. `wait`: 판단 전 |
| `baseline_ready` | 불리언 | 평소 목소리가 모였는지 |
| `angry` | 불리언 | 엔진이 분노로 본 조각(변환을 켠 뒤 2초 유지 포함). **폭언 노출 시간은 이 조각들의 `duration_ms` 합** |
| `conversion_enabled` | 불리언 | 상담원 설정에서 변환이 켜져 있는지 |
| `conversion_applied` | 불리언 | 이 조각이 실제로 변환됐는지(켜고 끌 때 0.24초씩 섞이므로 절반 넘게 변환이면 true) |
| `strength` | 0~1 | 변환 세기 |
| `latency_ms` | 정수 ≥ 0 | 조각 처리 시간 |

### call.abuse

묵음이 여러 조각 이어지면 **첫 조각에만** 하나 보낸다(낱말 하나 = 이벤트 하나). 협박도 같다.

| 필드 | 형식 | 설명 |
|---|---|---|
| `segment_seq`, `duration_ms` | | 해당 조각 |
| `offset_ms` | 정수 ≥ 0 | 통화 시작부터. 녹음에서 구간을 찾는 데 쓴다 |
| `kind` | `profanity` \| `threat` | |
| `action` | `mute` \| `alert` | 욕설은 묵음, 협박은 알림만(소리는 그대로) |
| `keyword_id` | 정수 \| null | `kws_keywords`의 번호. 지금 필터는 낱말을 알려 주지 않아 `null` |
| `score` | 실수 | 필터 점수(욕설: 합친 점수, 협박: CTC 점수) |

### call.transcript

받아 적은 고객 말 한 마디(STT). **상담원 화면 실시간 표시 전용**: 대시보드 백엔드가 그 상담원 화면에만 보내고 어디에도 저장하지 않는다. 관리자 화면에는 안 보인다. 토픽 보관은 하루. 욕설을 가리지 않고 그대로 보여 주며, 상담원이 보고 신고하거나 경고 후 종료한다.

| 필드 | 형식 | 설명 |
|---|---|---|
| `offset_ms` | 정수 ≥ 0 | 말이 시작된 때(통화 시작부터) |
| `duration_ms` | 정수 ≥ 0 | 말 길이 |
| `text` | 문자열, 1~500자 | 받아 적은 글 |
| `abuse` | `profanity` \| `threat` \| null | 이 말 구간에 욕설 필터가 묵음·협박 알림을 낸 적이 있으면 그 종류(둘 다면 `threat`) |

### call.termination

추가 필드 없음. 엔진·기존 종료 시스템 외에 상담원 화면의 "경고 후 종료" 버튼도 보낸다(실제 통화 끊기는 기존 전화 시스템이 한다). 같은 `call_id`의 `call_end`(`warned_termination`)와 별개로 온다.

### agent.report

| 필드 | 형식 |
|---|---|
| `source` | `button` \| `termination_system` |
| `reason` | `abuse` \| `threat` \| `sexual` \| `other` |

### agent.feedback

| 필드 | 형식 |
|---|---|
| `target` | `conversion` \| `mute` \| `threat_alert` |
| `segment_seq` | 정수 ≥ 0 |

### agent.control

| 필드 | 형식 |
|---|---|
| `conversion_enabled` | 불리언 |
| `auto_mode` | 불리언 (분노일 때만 자동으로 켬) |
| `strength` | 0~1 |
| `voice_id` | `kim` \| `choi` \| `bang` \| `cha` \| `tts_m` \| `tts_f` |
| `denoise_enabled` | 불리언 (고객 쪽 잡음 제거, 듣는 소리에만. 없으면 true) |

### protection.action (Flink → 대시보드)

| 필드 | 형식 | 설명 |
|---|---|---|
| `action_id` | 32자리 16진수 | `md5(agent_id, rule, 기준 구간)`. 같은 조치가 두 번 생기지 않게 |
| `rule` | `exposure_10m` \| `exposure_daily` \| `report` \| `termination` \| `threat` | |
| `kind` | `rest` \| `task_switch` \| `preserve_recording` | |
| `evidence_ms` | 정수 \| null | 규칙에 쓴 노출 시간 |
| `retention_hold` | 불리언 | 녹음 보존 요청(협박은 항상 true) |

**같은 `action_id`가 여러 번 올 수 있다**(키 기준 최신 값만 의미가 있는 upsert 토픽). 노출 근거 값(`evidence_ms`)이 고쳐지거나 Flink 작업이 다시 시작되면 다시 보낸다. 받는 쪽은 `action_id`로 한 번만 처리한다(대시보드 백엔드는 최근 5000개를 기억해 화면에 한 번만 띄움, DB는 기본 키로 덮어씀).

## 예시

```json
{"schema_version":1,"event_id":"0f8c…","event_type":"anger_score","event_time":"2026-12-12T03:15:20.250Z",
 "call_id":"call-sim-000123","agent_id":"agent-007","run_mode":"replay",
 "models":{"judge":"judge3-v1","converter":"conv-ko-team2","vocoder":"knnvc-hifigan","kws":"kws-v12.1"},
 "segment_seq":41,"duration_ms":240,"anger_score":0.87,"judge_rule":"baseline","baseline_ready":true,
 "angry":true,"conversion_enabled":true,"conversion_applied":true,"strength":0.8,"latency_ms":118}
```
