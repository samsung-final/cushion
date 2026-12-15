-- 쿠션 Flink 작업 (아키텍처 4.4절). 형식: contracts/events.md, 테이블: data-platform/db/sql/01_schema.sql
-- 제출: cd data-platform && docker compose run --rm flink-sql
--
-- 시간 기준
--   알림·실시간 현황: 처리 시간(PROCTIME). 도착 즉시 계산, 워터마크를 기다리지 않음 → protection.action 토픽(1초 이내), agent_status_live
--   기록·집계: 이벤트 시간(event_time, 늦은 이벤트 5초까지 대기) → protection_actions, agent_exposure_1m
-- 문자열 상수는 모두 CAST(... AS STRING): Flink는 길이가 다른 상수를 UNION하면 뒤를 공백으로 채워 PostgreSQL ENUM에 안 맞는다.
-- 기준값(10분 노출 60초 → 휴식, 하루 30분 → 업무 전환)은 아키텍처 문서의 예시값이다. 시연하며 조정한다.

SET 'table.local-time-zone' = 'UTC';
SET 'pipeline.name' = 'cushion-events';
SET 'table.exec.source.idle-timeout' = '5 s';
SET 'table.exec.state.ttl' = '2 d';
SET 'table.exec.mini-batch.enabled' = 'true';
SET 'table.exec.mini-batch.allow-latency' = '500 ms';
SET 'table.exec.mini-batch.size' = '1000';
-- 재시작: 횟수 제한 없이, 간격을 1초 → 2초 → … 최대 1분까지 늘린다. DB·Kafka가 잠깐 끊겨도 FAILED로 멈추지 않고 돌아오면 이어서 돈다.
-- 잘못된 행은 DB 쪽에서 dead_letters로 빠지므로(db/sql/05_dead_letters.sql) 같은 행 때문에 끝없이 재시작하는 일은 드물다.
-- 그래도 계속 재시작 중이면 상황판 "데이터 처리: 멈춤"(RESTARTING)으로 보이고, 원인은 localhost:8081 Exceptions 탭에 남는다.
SET 'restart-strategy.type' = 'exponential-delay';
SET 'restart-strategy.exponential-delay.initial-backoff' = '1 s';
SET 'restart-strategy.exponential-delay.max-backoff' = '1 min';
SET 'restart-strategy.exponential-delay.backoff-multiplier' = '2.0';
SET 'restart-strategy.exponential-delay.reset-backoff-threshold' = '10 min';
SET 'restart-strategy.exponential-delay.jitter-factor' = '0.1';

-- ================= Kafka 원본 =================
CREATE TABLE src_lifecycle (
    event_id STRING, event_type STRING, event_time TIMESTAMP_LTZ(3), call_id STRING, agent_id STRING, run_mode STRING,
    `models` ROW<judge STRING, converter STRING, vocoder STRING, kws STRING>,
    started_at TIMESTAMP_LTZ(3), ended_at TIMESTAMP_LTZ(3), end_reason STRING, recording_ref STRING,
    pt AS PROCTIME(),
    WATERMARK FOR event_time AS event_time - INTERVAL '5' SECOND
) WITH (
    'connector' = 'kafka', 'topic' = 'call.lifecycle',
    'properties.bootstrap.servers' = 'kafka:29092', 'properties.group.id' = 'cushion-flink',
    'scan.startup.mode' = 'group-offsets', 'properties.auto.offset.reset' = 'earliest',
    'format' = 'json', 'json.timestamp-format.standard' = 'ISO-8601', 'json.ignore-parse-errors' = 'true'
);

CREATE TABLE src_anger (
    event_id STRING, event_time TIMESTAMP_LTZ(3), call_id STRING, agent_id STRING, run_mode STRING,
    segment_seq INT, duration_ms INT, anger_score DOUBLE, judge_rule STRING, baseline_ready BOOLEAN, angry BOOLEAN,
    conversion_enabled BOOLEAN, conversion_applied BOOLEAN, strength DOUBLE, latency_ms INT,
    pt AS PROCTIME(),
    WATERMARK FOR event_time AS event_time - INTERVAL '5' SECOND
) WITH (
    'connector' = 'kafka', 'topic' = 'call.anger',
    'properties.bootstrap.servers' = 'kafka:29092', 'properties.group.id' = 'cushion-flink',
    'scan.startup.mode' = 'group-offsets', 'properties.auto.offset.reset' = 'earliest',
    'format' = 'json', 'json.timestamp-format.standard' = 'ISO-8601', 'json.ignore-parse-errors' = 'true'
);

CREATE TABLE src_abuse (
    event_id STRING, event_time TIMESTAMP_LTZ(3), call_id STRING, agent_id STRING,
    segment_seq INT, duration_ms INT, offset_ms INT, `kind` STRING, `action` STRING, keyword_id INT, score DOUBLE,
    pt AS PROCTIME(),
    WATERMARK FOR event_time AS event_time - INTERVAL '5' SECOND
) WITH (
    'connector' = 'kafka', 'topic' = 'call.abuse',
    'properties.bootstrap.servers' = 'kafka:29092', 'properties.group.id' = 'cushion-flink',
    'scan.startup.mode' = 'group-offsets', 'properties.auto.offset.reset' = 'earliest',
    'format' = 'json', 'json.timestamp-format.standard' = 'ISO-8601', 'json.ignore-parse-errors' = 'true'
);

CREATE TABLE src_termination (
    event_id STRING, event_time TIMESTAMP_LTZ(3), call_id STRING, agent_id STRING,
    pt AS PROCTIME(),
    WATERMARK FOR event_time AS event_time - INTERVAL '5' SECOND
) WITH (
    'connector' = 'kafka', 'topic' = 'call.termination',
    'properties.bootstrap.servers' = 'kafka:29092', 'properties.group.id' = 'cushion-flink',
    'scan.startup.mode' = 'group-offsets', 'properties.auto.offset.reset' = 'earliest',
    'format' = 'json', 'json.timestamp-format.standard' = 'ISO-8601', 'json.ignore-parse-errors' = 'true'
);

CREATE TABLE src_report (
    event_id STRING, event_time TIMESTAMP_LTZ(3), call_id STRING, agent_id STRING, `source` STRING, `reason` STRING,
    pt AS PROCTIME(),
    WATERMARK FOR event_time AS event_time - INTERVAL '5' SECOND
) WITH (
    'connector' = 'kafka', 'topic' = 'agent.report',
    'properties.bootstrap.servers' = 'kafka:29092', 'properties.group.id' = 'cushion-flink',
    'scan.startup.mode' = 'group-offsets', 'properties.auto.offset.reset' = 'earliest',
    'format' = 'json', 'json.timestamp-format.standard' = 'ISO-8601', 'json.ignore-parse-errors' = 'true'
);

CREATE TABLE src_feedback (
    event_id STRING, event_time TIMESTAMP_LTZ(3), call_id STRING, agent_id STRING, `target` STRING, segment_seq INT
) WITH (
    'connector' = 'kafka', 'topic' = 'agent.feedback',
    'properties.bootstrap.servers' = 'kafka:29092', 'properties.group.id' = 'cushion-flink',
    'scan.startup.mode' = 'group-offsets', 'properties.auto.offset.reset' = 'earliest',
    'format' = 'json', 'json.timestamp-format.standard' = 'ISO-8601', 'json.ignore-parse-errors' = 'true'
);

CREATE TABLE src_control (
    event_id STRING, event_time TIMESTAMP_LTZ(3), call_id STRING, agent_id STRING,
    conversion_enabled BOOLEAN, auto_mode BOOLEAN, strength DOUBLE, voice_id STRING, denoise_enabled BOOLEAN,
    pt AS PROCTIME()
) WITH (
    'connector' = 'kafka', 'topic' = 'agent.control',
    'properties.bootstrap.servers' = 'kafka:29092', 'properties.group.id' = 'cushion-flink',
    'scan.startup.mode' = 'group-offsets', 'properties.auto.offset.reset' = 'earliest',
    'format' = 'json', 'json.timestamp-format.standard' = 'ISO-8601', 'json.ignore-parse-errors' = 'true'
);

-- ================= PostgreSQL 결과 (같은 키는 덮어씀) =================
CREATE TABLE pg_calls (
    call_id STRING, agent_id STRING, started_at TIMESTAMP(3), ended_at TIMESTAMP(3), end_reason STRING, run_mode STRING,
    judge_ver STRING, converter_ver STRING, vocoder_ver STRING, kws_ver STRING, recording_ref STRING,
    PRIMARY KEY (call_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'calls',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified',   -- 문자열을 ENUM·uuid 칸에 넣을 수 있게
    'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500',
    'sink.max-retries' = '10'                                                    -- 통화 행보다 먼저 온 기록은 재시도로 기다림(외래 키)
);

CREATE TABLE pg_abuse_events (
    event_id STRING, call_id STRING, agent_id STRING, keyword_id INT, `kind` STRING, event_time TIMESTAMP(3),
    offset_ms INT, segment_seq INT, duration_ms INT, score DOUBLE, `action` STRING,
    PRIMARY KEY (event_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'abuse_events',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_agent_reports (
    event_id STRING, call_id STRING, agent_id STRING, event_time TIMESTAMP(3), `source` STRING, `reason` STRING,
    PRIMARY KEY (event_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'agent_reports',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_agent_feedback (
    event_id STRING, call_id STRING, agent_id STRING, event_time TIMESTAMP(3), `target` STRING, segment_seq INT,
    PRIMARY KEY (event_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'agent_feedback',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_setting_changes (
    event_id STRING, call_id STRING, agent_id STRING, event_time TIMESTAMP(3),
    conversion_enabled BOOLEAN, strength DOUBLE, voice_id STRING,
    PRIMARY KEY (event_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'setting_changes',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_agent_settings (
    agent_id STRING, conversion_enabled BOOLEAN, auto_mode BOOLEAN, strength DOUBLE, voice_id STRING, denoise_enabled BOOLEAN, updated_at TIMESTAMP(3),
    PRIMARY KEY (agent_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'agent_settings',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_agent_status_live (
    agent_id STRING, call_id STRING, `state` STRING, anger_now DOUBLE, baseline_ready BOOLEAN, conversion_on BOOLEAN,
    abuse_ms_10m INT, updated_at TIMESTAMP(3),
    PRIMARY KEY (agent_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'agent_status_live',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_agent_exposure_1m (
    agent_id STRING, window_start TIMESTAMP(3), abuse_ms INT, anger_avg DOUBLE, anger_max DOUBLE, converted_ratio DOUBLE,
    PRIMARY KEY (agent_id, window_start) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'agent_exposure_1m',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_conversion_usage_1d (
    agent_id STRING, `day` DATE, anger_ms INT, converted_ms INT, off_ms INT,
    PRIMARY KEY (agent_id, `day`) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'conversion_usage_1d',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_call_stats (
    call_id STRING, segments INT, speech_ms INT, anger_ms INT, converted_ms INT, off_ms INT,
    latency_avg_ms DOUBLE, latency_max_ms INT, slow_segments INT, updated_at TIMESTAMP(3),
    PRIMARY KEY (call_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'call_stats',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

CREATE TABLE pg_protection_actions (
    action_id STRING, agent_id STRING, call_id STRING, created_at TIMESTAMP(3), `rule` STRING, `kind` STRING,
    evidence_ms INT, evidence_score DOUBLE, `status` STRING, acknowledged_at TIMESTAMP(3), retention_hold BOOLEAN,
    PRIMARY KEY (action_id) NOT ENFORCED
) WITH (
    'connector' = 'jdbc', 'table-name' = 'protection_actions',
    'url' = 'jdbc:postgresql://postgres:5432/cushion?stringtype=unspecified', 'username' = 'cushion', 'password' = 'cushion_dev',
    'sink.buffer-flush.interval' = '300ms', 'sink.buffer-flush.max-rows' = '500', 'sink.max-retries' = '10'
);

-- 알림 토픽(대시보드가 바로 구독). 같은 조치는 키(action_id)가 같다
CREATE TABLE kafka_protection_action (
    action_id STRING, event_type STRING, event_time STRING, agent_id STRING, call_id STRING,
    `rule` STRING, `kind` STRING, evidence_ms INT, retention_hold BOOLEAN,
    PRIMARY KEY (action_id) NOT ENFORCED
) WITH (
    'connector' = 'upsert-kafka', 'topic' = 'protection.action', 'properties.bootstrap.servers' = 'kafka:29092',
    'key.format' = 'json', 'value.format' = 'json'
);

-- ================= 중간 계산 =================
-- 같은 상담원의 직전 10분 노출. 처리 시간(실시간 현황·알림)과 이벤트 시간(기록) 두 가지
CREATE VIEW anger_pt AS
SELECT agent_id, call_id, event_time, pt, anger_score, baseline_ready, conversion_applied,
       SUM(CASE WHEN angry THEN duration_ms ELSE 0 END) OVER (
           PARTITION BY agent_id ORDER BY pt RANGE BETWEEN INTERVAL '10' MINUTE PRECEDING AND CURRENT ROW) AS abuse_ms_10m
FROM src_anger WHERE agent_id IS NOT NULL AND call_id IS NOT NULL AND event_time IS NOT NULL;

CREATE VIEW anger_rt AS
SELECT agent_id, call_id, event_time,
       SUM(CASE WHEN angry THEN duration_ms ELSE 0 END) OVER (
           PARTITION BY agent_id ORDER BY event_time RANGE BETWEEN INTERVAL '10' MINUTE PRECEDING AND CURRENT ROW) AS abuse_ms_10m
FROM src_anger WHERE agent_id IS NOT NULL AND call_id IS NOT NULL AND event_time IS NOT NULL;

-- 하루(서울 날짜) 누적 노출
CREATE VIEW anger_daily AS
SELECT agent_id, event_time, `day`,
       SUM(CASE WHEN angry THEN duration_ms ELSE 0 END) OVER (
           PARTITION BY agent_id, `day` ORDER BY event_time ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS daily_ms
FROM (SELECT *, CAST(CONVERT_TZ(DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyy-MM-dd HH:mm:ss'), 'UTC', 'Asia/Seoul') AS DATE) AS `day`
      FROM src_anger WHERE agent_id IS NOT NULL AND event_time IS NOT NULL);

-- 보호 조치는 규칙마다 따로 넣는다(키가 겹치지 않음). 시간 칸이 있는 UNION ALL은 Flink 1.20 플래너 오류("belongs to a different planner")가 나서 피했다.
-- action_id의 10분 구간 = 시각(yyyyMMddHH) + 분/10 (예: 2026121203|1 → 03:10~03:19). 기록과 알림이 같은 키를 쓴다

-- ================= 작업 제출 (한 작업으로 묶음) =================
EXECUTE STATEMENT SET
BEGIN

-- 통화: 시작·끝 중 마지막 것(처리 시간 → 바로 들어가서 뒤따르는 기록의 외래 키가 맞음)
INSERT INTO pg_calls
SELECT call_id, agent_id, CAST(started_at AS TIMESTAMP(3)), CAST(ended_at AS TIMESTAMP(3)), end_reason, run_mode,
       `models`.judge, `models`.converter, `models`.vocoder, `models`.kws, recording_ref
FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY call_id ORDER BY pt DESC) AS rn FROM src_lifecycle WHERE call_id IS NOT NULL AND agent_id IS NOT NULL AND started_at IS NOT NULL)
WHERE rn = 1;

INSERT INTO pg_abuse_events
SELECT event_id, call_id, agent_id, keyword_id, `kind`, CAST(event_time AS TIMESTAMP(3)), offset_ms, segment_seq, duration_ms, score, `action`
FROM src_abuse WHERE event_id IS NOT NULL AND call_id IS NOT NULL AND agent_id IS NOT NULL AND event_time IS NOT NULL AND `kind` IS NOT NULL;

INSERT INTO pg_agent_reports
SELECT event_id, call_id, agent_id, CAST(event_time AS TIMESTAMP(3)), `source`, `reason` FROM src_report WHERE event_id IS NOT NULL AND call_id IS NOT NULL AND agent_id IS NOT NULL AND event_time IS NOT NULL;

-- 기존 종료 시스템의 종료도 신고 테이블에(source로 구분)
INSERT INTO pg_agent_reports
SELECT event_id, call_id, agent_id, CAST(event_time AS TIMESTAMP(3)), CAST('termination_system' AS STRING), CAST('other' AS STRING)
FROM src_termination WHERE event_id IS NOT NULL AND call_id IS NOT NULL AND agent_id IS NOT NULL AND event_time IS NOT NULL;

INSERT INTO pg_agent_feedback
SELECT event_id, call_id, agent_id, CAST(event_time AS TIMESTAMP(3)), `target`, segment_seq FROM src_feedback WHERE event_id IS NOT NULL AND call_id IS NOT NULL AND agent_id IS NOT NULL AND event_time IS NOT NULL;

INSERT INTO pg_setting_changes
SELECT event_id, call_id, agent_id, CAST(event_time AS TIMESTAMP(3)), conversion_enabled, strength, voice_id FROM src_control WHERE event_id IS NOT NULL AND agent_id IS NOT NULL AND event_time IS NOT NULL;

INSERT INTO pg_agent_settings
SELECT agent_id, conversion_enabled, auto_mode, strength, voice_id, COALESCE(denoise_enabled, TRUE), CAST(event_time AS TIMESTAMP(3))
FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY agent_id ORDER BY pt DESC) AS rn FROM src_control WHERE agent_id IS NOT NULL)
WHERE rn = 1;

-- 실시간 현황: 상담원별 가장 최근 조각(통화가 끝났는지는 화면 뷰가 calls.ended_at으로 판단)
INSERT INTO pg_agent_status_live
SELECT agent_id, call_id, CAST('in_call' AS STRING), anger_score, baseline_ready, conversion_applied,
       CAST(LEAST(abuse_ms_10m, 600000) AS INT), CAST(event_time AS TIMESTAMP(3))
FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY agent_id ORDER BY pt DESC) AS rn FROM anger_pt)
WHERE rn = 1;

-- 1분 집계(이벤트 시간 창, 분노 조각만)
INSERT INTO pg_agent_exposure_1m
SELECT agent_id, window_start, CAST(LEAST(SUM(CASE WHEN angry THEN duration_ms ELSE 0 END), 60000) AS INT),
       COALESCE(AVG(anger_score), 0.0), COALESCE(MAX(anger_score), 0.0),
       AVG(CASE WHEN conversion_applied THEN 1.0 ELSE 0.0 END)
FROM TABLE(TUMBLE(TABLE src_anger, DESCRIPTOR(event_time), INTERVAL '1' MINUTE))
WHERE agent_id IS NOT NULL
GROUP BY agent_id, window_start, window_end;

-- 통화별 조각 집계 → 모델 지표(변환 적용 비율·처리 지연을 모델 버전별로). 240ms = 조각 길이(넘으면 실시간을 못 따라감)
INSERT INTO pg_call_stats
SELECT call_id, CAST(COUNT(*) AS INT), CAST(SUM(duration_ms) AS INT),
       CAST(SUM(CASE WHEN angry THEN duration_ms ELSE 0 END) AS INT),
       CAST(SUM(CASE WHEN angry AND conversion_applied THEN duration_ms ELSE 0 END) AS INT),
       CAST(SUM(CASE WHEN angry AND NOT conversion_enabled THEN duration_ms ELSE 0 END) AS INT),
       COALESCE(AVG(CAST(latency_ms AS DOUBLE)), 0.0), COALESCE(MAX(latency_ms), 0),
       CAST(SUM(CASE WHEN latency_ms > 240 THEN 1 ELSE 0 END) AS INT),
       MAX(CAST(event_time AS TIMESTAMP(3)))
FROM src_anger WHERE call_id IS NOT NULL AND duration_ms IS NOT NULL
GROUP BY call_id;

-- 하루 변환 사용률(서울 날짜): 분노 구간 중 실제 변환된 시간, 상담원이 변환을 꺼 둔 분노 시간
INSERT INTO pg_conversion_usage_1d
SELECT agent_id, `day`,
       CAST(SUM(CASE WHEN angry THEN duration_ms ELSE 0 END) AS INT),
       CAST(SUM(CASE WHEN angry AND conversion_applied THEN duration_ms ELSE 0 END) AS INT),
       CAST(SUM(CASE WHEN angry AND NOT conversion_enabled THEN duration_ms ELSE 0 END) AS INT)
FROM (SELECT *, CAST(CONVERT_TZ(DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyy-MM-dd HH:mm:ss'), 'UTC', 'Asia/Seoul') AS DATE) AS `day`
      FROM src_anger WHERE agent_id IS NOT NULL)
GROUP BY agent_id, `day`;

-- ---- 보호 조치 기록(이벤트 시간, 같은 조치는 처음 한 번만) ----
INSERT INTO pg_protection_actions
SELECT action_id, agent_id, call_id, CAST(event_time AS TIMESTAMP(3)), CAST('exposure_10m' AS STRING), CAST('rest' AS STRING),
       CAST(abuse_ms_10m AS INT), CAST(NULL AS DOUBLE), CAST('open' AS STRING), CAST(NULL AS TIMESTAMP(3)), FALSE
FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY action_id ORDER BY event_time ASC) AS rn
      FROM (SELECT *, MD5(CONCAT_WS('|', agent_id, 'exposure_10m', DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyyMMddHH'),
                                    CAST(CAST(FLOOR(MINUTE(CAST(event_time AS TIMESTAMP(3))) / 10.0) AS INT) AS STRING))) AS action_id
            FROM anger_rt WHERE abuse_ms_10m >= 60000))
WHERE rn = 1;

INSERT INTO pg_protection_actions
SELECT action_id, agent_id, CAST(NULL AS STRING), CAST(event_time AS TIMESTAMP(3)), CAST('exposure_daily' AS STRING), CAST('task_switch' AS STRING),
       CAST(daily_ms AS INT), CAST(NULL AS DOUBLE), CAST('open' AS STRING), CAST(NULL AS TIMESTAMP(3)), FALSE
FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY action_id ORDER BY event_time ASC) AS rn
      FROM (SELECT *, MD5(CONCAT_WS('|', agent_id, 'exposure_daily', CAST(`day` AS STRING))) AS action_id FROM anger_daily WHERE daily_ms >= 1800000))
WHERE rn = 1;

INSERT INTO pg_protection_actions
SELECT MD5(CONCAT_WS('|', agent_id, 'report', call_id)), agent_id, call_id, CAST(event_time AS TIMESTAMP(3)), CAST('report' AS STRING), CAST('rest' AS STRING),
       CAST(NULL AS INT), CAST(NULL AS DOUBLE), CAST('open' AS STRING), CAST(NULL AS TIMESTAMP(3)), FALSE
FROM src_report WHERE call_id IS NOT NULL AND agent_id IS NOT NULL AND event_time IS NOT NULL;

INSERT INTO pg_protection_actions
SELECT MD5(CONCAT_WS('|', agent_id, 'termination', call_id)), agent_id, call_id, CAST(event_time AS TIMESTAMP(3)), CAST('termination' AS STRING),
       CAST('rest' AS STRING), CAST(NULL AS INT), CAST(NULL AS DOUBLE), CAST('open' AS STRING), CAST(NULL AS TIMESTAMP(3)), FALSE
FROM src_termination WHERE call_id IS NOT NULL;

-- 협박: 녹음 보존 요청이 항상 붙는다
INSERT INTO pg_protection_actions
SELECT MD5(CONCAT_WS('|', agent_id, 'threat', call_id, CAST(offset_ms AS STRING))), agent_id, call_id, CAST(event_time AS TIMESTAMP(3)),
       CAST('threat' AS STRING), CAST('preserve_recording' AS STRING), CAST(NULL AS INT), CAST(NULL AS DOUBLE), CAST('open' AS STRING),
       CAST(NULL AS TIMESTAMP(3)), TRUE
FROM src_abuse WHERE `kind` = 'threat' AND call_id IS NOT NULL;

-- ---- 보호 조치 알림(처리 시간, 도착 즉시) → protection.action ----
INSERT INTO kafka_protection_action
SELECT action_id, CAST('protection' AS STRING), DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyy-MM-dd''T''HH:mm:ss.SSS''Z'''),
       agent_id, call_id, CAST('exposure_10m' AS STRING), CAST('rest' AS STRING), CAST(abuse_ms_10m AS INT), FALSE
FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY action_id ORDER BY pt ASC) AS rn
      FROM (SELECT *, MD5(CONCAT_WS('|', agent_id, 'exposure_10m', DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyyMMddHH'),
                                    CAST(CAST(FLOOR(MINUTE(CAST(event_time AS TIMESTAMP(3))) / 10.0) AS INT) AS STRING))) AS action_id
            FROM anger_pt WHERE abuse_ms_10m >= 60000))
WHERE rn = 1;

INSERT INTO kafka_protection_action
SELECT action_id, CAST('protection' AS STRING), DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyy-MM-dd''T''HH:mm:ss.SSS''Z'''),
       agent_id, CAST(NULL AS STRING), CAST('exposure_daily' AS STRING), CAST('task_switch' AS STRING), CAST(daily_ms AS INT), FALSE
FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY action_id ORDER BY event_time ASC) AS rn
      FROM (SELECT *, MD5(CONCAT_WS('|', agent_id, 'exposure_daily', CAST(`day` AS STRING))) AS action_id FROM anger_daily WHERE daily_ms >= 1800000))
WHERE rn = 1;

INSERT INTO kafka_protection_action
SELECT MD5(CONCAT_WS('|', agent_id, 'report', call_id)), CAST('protection' AS STRING),
       DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyy-MM-dd''T''HH:mm:ss.SSS''Z'''), agent_id, call_id,
       CAST('report' AS STRING), CAST('rest' AS STRING), CAST(NULL AS INT), FALSE
FROM src_report WHERE call_id IS NOT NULL;

INSERT INTO kafka_protection_action
SELECT MD5(CONCAT_WS('|', agent_id, 'termination', call_id)), CAST('protection' AS STRING),
       DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyy-MM-dd''T''HH:mm:ss.SSS''Z'''), agent_id, call_id,
       CAST('termination' AS STRING), CAST('rest' AS STRING), CAST(NULL AS INT), FALSE
FROM src_termination WHERE call_id IS NOT NULL;

INSERT INTO kafka_protection_action
SELECT MD5(CONCAT_WS('|', agent_id, 'threat', call_id, CAST(offset_ms AS STRING))), CAST('protection' AS STRING),
       DATE_FORMAT(CAST(event_time AS TIMESTAMP(3)), 'yyyy-MM-dd''T''HH:mm:ss.SSS''Z'''), agent_id, call_id,
       CAST('threat' AS STRING), CAST('preserve_recording' AS STRING), CAST(NULL AS INT), TRUE
FROM src_abuse WHERE `kind` = 'threat' AND call_id IS NOT NULL;

END;
