#!/usr/bin/env bash
# Flink 작업을 지난 이벤트 없이 새로 시작한다(가짜 데이터를 다시 넣은 뒤, 작업이 외래 키 오류로 멈춘 뒤).
#   1) 도는 작업 취소  2) 컨슈머 그룹 cushion-flink의 위치를 모든 입력 토픽에서 맨 끝으로  3) 작업 제출
# --all-topics는 그룹이 위치를 기록한 토픽만 옮기므로 쓰지 않고, kafka/topics.txt의 토픽을 하나씩 지정한다.
# 사용: cd data-platform && bash flink/resubmit.sh
set -e
cd "$(dirname "$0")/.."
for j in $(curl -s localhost:8081/jobs/overview | python3 -c "import json,sys;print(' '.join(j['jid'] for j in json.load(sys.stdin)['jobs'] if j['state'] in ('RUNNING','RESTARTING','CREATED')))"); do
  curl -s -X PATCH "localhost:8081/jobs/$j?mode=cancel" >/dev/null && echo "작업 취소: $j"
done
sleep 3
for t in $(grep -v '^#' kafka/topics.txt | awk 'NF {print $1}' | grep -v '^protection.action$'); do
  docker exec cushion-kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --group cushion-flink \
    --reset-offsets --topic "$t" --to-latest --execute >/dev/null
done
echo "입력 토픽 위치를 맨 끝으로 옮김"
docker compose run --rm flink-sql >/dev/null 2>&1
curl -s localhost:8081/jobs/overview | python3 -c "import json,sys;print('지금 작업:', [(j['name'], j['state']) for j in json.load(sys.stdin)['jobs'] if j['state']=='RUNNING'])"
