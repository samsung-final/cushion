-- 기존 DB용(새 DB는 db/sql/06_call_stats.sql로 이미 만들어짐). 여러 번 실행해도 된다:
-- docker exec -i cushion-postgres psql -U cushion -d cushion -v ON_ERROR_STOP=1 < data-platform/db/migrations/004_call_stats.sql
-- 통화별 조각 집계(Flink가 call.anger 조각을 통화마다 모아 씀). 모델 지표(변환 적용 비율·처리 지연)를 모델 버전별로 내려고 둔다.
-- calls와 이으면 그 통화의 모델 버전 조합이 붙는다. 여러 번 실행해도 된다(기존 DB는 migrations/004_call_stats.sql).
BEGIN;

CREATE TABLE IF NOT EXISTS call_stats (
    call_id        call_id_t      PRIMARY KEY REFERENCES calls ON DELETE CASCADE,   -- 가짜 데이터를 다시 넣을 때 통화와 함께 지워짐
    segments       integer        NOT NULL CHECK (segments >= 0),   -- 0.24초 조각 수
    speech_ms      ms_int         NOT NULL,                         -- 조각 길이 합
    anger_ms       ms_int         NOT NULL,                         -- 화남으로 본 시간
    converted_ms   ms_int         NOT NULL,                         -- 그중 실제로 변환한 시간
    off_ms         ms_int         NOT NULL,                         -- 그중 상담원이 변환을 꺼 둔 시간
    latency_avg_ms double precision NOT NULL CHECK (latency_avg_ms >= 0),
    latency_max_ms ms_int         NOT NULL,
    slow_segments  integer        NOT NULL CHECK (slow_segments >= 0),   -- 처리가 조각 길이(240ms)보다 오래 걸린 조각(실시간을 못 따라감)
    updated_at     timestamptz(3) NOT NULL,
    CHECK (anger_ms <= speech_ms AND converted_ms <= anger_ms AND off_ms <= anger_ms)
);

-- 통화 행보다 먼저 오면 오류 대신 dead_letters로(05_dead_letters.sql). 늦게 온 갱신이 같은 통화의 새 값으로 덮어쓴다
DROP TRIGGER IF EXISTS a_divert_orphan ON call_stats;
CREATE TRIGGER a_divert_orphan BEFORE INSERT ON call_stats FOR EACH ROW EXECUTE FUNCTION divert_orphan();

COMMIT;
