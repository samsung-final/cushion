#!/usr/bin/env bash
# Flink 작업을 다시 제출한다.
#   기본: 멈춘 자리부터 이어서 읽는다. 컨슈머 그룹 cushion-flink가 마지막 체크포인트(10초마다)에 기록한 위치부터라
#         멈춰 있던 동안 들어온 이벤트도 모두 DB에 들어간다. 최대 10초 분량은 두 번 읽지만, 싱크가 키로 덮어쓰므로 중복 행은 안 생긴다.
#         단, 진행 중이던 시간 창(현재 1분 노출, 최근 10분 합계 등)은 새로 센다.
#   --skip-backlog: 지난 이벤트를 버리고 맨 끝부터 읽는다. 가짜 데이터를 지우고 다시 넣은 뒤에만 쓴다
#                   (지운 통화의 이벤트가 dead_letters에 잔뜩 쌓이는 것을 피하려고).
# --all-topics는 그룹이 위치를 기록한 토픽만 옮기므로 쓰지 않고, kafka/topics.txt의 토픽을 하나씩 지정한다.
# 사용: cd data-platform && bash flink/resubmit.sh [--skip-backlog]
set -e
cd "$(dirname "$0")/.."
SKIP=0
case "${1:-}" in
  "") ;;
  --skip-backlog) SKIP=1 ;;
  *) echo "사용: bash flink/resubmit.sh [--skip-backlog]" >&2; exit 2 ;;
esac
for j in $(curl -s localhost:8081/jobs/overview | python3 -c "import json,sys;print(' '.join(j['jid'] for j in json.load(sys.stdin)['jobs'] if j['state'] in ('RUNNING','RESTARTING','CREATED')))"); do
  curl -s -X PATCH "localhost:8081/jobs/$j?mode=cancel" >/dev/null && echo "작업 취소: $j"
done
sleep 3
if [ "$SKIP" = 1 ]; then
  for t in $(grep -v '^#' kafka/topics.txt | awk 'NF {print $1}' | grep -v '^protection.action$'); do
    docker exec cushion-kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --group cushion-flink \
      --reset-offsets --topic "$t" --to-latest --execute >/dev/null
  done
  echo "지난 이벤트 건너뜀: 입력 토픽 위치를 맨 끝으로 옮김"
else
  echo "멈춘 자리부터 이어서 읽음(밀린 이벤트 처리)"
fi
docker compose run --rm flink-sql >/dev/null 2>&1
curl -s localhost:8081/jobs/overview | python3 -c "import json,sys;print('지금 작업:', [(j['name'], j['state']) for j in json.load(sys.stdin)['jobs'] if j['state'] in ('RUNNING','RESTARTING')])"
