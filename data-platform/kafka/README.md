# kafka

KRaft 단일 브로커(Zookeeper 없음). 설정은 `../docker-compose.yml`의 `kafka`, 토픽 목록은 `topics.txt`.

| 파일 | 내용 |
|---|---|
| `topics.txt` | 토픽 이름·파티션·보관 기간. 토픽을 늘리면 여기에 한 줄 추가 |
| `create_topics.sh` | `topics.txt`대로 토픽 생성(`kafka-init`이 시작할 때 한 번 실행) |

- 주소: 컨테이너 안 `kafka:29092`, 이 PC `localhost:9092`
- 메시지 키는 `call_id`(통화 밖 설정 변경은 `agent_id`). 형식은 `../../contracts/events.md`
- 자동 토픽 생성은 꺼 둠(오타 토픽이 생기지 않게)

자주 쓰는 명령
```bash
docker compose run --rm kafka-init                                   # 토픽 다시 만들기
docker exec cushion-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
docker exec cushion-kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic protection.action --from-beginning
```
