-- 007: 휴식 권고 기준을 '직전 10분 중 60초'에서 '직전 1시간 중 10분'으로 바꾼다. 기존 DB에 한 번 실행
-- docker exec -i cushion-postgres psql -U cushion -d cushion -v ON_ERROR_STOP=1 < data-platform/db/migrations/007_exposure_1h.sql
-- 칸 이름(abuse_ms_10m)과 규칙 이름(exposure_10m)은 화면·계약과 맞추려고 그대로 둔다. 값의 뜻만 직전 1시간 합계로 바뀐다.
-- 이 파일 뒤에 Flink 작업을 다시 제출해야 새 기준으로 계산한다: cd data-platform && bash flink/resubmit.sh
BEGIN;

ALTER TABLE agent_status_live DROP CONSTRAINT IF EXISTS agent_status_live_abuse_ms_10m_check;
ALTER TABLE agent_status_live ADD CONSTRAINT agent_status_live_abuse_ms_10m_check CHECK (abuse_ms_10m BETWEEN 0 AND 3600000);

CREATE OR REPLACE VIEW mart_admin_live AS
SELECT a.agent_id, a.display_name, t.name AS team,
       CASE WHEN s.agent_id IS NULL OR c.ended_at IS NOT NULL THEN 'idle'::agent_state ELSE s.state END AS state,
       CASE WHEN c.ended_at IS NULL THEN s.call_id END AS call_id,
       CASE WHEN c.ended_at IS NULL THEN c.started_at END AS call_started_at,
       CASE WHEN c.ended_at IS NULL THEN s.anger_now END AS anger_now,
       coalesce(s.baseline_ready, false) AS baseline_ready, coalesce(s.conversion_on AND c.ended_at IS NULL, false) AS conversion_on,
       -- Flink는 조각이 올 때만 1시간 합계를 다시 쓰므로, 마지막 조각이 1시간보다 오래됐으면 0(통화가 끝난 뒤 빨강이 남지 않게)
       CASE WHEN s.updated_at > now() - interval '60 minutes' THEN s.abuse_ms_10m ELSE 0 END AS abuse_ms_10m,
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
       -- Flink는 조각이 올 때만 1시간 합계를 다시 쓰므로, 마지막 조각이 1시간보다 오래됐으면 0(통화가 끝난 뒤 빨강이 남지 않게)
       CASE WHEN s.updated_at > now() - interval '60 minutes' THEN s.abuse_ms_10m ELSE 0 END AS abuse_ms_10m,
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

COMMIT;
