# flink

Flink 1.20 + Kafka·JDBC(PostgreSQL) 커넥터. 설정은 `../docker-compose.yml`의 `jobmanager`·`taskmanager`.

| 파일 | 내용 |
|---|---|
| `Dockerfile` | 공식 이미지에 커넥터 jar 3개 추가 |
| `jobs/cushion.sql` | 작업 전체(원본 토픽 → PostgreSQL·`protection.action`) |

```bash
docker compose run --rm flink-sql        # 작업 제출. 화면 http://localhost:8081
```

- 알림·실시간 현황은 처리 시간, 기록·집계는 이벤트 시간(늦은 이벤트 5초 대기)
- 잘못된 행이 계속 실패하면 3번 재시작 후 멈춘다. 원인은 화면의 Exceptions 탭
- 시간 칸이 있는 `UNION ALL`은 Flink 1.20 플래너 오류가 나서 쓰지 않는다(규칙마다 INSERT를 따로 둠)
- 작업을 고친 뒤에는 화면에서 기존 작업을 취소(Cancel)하고 다시 제출한다
