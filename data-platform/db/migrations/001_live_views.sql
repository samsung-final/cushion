-- 2026-12-14: mart_admin_live의 agent_id·설정을 agents 기준으로(#36), 화면용 칼럼 추가(통화 시작 시각, 오늘 통화 수·노출·처리 대기 조치)
-- 새로 만드는 DB는 db/sql/02_views.sql에 이미 들어 있다. 기존 DB만:
--   docker exec -i cushion-postgres psql -U cushion -d cushion -v ON_ERROR_STOP=1 < db/migrations/001_live_views.sql
BEGIN;
CREATE OR REPLACE VIEW mart_admin_live AS
SELECT a.agent_id, a.display_name, t.name AS team,
       CASE WHEN s.agent_id IS NULL OR c.ended_at IS NOT NULL THEN 'idle'::agent_state ELSE s.state END AS state,
       CASE WHEN c.ended_at IS NULL THEN s.call_id END AS call_id,
       CASE WHEN c.ended_at IS NULL THEN c.started_at END AS call_started_at,
       CASE WHEN c.ended_at IS NULL THEN s.anger_now END AS anger_now,
       coalesce(s.baseline_ready, false) AS baseline_ready, coalesce(s.conversion_on AND c.ended_at IS NULL, false) AS conversion_on,
       coalesce(s.abuse_ms_10m, 0) AS abuse_ms_10m,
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

CREATE OR REPLACE VIEW mart_agent_me WITH (security_barrier) AS
SELECT a.agent_id, a.display_name,
       CASE WHEN s.agent_id IS NULL OR c.ended_at IS NOT NULL THEN 'idle'::agent_state ELSE s.state END AS state,
       CASE WHEN c.ended_at IS NULL THEN s.call_id END AS call_id,
       CASE WHEN c.ended_at IS NULL THEN s.anger_now END AS anger_now,
       coalesce(s.baseline_ready, false) AS baseline_ready, coalesce(s.conversion_on AND c.ended_at IS NULL, false) AS conversion_on,
       coalesce(s.abuse_ms_10m, 0) AS abuse_ms_10m,
       st.conversion_enabled, st.auto_mode, st.strength, st.voice_id,
       coalesce(today.abuse_ms, 0) AS abuse_ms_today,
       (SELECT count(*) FROM agent_reports r
         WHERE r.agent_id = a.agent_id AND r.source = 'button'
           AND r.event_time >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'))::int AS reports_today,
       (SELECT count(*) FROM protection_actions p
         WHERE p.agent_id = a.agent_id AND p.status = 'open' AND p.kind IN ('rest', 'task_switch'))::int AS open_rest_actions,
       s.updated_at,
       CASE WHEN c.ended_at IS NULL THEN c.started_at END AS call_started_at,
       (SELECT count(*) FROM calls x WHERE x.agent_id = a.agent_id AND x.started_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'))::int AS calls_today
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
COMMIT;
