-- 화면 층: 대시보드는 아래 뷰만 읽는다. 설계: docs/db_erd.md "화면 층"
-- 실시간 화면은 일반 뷰(항상 최신), 분석 화면은 구체화 뷰(5분마다 REFRESH).

BEGIN;

-- 관리자 실시간 운영 (수 초)
-- Flink는 통화 중 조각만 보고 상태를 쓰므로, 통화가 끝났으면(calls.ended_at) 여기서 대기로 바꿔 보여 준다
CREATE VIEW mart_admin_live AS
SELECT a.agent_id, a.display_name, t.name AS team,
       CASE WHEN s.agent_id IS NULL OR c.ended_at IS NOT NULL THEN 'idle'::agent_state ELSE s.state END AS state,
       CASE WHEN c.ended_at IS NULL THEN s.call_id END AS call_id,
       CASE WHEN c.ended_at IS NULL THEN c.started_at END AS call_started_at,
       CASE WHEN c.ended_at IS NULL THEN s.anger_now END AS anger_now,
       coalesce(s.baseline_ready, false) AS baseline_ready, coalesce(s.conversion_on AND c.ended_at IS NULL, false) AS conversion_on,
       -- Flink는 조각이 올 때만 10분 합계를 다시 쓰므로, 마지막 조각이 10분보다 오래됐으면 0(통화가 끝난 뒤 빨강이 남지 않게)
       CASE WHEN s.updated_at > now() - interval '10 minutes' THEN s.abuse_ms_10m ELSE 0 END AS abuse_ms_10m,
       st.conversion_enabled, st.strength, st.voice_id,
       s.updated_at,
       (SELECT count(*) FROM calls x WHERE x.agent_id = a.agent_id AND x.started_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'))::int AS calls_today,
       (SELECT coalesce(sum(abuse_ms), 0) FROM agent_exposure_1m x WHERE x.agent_id = a.agent_id AND x.window_start >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'))::bigint AS abuse_ms_today,
       (SELECT count(*) FROM protection_actions p WHERE p.agent_id = a.agent_id AND p.status = 'open')::int AS open_actions
FROM agents a                                         -- 아직 통화가 없는 상담원도 대기로 보이게(ID·설정은 agents 기준)
JOIN teams t USING (team_id)
LEFT JOIN agent_status_live s USING (agent_id)
LEFT JOIN calls c ON c.call_id = s.call_id
LEFT JOIN agent_settings st ON st.agent_id = a.agent_id
WHERE a.active;

-- 관리자 보호 조치·협박 기록 (open 먼저)
CREATE VIEW mart_admin_protection AS
SELECT p.action_id, p.created_at, p.agent_id, a.display_name, t.name AS team,
       p.rule, p.kind, p.evidence_ms, p.evidence_score, p.status, p.acknowledged_at,
       p.call_id, p.retention_hold, c.recording_ref
FROM protection_actions p
JOIN agents a USING (agent_id)
JOIN teams t USING (team_id)
LEFT JOIN calls c ON c.call_id = p.call_id;

-- 관리자 분석·보고: 상담원·날짜별 (Asia/Seoul 날짜)
CREATE MATERIALIZED VIEW mart_admin_daily AS
WITH e AS (
    SELECT agent_id, (window_start AT TIME ZONE 'Asia/Seoul')::date AS day,
           sum(abuse_ms)::bigint AS abuse_ms, max(anger_max) AS anger_max, count(*)::int AS active_minutes
    FROM agent_exposure_1m GROUP BY 1, 2
), ab AS (
    SELECT agent_id, (event_time AT TIME ZONE 'Asia/Seoul')::date AS day,
           count(*) FILTER (WHERE kind = 'profanity')::int AS mutes, count(*) FILTER (WHERE kind = 'threat')::int AS threat_alerts
    FROM abuse_events GROUP BY 1, 2
), rp AS (
    SELECT agent_id, (event_time AT TIME ZONE 'Asia/Seoul')::date AS day,
           count(*) FILTER (WHERE source = 'button')::int AS reports, count(*) FILTER (WHERE source = 'termination_system')::int AS terminations
    FROM agent_reports GROUP BY 1, 2
)
SELECT e.day, e.agent_id, a.display_name, t.name AS team,
       e.active_minutes, e.abuse_ms, e.anger_max,
       coalesce(ab.mutes, 0) AS mutes, coalesce(ab.threat_alerts, 0) AS threat_alerts,
       coalesce(rp.reports, 0) AS reports, coalesce(rp.terminations, 0) AS terminations,
       u.anger_ms, u.converted_ms, u.off_ms,
       CASE WHEN u.anger_ms > 0 THEN round(u.converted_ms::numeric / u.anger_ms, 3) END AS conversion_usage
FROM e
JOIN agents a USING (agent_id)
JOIN teams t USING (team_id)
LEFT JOIN ab ON ab.agent_id = e.agent_id AND ab.day = e.day
LEFT JOIN rp ON rp.agent_id = e.agent_id AND rp.day = e.day
LEFT JOIN conversion_usage_1d u ON u.agent_id = e.agent_id AND u.day = e.day;
CREATE UNIQUE INDEX mart_admin_daily_key ON mart_admin_daily (day, agent_id);

-- 관리자 욕설·협박 추이: 날짜·종류·낱말별 횟수
CREATE MATERIALIZED VIEW mart_admin_abuse AS
SELECT (e.event_time AT TIME ZONE 'Asia/Seoul')::date AS day, e.kind, coalesce(k.word, '(낱말 미상)') AS word, e.action,
       count(*)::int AS events, count(DISTINCT e.call_id)::int AS calls
FROM abuse_events e
LEFT JOIN kws_keywords k USING (keyword_id)
GROUP BY 1, 2, 3, 4;
CREATE UNIQUE INDEX mart_admin_abuse_key ON mart_admin_abuse (day, kind, word, action);

-- 관리자 분 단위 추이(Grafana 시계열용)
CREATE VIEW mart_admin_minutes AS
SELECT x.window_start, x.agent_id, a.display_name, t.name AS team, x.abuse_ms, x.anger_avg, x.anger_max, x.converted_ratio
FROM agent_exposure_1m x
JOIN agents a USING (agent_id)
JOIN teams t USING (team_id);

-- 상담원 화면: 자기 행만. 상담원 화면 서버가 요청마다 트랜잭션 안에서 SELECT set_config('cushion.agent_id', 'agent-007', true) 를 한다.
-- (true = 그 트랜잭션에서만. 연결을 돌려 쓰는 풀에서 다음 사람에게 새지 않게. SQL 접속은 화면 서버만 갖는다)
-- 욕설 낱말 칸은 넣지 않는다(상담원이 들은 욕을 화면에 다시 띄우지 않기 위해).
CREATE VIEW mart_agent_me WITH (security_barrier) AS
SELECT a.agent_id, a.display_name,
       CASE WHEN s.agent_id IS NULL OR c.ended_at IS NOT NULL THEN 'idle'::agent_state ELSE s.state END AS state,
       CASE WHEN c.ended_at IS NULL THEN s.call_id END AS call_id,
       CASE WHEN c.ended_at IS NULL THEN s.anger_now END AS anger_now,
       coalesce(s.baseline_ready, false) AS baseline_ready, coalesce(s.conversion_on AND c.ended_at IS NULL, false) AS conversion_on,
       -- Flink는 조각이 올 때만 10분 합계를 다시 쓰므로, 마지막 조각이 10분보다 오래됐으면 0(통화가 끝난 뒤 빨강이 남지 않게)
       CASE WHEN s.updated_at > now() - interval '10 minutes' THEN s.abuse_ms_10m ELSE 0 END AS abuse_ms_10m,
       st.conversion_enabled, st.auto_mode, st.strength, st.voice_id,
       coalesce(today.abuse_ms, 0) AS abuse_ms_today,
       (SELECT count(*) FROM agent_reports r
         WHERE r.agent_id = a.agent_id AND r.source = 'button'
           AND r.event_time >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'))::int AS reports_today,
       (SELECT count(*) FROM protection_actions p
         WHERE p.agent_id = a.agent_id AND p.status = 'open' AND p.kind IN ('rest', 'task_switch'))::int AS open_rest_actions,
       s.updated_at,
       CASE WHEN c.ended_at IS NULL THEN c.started_at END AS call_started_at,
       (SELECT count(*) FROM calls x WHERE x.agent_id = a.agent_id AND x.started_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'))::int AS calls_today,
       coalesce(st.denoise_enabled, true) AS denoise_enabled
FROM agents a
LEFT JOIN agent_status_live s USING (agent_id)
LEFT JOIN calls c ON c.call_id = s.call_id
LEFT JOIN agent_settings st ON st.agent_id = a.agent_id
LEFT JOIN LATERAL (
    SELECT sum(abuse_ms)::bigint AS abuse_ms
    FROM agent_exposure_1m x
    WHERE x.agent_id = a.agent_id
      AND x.window_start >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul')
) today ON true
WHERE a.agent_id = current_setting('cushion.agent_id', true);

-- 구체화 뷰 새로 고침 (Flink 작업 또는 cron이 5분마다 호출)
CREATE FUNCTION refresh_marts() RETURNS void LANGUAGE sql AS $$
    REFRESH MATERIALIZED VIEW CONCURRENTLY mart_admin_daily;
    REFRESH MATERIALIZED VIEW CONCURRENTLY mart_admin_abuse;
$$;

-- 읽기 전용 역할: 화면 계정은 뷰만 볼 수 있다 (로그인 계정은 이 역할을 받아 만든다)
CREATE ROLE cushion_admin_ro NOLOGIN;
CREATE ROLE cushion_agent_ro NOLOGIN;
GRANT USAGE ON SCHEMA public TO cushion_admin_ro, cushion_agent_ro;
GRANT SELECT ON mart_admin_live, mart_admin_protection, mart_admin_daily, mart_admin_abuse, mart_admin_minutes TO cushion_admin_ro;
GRANT SELECT ON mart_agent_me TO cushion_agent_ro;

COMMIT;
