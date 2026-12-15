-- Databricks notebook source
-- 모델 지표: 볼륨의 CSV → Bronze(올라온 그대로 + 파일·시각) → Gold(묶음마다 가장 늦게 내보낸 값)
-- 위치는 workspace.cushion 고정(볼륨 metrics_in은 README의 명령으로 한 번 만든다).

-- COMMAND ----------

USE CATALOG workspace;
USE SCHEMA cushion;

-- COMMAND ----------

-- Bronze: 고치지 않고 쌓는다. COPY INTO는 이미 읽은 파일을 다시 읽지 않으므로 몇 번 돌려도 중복이 없다
CREATE TABLE IF NOT EXISTS metrics_bronze (
  day DATE, judge_ver STRING, converter_ver STRING, vocoder_ver STRING, kws_ver STRING, run_mode STRING,
  calls BIGINT, talk_minutes DOUBLE,
  wrong_conversion_rate DOUBLE, wrong_mute_rate DOUBLE, wrong_threat_rate DOUBLE,
  report_rate DOUBLE, warned_termination_rate DOUBLE, mutes_per_hour DOUBLE, threats_per_hour DOUBLE,
  stats_coverage DOUBLE, anger_ratio DOUBLE, conversion_applied_ratio DOUBLE, agent_off_ratio DOUBLE,
  latency_avg_ms DOUBLE, slow_segment_ratio DOUBLE,
  exported_at TIMESTAMP, source_file STRING, loaded_at TIMESTAMP
) COMMENT '사내에서 올라온 모델 지표 파일 그대로(상담원·통화 정보 없음)';

-- COMMAND ----------

COPY INTO metrics_bronze
FROM (
  SELECT CAST(day AS DATE) AS day, judge_ver, converter_ver, vocoder_ver, kws_ver, run_mode,
         CAST(calls AS BIGINT) AS calls, CAST(talk_minutes AS DOUBLE) AS talk_minutes,
         CAST(wrong_conversion_rate AS DOUBLE) AS wrong_conversion_rate, CAST(wrong_mute_rate AS DOUBLE) AS wrong_mute_rate,
         CAST(wrong_threat_rate AS DOUBLE) AS wrong_threat_rate, CAST(report_rate AS DOUBLE) AS report_rate,
         CAST(warned_termination_rate AS DOUBLE) AS warned_termination_rate,
         CAST(mutes_per_hour AS DOUBLE) AS mutes_per_hour, CAST(threats_per_hour AS DOUBLE) AS threats_per_hour,
         CAST(stats_coverage AS DOUBLE) AS stats_coverage, CAST(anger_ratio AS DOUBLE) AS anger_ratio,
         CAST(conversion_applied_ratio AS DOUBLE) AS conversion_applied_ratio, CAST(agent_off_ratio AS DOUBLE) AS agent_off_ratio,
         CAST(latency_avg_ms AS DOUBLE) AS latency_avg_ms, CAST(slow_segment_ratio AS DOUBLE) AS slow_segment_ratio,
         CAST(exported_at AS TIMESTAMP) AS exported_at, _metadata.file_path AS source_file, current_timestamp() AS loaded_at
  FROM '/Volumes/workspace/cushion/metrics_in/'
)
FILEFORMAT = CSV
PATTERN = 'cushion_metrics_*.csv'   -- 연습 파일 등 다른 CSV는 읽지 않음
FORMAT_OPTIONS ('header' = 'true');

-- COMMAND ----------

-- Gold: 같은 날·같은 모델 조합·같은 run_mode를 여러 번 올렸으면 마지막 것만. 모델 조합은 한 칸으로도 둠(대시보드 색 구분용)
CREATE OR REPLACE TABLE metrics_gold COMMENT '모델 버전 조합별·날짜별 성능 추이(모델 대시보드)' AS
SELECT day, judge_ver, converter_ver, vocoder_ver, kws_ver, run_mode,
       concat_ws(' / ', judge_ver, converter_ver, vocoder_ver, kws_ver) AS model_combo,
       calls, talk_minutes, wrong_conversion_rate, wrong_mute_rate, wrong_threat_rate,
       report_rate, warned_termination_rate, mutes_per_hour, threats_per_hour,
       stats_coverage, anger_ratio, conversion_applied_ratio, agent_off_ratio, latency_avg_ms, slow_segment_ratio, exported_at
FROM metrics_bronze
QUALIFY row_number() OVER (PARTITION BY day, judge_ver, converter_ver, vocoder_ver, kws_ver, run_mode ORDER BY exported_at DESC) = 1;

-- COMMAND ----------

SELECT run_mode, count(*) AS rows, min(day) AS first_day, max(day) AS last_day, sum(calls) AS calls FROM metrics_gold GROUP BY run_mode;
