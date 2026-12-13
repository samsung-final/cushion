#!/bin/sh
# topics.txt의 토픽을 만든다(이미 있으면 건너뜀). docker compose의 kafka-init이 한 번 실행한다.
# 직접 실행: docker compose run --rm kafka-init
set -e
BOOT=${KAFKA_BOOTSTRAP:-kafka:29092}
grep -v '^#' /kafka/topics.txt | while read -r topic parts retention; do
  [ -z "$topic" ] && continue
  /opt/kafka/bin/kafka-topics.sh --bootstrap-server "$BOOT" --create --if-not-exists \
    --topic "$topic" --partitions "$parts" --replication-factor 1 --config retention.ms="$retention"
done
/opt/kafka/bin/kafka-topics.sh --bootstrap-server "$BOOT" --list
