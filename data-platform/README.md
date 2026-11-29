# data-platform

사내 이벤트 처리(Kafka·Flink·PostgreSQL)와 클라우드 데이터 파이프라인(Databricks)을 맡습니다. 설계는 [아키텍처 문서](../docs/architecture.md)에 있습니다.

## 사내 영역

| 구성 요소 | 역할 |
|---|---|
| Kafka | 엔진 이벤트를 받는 곳. 토픽 키는 `call_id`, 보관 7일 |
| Flink | 보호 조치 규칙(직전 10분 OVER 창), 상담원별 1분 집계 |
| PostgreSQL | 실시간 운영 현황, 보호 조치 이력 (모든 테이블에 기본 키) |
| 원본 수집기 | Kafka 모든 토픽을 가공 없이 Parquet로 보관 |
| 반출 게이트 | 허용 목록 항목만, ID는 HMAC 가명 처리 후 Databricks로 업로드 |

## Databricks

| 단계 | 학습 데이터 (배치) | 통화 이벤트 |
|---|---|---|
| 착륙 | 공개 음성 파일과 메타데이터를 Volume에 업로드 | 반출 게이트가 가명 이벤트 파일 업로드 |
| Bronze | 파일 목록, 원본 라벨 그대로 | 가명 원본 이벤트 |
| Silver | 감정 라벨 통일, 음질·길이 검사, 화자·문장 정리 | 중복 제거, 통화·상담원 단위 정리 |
| Gold | 학습용 "화남-차분" 쌍 목록, 학습·검증 분리 | 상담원별 폭언 노출, 보호 조치 통계, 일·주 집계 |

수집은 Auto Loader를 `Trigger.AvailableNow`로 10~30분마다 실행하고 끝냅니다. 계속 켜 두면 Free Edition 일일 사용 한도를 다 쓸 수 있습니다.

## 우선순위

1. Kafka → Flink → PostgreSQL (시연의 핵심)
2. 학습 데이터 파이프라인
3. 원본 수집기 → 반출 게이트 → Databricks 이벤트 계층
4. 재학습 관련 확장

1주 차 첫 작업: Free Edition에서 Volume 업로드와 Auto Loader가 실제로 되는지, Flink 1.20 + JDBC + PostgreSQL 연결을 작게 시험.
