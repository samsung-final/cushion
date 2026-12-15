"""모델 지표 집계 → Databricks로 올리기 (사내 → 클라우드로 나가는 유일한 데이터, docs/architecture.md 4.8절).

통화가 끝난 기록을 (서울 날짜, 부품별 모델 버전 조합, run_mode)로 묶어 숫자만 CSV로 만든다.
상담원·통화 ID, 시각별 기록, 음성·대화 내용은 넣지 않는다. 통화가 MIN_CALLS보다 적은 묶음은 숫자가 흔들려 뺀다.

예)
  python3 data-platform/metrics/export_model_metrics.py --dry-run           # 올리지 않고 표만 출력
  python3 data-platform/metrics/export_model_metrics.py --days 7            # 최근 7일 → /Volumes/workspace/cushion/metrics_in/
  python3 data-platform/metrics/export_model_metrics.py --days 7 --run-job  # 올린 뒤 Databricks 정리 작업까지 실행
같은 날을 다시 올려도 된다: Databricks Gold는 묶음마다 가장 늦게 내보낸 값만 쓴다.
"""
import argparse
import csv
import io
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

import psycopg

DSN = os.environ.get("CUSHION_DSN", "postgresql://cushion:cushion_dev@localhost:5433/cushion")
VOLUME = os.environ.get("METRICS_VOLUME", "dbfs:/Volumes/workspace/cushion/metrics_in")
BUNDLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "databricks")

# 통화 1건 = 1행으로 먼저 센 뒤 묶음별로 합친다(피드백·신고·묵음이 여러 건이어도 통화 수가 부풀지 않게)
SQL = """
WITH c AS (
  SELECT c.call_id, (c.started_at AT TIME ZONE 'Asia/Seoul')::date AS day, c.run_mode::text AS run_mode,
         c.judge_ver, c.converter_ver, c.vocoder_ver, c.kws_ver,
         extract(epoch FROM c.ended_at - c.started_at) / 60.0 AS talk_min,
         c.end_reason = 'warned_termination' AS warned
  FROM calls c
  WHERE c.ended_at IS NOT NULL
    AND c.started_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') - make_interval(days => %(days)s)) AT TIME ZONE 'Asia/Seoul'
), per_call AS (
  SELECT c.*,
         (SELECT count(*) FROM agent_feedback f WHERE f.call_id = c.call_id AND f.target = 'conversion')   AS fb_conversion,
         (SELECT count(*) FROM agent_feedback f WHERE f.call_id = c.call_id AND f.target = 'mute')         AS fb_mute,
         (SELECT count(*) FROM agent_feedback f WHERE f.call_id = c.call_id AND f.target = 'threat_alert') AS fb_threat,
         (SELECT count(*) FROM agent_reports r  WHERE r.call_id = c.call_id AND r.source = 'button')       AS reports,
         (SELECT count(*) FROM abuse_events a   WHERE a.call_id = c.call_id AND a.kind = 'profanity')      AS mutes,
         (SELECT count(*) FROM abuse_events a   WHERE a.call_id = c.call_id AND a.kind = 'threat')         AS threats,
         s.segments, s.speech_ms, s.anger_ms, s.converted_ms, s.off_ms, s.latency_avg_ms, s.slow_segments
  FROM c LEFT JOIN call_stats s USING (call_id)   -- 통화별 조각 집계(Flink). 없는 통화는 아래 비율 계산에서 빠짐
)
SELECT day, judge_ver, converter_ver, vocoder_ver, kws_ver, run_mode,
       count(*)                                              AS calls,
       round(sum(talk_min)::numeric, 1)                      AS talk_minutes,
       round(avg((fb_conversion > 0)::int)::numeric, 4)      AS wrong_conversion_rate,   -- 상담원이 '잘못 바뀜'을 누른 통화 비율(판별기 오탐)
       round(avg((fb_mute > 0)::int)::numeric, 4)            AS wrong_mute_rate,         -- 잘못 가림(욕설 필터 오탐)
       round(avg((fb_threat > 0)::int)::numeric, 4)          AS wrong_threat_rate,
       round(avg((reports > 0)::int)::numeric, 4)            AS report_rate,             -- 상담원이 폭언 신고한 통화 비율
       round(avg(warned::int)::numeric, 4)                   AS warned_termination_rate,
       round((sum(mutes) / nullif(sum(talk_min), 0) * 60)::numeric, 2)   AS mutes_per_hour,
       round((sum(threats) / nullif(sum(talk_min), 0) * 60)::numeric, 3) AS threats_per_hour,
       round(avg((segments IS NOT NULL)::int)::numeric, 4)                       AS stats_coverage,           -- 조각 집계가 있는 통화 비율
       round((sum(anger_ms)::numeric / nullif(sum(speech_ms), 0)), 4)            AS anger_ratio,              -- 화남으로 본 시간 비율
       round((sum(converted_ms)::numeric / nullif(sum(anger_ms), 0)), 4)         AS conversion_applied_ratio, -- 화남 중 실제 변환한 비율
       round((sum(off_ms)::numeric / nullif(sum(anger_ms), 0)), 4)               AS agent_off_ratio,          -- 화남 중 상담원이 변환을 꺼 둔 비율
       round((sum(latency_avg_ms * segments) / nullif(sum(segments), 0))::numeric, 1) AS latency_avg_ms,     -- 조각 처리 시간 평균
       round((sum(slow_segments)::numeric / nullif(sum(segments), 0)), 5)        AS slow_segment_ratio        -- 240ms를 넘긴 조각 비율
FROM per_call
GROUP BY 1, 2, 3, 4, 5, 6
HAVING count(*) >= %(min_calls)s
ORDER BY 1, 2, 3, 4, 5, 6
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7, help="오늘(서울)을 포함해 며칠 전부터")
    ap.add_argument("--min-calls", type=int, default=20, help="통화가 이보다 적은 묶음은 내보내지 않음")
    ap.add_argument("--dry-run", action="store_true", help="올리지 않고 표만 출력")
    ap.add_argument("--run-job", action="store_true", help="올린 뒤 Databricks 정리 작업(model_metrics_job) 실행")
    a = ap.parse_args()

    with psycopg.connect(DSN) as conn:
        cur = conn.execute(SQL, {"days": a.days - 1, "min_calls": a.min_calls})
        cols = [d.name for d in cur.description]
        rows = cur.fetchall()
    if not rows:
        sys.exit(f"내보낼 묶음이 없음(최근 {a.days}일, 통화 {a.min_calls}건 이상)")

    exported_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols + ["exported_at"])
    for r in rows:
        w.writerow(list(r) + [exported_at])
    print(buf.getvalue(), end="")
    print(f"→ {len(rows)}개 묶음(날짜 {rows[0][0]} ~ {rows[-1][0]})", file=sys.stderr)
    if a.dry_run:
        return

    name = f"cushion_metrics_{rows[0][0]}_{rows[-1][0]}_{exported_at.replace(':', '').replace('-', '')}.csv"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, name)
        open(path, "w", encoding="utf-8").write(buf.getvalue())
        subprocess.run(["databricks", "fs", "cp", path, f"{VOLUME}/{name}"], check=True)
    print(f"올림: {VOLUME}/{name}", file=sys.stderr)
    if a.run_job:
        subprocess.run(["databricks", "bundle", "run", "model_metrics_job"], cwd=BUNDLE_DIR, check=True)


if __name__ == "__main__":
    main()
