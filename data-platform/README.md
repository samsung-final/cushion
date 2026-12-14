# data-platform

사내 이벤트 처리(Kafka·Flink·PostgreSQL)와 Databricks 모델 운영 플랫폼을 맡습니다. 설계는 [아키텍처 문서](../docs/architecture.md)에 있습니다.

## 실행 (12/13 구현)

```bash
cd data-platform
docker compose up -d --build                     # PostgreSQL·Kafka·Flink (메모리 상한 합계 약 3.5GB). DB만이면 up -d postgres
python3 db/seed/seed_fake.py --agents-only | docker exec -i cushion-postgres psql -U cushion -d cushion -q   # 상담원 12명
docker compose run --rm flink-sql                # Flink 작업 제출 (화면 http://localhost:8081)
pip install confluent-kafka                      # 가상 통화 생성기용
KAFKA_BOOTSTRAP=localhost:9092 python3 ../engine/sim/call_simulator.py --agents 12 --minutes 10 --hot agent-001
```

- 대시보드 미리 보기만 필요하면 Kafka·Flink 없이 `python3 db/seed/seed_fake.py | docker exec -i cushion-postgres psql -U cushion -d cushion -q` (가짜 7일치).
- 대시보드는 `mart_*` 뷰만 읽는다. 알림은 `protection.action` 토픽을 구독한다.
- 가상 통화 생성기의 `--agents`는 DB에 넣은 상담원 수(12)를 넘기지 않는다. 없는 상담원 ID는 외래 키에 걸려 Flink 작업이 3번 재시작 후 멈춘다.
- 학습·시연 중에는 `docker compose stop`으로 메모리를 돌려받는다.
- **Flink 작업이 도는 중에 `seed_fake.py`(기존 기록을 지우고 새로 넣음)를 실행하지 않는다.** Flink가 들고 있던 지운 통화의 알림을 쓰다가 외래 키 오류로 3번 재시작 후 멈춘다. 다시 넣으려면 생성기를 멈추고 → 넣고 → 지난 이벤트를 건너뛰고 → 작업을 다시 제출한다:
  ```bash
  python3 db/seed/seed_fake.py | docker exec -i cushion-postgres psql -U cushion -d cushion -q
  # http://localhost:8081 에서 기존 작업 Cancel 후
  docker exec cushion-kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --group cushion-flink --reset-offsets --all-topics --to-latest --execute
  docker compose run --rm flink-sql
  ```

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
| `db/` | 테이블·뷰·역할 SQL(`sql/`, DB를 처음 만들 때 번호 순서로 실행), 가짜 데이터(`seed/`) |
| `kafka/` | 토픽 목록과 생성 스크립트 |
| `flink/` | Flink 이미지와 작업 SQL |
| `ingest/` | AI Hub 데이터 받기(학습용) |

## 사내 영역 (운영 데이터는 사내에만)

| 구성 요소 | 역할 |
|---|---|
| Kafka | 엔진·상담원 화면·신고·종료 이벤트 수신. 토픽 키는 `call_id`, 보관 7일 |
| Flink | 보호 조치 알림(처리 시간 기준, 도착 즉시, 1초 이내), 기록·집계(이벤트 시간 기준, 늦은 이벤트 5초 대기), 신고·종료 즉시 휴식 권고, 변환 사용률 집계 |
| PostgreSQL | 실시간 운영 현황, 보호 조치 이력, 상담원 설정 (모든 테이블에 기본 키) |
| 원본 수집기 | Kafka 모든 토픽을 가공 없이 Parquet로 사내 보관 (클라우드로 보내지 않음) |
| 모델 지표 집계 | 모델 버전별 오탐 신고율, 변환 적용·끈 비율, 불안·당황 판정 비율, 처리 지연을 하루 단위로 집계해 Databricks로 전송 (상담원·통화·고객 정보 없음) |

## Databricks (모델 운영 플랫폼)

| 계층 | 학습 데이터 | 모델 지표 |
|---|---|---|
| Bronze | 공개 데이터(CREMA-D, AI Hub)·팀원 녹음·합성 음성의 파일 목록과 원본 라벨 | 사내에서 올라온 지표 파일 |
| Silver | 감정 라벨 통일, 음질·길이 검사, 빈 파일 제외 | - |
| Gold | 감정 판별 학습 세트, "화남-차분" 변환 학습 쌍, 학습·검증 분리, 데이터 버전 | 모델 버전별·날짜별 성능 추이 → 모델 대시보드 |

수집은 Auto Loader를 `Trigger.AvailableNow`로 주기 실행하고 끝냅니다. 계속 켜 두면 Free Edition 일일 사용 한도를 다 쓸 수 있습니다.

## 우선순위

1. Kafka → Flink → PostgreSQL (시연의 핵심)
2. 학습 데이터 파이프라인 (1~2주 차엔 모델 담당이 로컬 전처리로 학습, 2주 차에 이관)
3. 모델 지표 집계 → 모델 대시보드 → 재학습 순환 한 바퀴
4. 원본 수집기 (사내 보관)
5. 부하 시험

1주 차 첫 작업: Free Edition에서 Volume 업로드, Auto Loader, MLflow 모델 등록·다운로드가 되는지, AI Hub 데이터를 외부 클라우드에 올려도 되는지(이용 약관), Flink 1.20 + JDBC + PostgreSQL 연결을 작게 시험.
