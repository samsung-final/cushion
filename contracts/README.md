# contracts

영역 사이에 주고받는 데이터의 약속을 정의하는 곳입니다. 네 영역이 동시에 작업하려면 이 약속이 먼저 정해져야 합니다.

| 약속 | 주는 쪽 → 받는 쪽 | 상태 |
|---|---|---|
| 통화 이벤트 형식(Kafka 토픽, 공통 필드) | `engine/` → `data-platform/` | 초안은 [아키텍처 문서 4.2~4.3절](../docs/architecture.md), 1주 차 확정 |
| 모델 지표 항목 | `data-platform/` 사내 → Databricks | 초안은 아키텍처 문서 4.8절 |
| 학습 데이터 목록 형식 | `data-platform/` → `models/` | 1주 차 작성 예정 |
| 대시보드용 Gold 테이블 구조 | `data-platform/` → `dashboard/` | 대시보드 구성 확정 후 작성 |

이 폴더를 바꾸는 PR은 주는 쪽과 받는 쪽 담당자가 모두 확인합니다.
