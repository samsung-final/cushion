# contracts

영역 사이에 주고받는 데이터의 약속을 정의하는 곳입니다.

| 약속 | 주는 쪽 → 받는 쪽 | 위치 |
|---|---|---|
| 통화 이벤트 형식(Kafka 토픽 9개, 공통 필드) | `engine/`, `dashboard/` → `data-platform/` | [events.md](events.md) |
| 화면이 읽는 뷰(`mart_*`) | `data-platform/` → `dashboard/` | [DB ERD 문서](../docs/db_erd.md) |
| 모델 지표 항목 | `data-platform/` 사내 → Databricks | [databricks/README.md](../data-platform/databricks/README.md) |

이 폴더를 바꾸는 PR은 주는 쪽과 받는 쪽 담당자가 모두 확인합니다.
