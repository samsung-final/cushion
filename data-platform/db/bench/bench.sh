#!/usr/bin/env bash
# 대시보드 조회 속도: 저장해 둔 집계(mart_admin_*)를 읽을 때와 원천 테이블에서 매번 계산할 때를 비교한다.
# 팀 DB(cushion)는 읽기만 하고, 복사한 시험 DB(cushion_bench)를 300명·약 1달로 불려 잰 뒤 지운다.
#   bash data-platform/db/bench/bench.sh
set -euo pipefail
cd "$(dirname "$0")"
psql_() { docker exec -i cushion-postgres psql -U cushion -d "$1" -At -v ON_ERROR_STOP=1 "${@:2}"; }
DB=cushion_bench; T=$(mktemp -d)
trap 'psql_ postgres -q -c "drop database if exists $DB" ; rm -rf "$T"' EXIT

psql_ postgres -q -c "drop database if exists $DB" -c "create database $DB"
docker exec cushion-postgres pg_dump -U cushion cushion | psql_ $DB -q > /dev/null
psql_ $DB -c "select table_name, column_name, data_type from information_schema.columns where table_schema = 'public'
  and is_generated = 'NEVER' and is_identity = 'NO' and table_name in ('agents','calls','abuse_events','agent_exposure_1m','conversion_usage_1d','agent_reports')
  order by table_name, ordinal_position" > "$T/cols.txt"

ms() {  # 같은 조회를 6번, 처음 한 번을 빼고 가운데 값
  for _ in 1 2 3 4 5 6; do
    echo "explain (analyze, format json) $1;" | psql_ $DB | python3 -c "import json,sys; print(json.load(sys.stdin)[0]['Execution Time'])"
  done | tail -5 | sort -n | sed -n 3p
}
measure() {
  echo "[$1] $(psql_ $DB -c "select count(distinct agent_id) || '명, 통화 ' || count(*) from calls")"
  for v in mart_admin_daily mart_admin_abuse; do
    def=$(psql_ $DB -c "select pg_get_viewdef('$v'::regclass)" | sed 's/;\s*$//')
    echo "  $v: 저장값 읽기 $(ms "select * from $v") ms / 매번 계산 $(ms "select * from ($def) q") ms"
  done
}
measure "지금 팀 DB 규모"
python3 gen.py "$T/cols.txt" 0,24 0,3 | psql_ $DB -q > /dev/null
measure "300명 약 1달"
