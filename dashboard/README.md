# dashboard

관리자 대시보드와 비용 계산기입니다. 세부 구성은 검토 중입니다.

후보 도구:
- Grafana(PostgreSQL 연결): 실시간 운영 화면(1~5초 갱신)에 적합. 대시보드가 Databricks와 두 곳이 됨
- Databricks AI/BI 대시보드: Gold 테이블을 바로 연결하기 쉬움. 입력값으로 계산하는 화면은 제한적
- Databricks Apps: 계산기 같은 상호작용이 자유로움. Free Edition에서는 24시간 뒤 자동 정지
