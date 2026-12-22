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
- 재시작은 횟수 제한 없이 1초 → 최대 1분 간격. DB에 못 들어가는 행은 `dead_letters`로 빠져 작업을 멈추지 않는다(`../README.md`). 계속 재시작 중이면 원인은 화면의 Exceptions 탭
- 다시 띄울 때는 `bash flink/resubmit.sh`(멈춘 자리부터 이어 읽기). 지난 이벤트를 버리려면 `--skip-backlog`
- 시간 칸이 있는 `UNION ALL`은 Flink 1.20 플래너 오류가 나서 쓰지 않는다(규칙마다 INSERT를 따로 둠)
- 작업(`jobs/cushion.sql`)을 고친 뒤에도 같은 명령으로 다시 띄운다
