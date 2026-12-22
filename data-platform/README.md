# data-platform

사내 이벤트 처리(Kafka·Flink·PostgreSQL)와 Databricks 모델 운영 플랫폼을 맡습니다. 설계는 [아키텍처 문서](../docs/architecture.md)에 있습니다.

## 실행

```bash
cd data-platform
docker compose up -d --build                     # PostgreSQL·Kafka·Flink (메모리 상한 합계 약 3.5GB). DB만이면 up -d postgres
python3 db/seed/seed_fake.py --agents-only | docker exec -i cushion-postgres psql -U cushion -d cushion -q   # 상담원 12명
docker compose run --rm flink-sql                # Flink 작업 제출 (화면 http://localhost:8081)
pip install confluent-kafka                      # 가상 통화 생성기용
KAFKA_BOOTSTRAP=localhost:9092 python3 ../engine/sim/call_simulator.py --agents 12 --minutes 15 --hot agent-001
```

- 대시보드 미리 보기만 필요하면 Kafka·Flink 없이 `python3 db/seed/seed_fake.py | docker exec -i cushion-postgres psql -U cushion -d cushion -q` (가짜 7일치).
- 대시보드는 `mart_*` 뷰만 읽는다. 알림은 `protection.action` 토픽을 구독한다.
- **잘못된 행은 작업을 멈추지 않는다(dead letter, #32).** Flink가 DB에 쓸 때 들어갈 수 없는 행은 오류 대신 `dead_letters` 테이블로 빠진다(`db/sql/05_dead_letters.sql`의 트리거).
  - 잡는 것: 없는 상담원·통화·모델 버전을 가리키는 행, 빈 필수 칸, 테이블 값 검사(CHECK) 위반(예: 종료가 시작보다 빠른 통화, 1분 노출 60초 초과)
  - 못 잡는 것: 칸 형식 자체가 틀린 값(목록에 없는 ENUM 값, 상담원·통화 ID 형식 위반). DB가 검사 전에 거부해 작업이 재시작을 반복한다 → 상황판 "데이터 처리: 멈춤"
  - 통화 행보다 그 통화의 상태·알림 행이 먼저 쓰인 경우(싱크끼리 순서가 보장되지 않음)는 대시보드 백엔드가 10초마다 `replay_dead_letters()`로 다시 넣는다. 백엔드가 꺼져 있으면 켜질 때까지 기다린다.
  - 끝까지 남는 행은 정말 어긋난 데이터다. `SELECT table_name, reason, created_at FROM dead_letters WHERE replayed_at IS NULL;`로 보고 지운다. 관리자 상황판 맨 위 "데이터 처리" 칸에 남은 건수가 나온다.
- **재시작:** DB·Kafka가 잠깐 끊기면 작업이 1초 → 2초 → … 최대 1분 간격으로 횟수 제한 없이 재시작하고, 돌아오면 이어서 돈다(FAILED로 멈추지 않음).
- 가상 통화 생성기의 `--agents`는 DB에 넣은 상담원 수(12)를 넘기지 않는다. 없는 상담원 ID의 행은 모두 `dead_letters`로 빠진다.
- 가상 통화 생성기 강도: 기본 `--intensity normal`(평상시, 상황판 대부분 초록·가끔 노랑·빨강은 많아야 1자리), `--intensity high`(예전 강도, 거의 전부 빨강, 부하·알림 시험용). 시연에서 한 사람만 위험하게 보이려면 `--hot agent-00N`
- 실제 엔진을 한 상담원(예: agent-001)으로 돌리면서 나머지 좌석을 채울 때는 `--skip agent-001`(그 상담원의 설정·통화를 생성기가 덮어쓰지 않게)
- 통화별 조각 집계 `call_stats`(변환 적용 시간·처리 지연, Databricks 모델 지표용): `db/sql/06_call_stats.sql`
- 휴식 권고 기준은 직전 1시간 중 10분, 업무 전환 권고는 하루 30분(`flink/jobs/cushion.sql`). 칸 이름 `abuse_ms_10m`과 규칙 이름 `exposure_10m`은 예전 이름 그대로이고 값은 1시간 합계다
- 대시보드 조회 속도 측정: [`db/bench/`](db/bench/)
- 1시간 노출은 마지막 조각이 1시간보다 오래되면 0으로 보인다(통화가 끝난 뒤 빨강이 남지 않게)
- **Flink 작업이 도는 중에 `seed_fake.py`(기존 기록을 지우고 새로 넣음)를 실행하지 않는다.** 작업은 멈추지 않지만, Flink가 들고 있던 지운 통화의 이벤트가 `dead_letters`에 쌓인다.
- **작업 다시 띄우기:** `bash flink/resubmit.sh` — 작업 취소 후 **멈춘 자리부터 이어서** 읽는다(마지막 체크포인트 위치, 10초마다 기록). 멈춰 있던 동안의 이벤트도 모두 DB에 들어간다. 진행 중이던 시간 창(현재 1분 노출, 최근 1시간 합계)만 새로 센다.
  - 가짜 데이터를 지우고 다시 넣은 뒤에만 `bash flink/resubmit.sh --skip-backlog`(지난 이벤트를 버리고 맨 끝부터). 순서: 생성기 멈춤 → seed → 이 명령.
  - `kafka-consumer-groups --all-topics`는 위치를 기록한 토픽만 옮겨서 빠지는 토픽이 생기므로 쓰지 않는다(스크립트가 토픽을 하나씩 지정).

### 기존 DB 갱신

DB를 새로 만들면 필요 없다. 이미 쓰던 DB는 아직 실행하지 않은 파일만 번호 순서로 실행한다(저장소 맨 위 폴더에서).

```bash
docker exec -i cushion-postgres psql -U cushion -d cushion -v ON_ERROR_STOP=1 < data-platform/db/migrations/007_exposure_1h.sql
cd data-platform && bash flink/resubmit.sh       # 표에 "필요"라고 적힌 파일을 실행한 뒤 한 번
```

| 파일 | 내용 | Flink 다시 띄우기 |
|---|---|---|
| `001_live_views.sql` | 화면용 칼럼을 뷰에 추가 | |
| `002_dead_letters.sql` | 잘못된 행을 따로 모으는 테이블 | |
| `003_stale_exposure.sql` | 오래된 노출 값을 0으로 표시 | |
| `004_call_stats.sql` | 통화별 조각 집계 | 필요 |
| `005_denoise_setting.sql` | 상담원 설정에 잡음 제거 | 필요 |
| `006_kws_v12_1.sql` | 욕설 필터 `kws-v12.1` 등록 | |
| `007_exposure_1h.sql` | 휴식 권고 기준 1시간 중 10분 | 필요 |

### 접속 정보 (로컬 개발용, 이 PC에서만 접속됨)

| 무엇 | 값 |
|---|---|
| PostgreSQL | host `localhost`, port **`5433`**, database `cushion`, user `cushion`, password `cushion_dev` (전체 권한) |
| PostgreSQL 읽기 전용 | user `grafana`, password `grafana_dev` (`mart_*` 뷰만, `db/sql/04_roles.sql`) |
| Kafka | `localhost:9092` (컨테이너끼리는 `kafka:29092`). 토픽 목록 `kafka/topics.txt` |
| Flink 화면 | http://localhost:8081 |
| Grafana | http://localhost:3000, 편집 `admin` / `cushion_dev` |

- 포트가 5432가 아니라 5433인 이유: Windows에 PostgreSQL이 깔려 있으면 5432를 이미 써서 그쪽에 붙는다.
- 비밀번호는 `docker-compose.yml`의 기본값이다. 바꾸려면 이 폴더에 `.env`를 만들어 `POSTGRES_PASSWORD=...`(Git에 안 올라감), `flink/jobs/cushion.sql`의 JDBC 비밀번호도 같이 바꾼다. **DB를 처음 만들 때만 적용**되므로 바꾼 뒤엔 `docker compose down -v`로 지우고 다시 띄운다.
- 실제 운영 데이터를 넣을 때는 기본 비밀번호를 쓰지 않는다.

### 폴더

| 폴더 | 내용 |
|---|---|
| `db/` | 테이블·뷰·역할 SQL(`sql/`, DB를 처음 만들 때 번호 순서로 실행), 가짜 데이터(`seed/`), 기존 DB 갱신(`migrations/`), 조회 속도 측정(`bench/`) |
| `kafka/` | 토픽 목록과 생성 스크립트, 다른 PC의 엔진 연결 |
| `flink/` | Flink 이미지와 작업 SQL |
| `metrics/` | 모델 지표를 집계해 Databricks로 올리기 |
| `databricks/` | 모델 지표 테이블과 모델 대시보드 |
| `model_registry/` | 모델 버전을 MLflow에 등록하고 사내 가중치와 대조 |
| `ingest/` | AI Hub 데이터 받기(학습용) |

## 사내 영역 (운영 데이터는 사내에만)

| 구성 요소 | 역할 |
|---|---|
| Kafka | 엔진·상담원 화면·신고·종료 이벤트 수신. 토픽 키는 `call_id`, 보관 7일(고객 말 자막 `call.transcript`만 1일) |
| Flink | 보호 조치 알림(처리 시간 기준, 도착 즉시, 1초 이내), 기록·집계(이벤트 시간 기준, 늦은 이벤트 5초 대기), 신고·종료 즉시 휴식 권고, 변환 사용률 집계 |
| PostgreSQL | 실시간 운영 현황, 보호 조치 이력, 상담원 설정 (모든 테이블에 기본 키) |
| 원본 수집기(설계만) | Kafka 모든 토픽을 가공 없이 Parquet로 사내 보관 (클라우드로 보내지 않음) |
| 모델 지표 집계 | PostgreSQL에서 모델 버전별 오탐 신고율, 변환 적용·끈 비율, 처리 지연을 하루 단위로 집계해 Databricks로 전송 (상담원·통화·고객 정보 없음) |

## Databricks (모델 운영 플랫폼)

실행 방법은 [databricks/README.md](databricks/README.md). 지금 구현한 것은 모델 지표 → Bronze → Gold → 모델 대시보드와 MLflow 모델 등록([model_registry/](model_registry/))이다. 학습 데이터 계층은 설계만 있다.

| 계층 | 학습 데이터(설계) | 모델 지표(구현) |
|---|---|---|
| Bronze | 공개 데이터(CREMA-D, AI Hub)·팀원 녹음·합성 음성의 파일 목록과 원본 라벨 | 사내에서 올라온 지표 파일 |
| Silver | 감정 라벨 통일, 음질·길이 검사, 빈 파일 제외 | - |
| Gold | 감정 판별 학습 세트, "화남-차분" 변환 학습 쌍, 학습·검증 분리, 데이터 버전 | 모델 버전별·날짜별 성능 추이 → 모델 대시보드 |

지표 파일은 `COPY INTO`로 읽고, 작업은 지표를 올릴 때만 돌립니다(일정 없음).
