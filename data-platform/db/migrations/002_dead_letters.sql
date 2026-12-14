-- 기존 DB용(여러 번 실행해도 됨): docker exec -i cushion-postgres psql -U cushion -d cushion -v ON_ERROR_STOP=1 < data-platform/db/migrations/002_dead_letters.sql
-- 새 DB는 db/sql/05_dead_letters.sql이 처음 만들 때 같이 들어간다(내용 같음).
-- 잘못된 행 한 건 때문에 Flink 작업 전체가 멈추지 않게 한다(#32).
-- Flink JDBC 싱크는 한 건이라도 DB 오류가 나면 재시작을 반복하고, 그동안 알림 기록·현황이 모두 멈춘다.
-- 그래서 INSERT 직전에 이 행이 들어갈 수 있는지 미리 보고, 안 되면 dead_letters에 빼 두고 건너뛴다.
--   본다: 부모 기록(상담원·통화·모델 버전), 필수 칸(NOT NULL), 테이블의 값 검사(CHECK)
--   못 본다: 칸의 형식 자체가 틀린 값(목록에 없는 ENUM 값, 도메인 형식 위반, 숫자 자리에 글자). 이런 값은 이 검사보다
--           먼저 DB가 거부하므로 Flink는 재시작을 반복한다(상황판 "데이터 처리: 멈춤"으로 보임)
--   - 통화 행보다 그 통화의 상태·알림 행이 먼저 쓰인 경우(싱크끼리 순서 보장 없음): replay_dead_letters()가 부모가 생긴 뒤 다시 넣는다
--   - 정말 어긋난 행(지운 통화의 늦은 이벤트, 범위를 벗어난 값): dead_letters에 남고, 사람이 보고 지운다
-- 외래 키·CHECK 제약은 그대로 둔다. 이 검사를 거치지 않는 경로(손으로 넣기 등)는 여전히 제약이 막는다.
-- 기존 DB에 다시 실행해도 되게 IF NOT EXISTS / OR REPLACE로 쓴다(migrations/002와 내용 같음).
BEGIN;

CREATE TABLE IF NOT EXISTS dead_letters (
    id          bigserial    PRIMARY KEY,
    table_name  text         NOT NULL,
    row_data    jsonb        NOT NULL,
    reason      text         NOT NULL,
    created_at  timestamptz  NOT NULL DEFAULT now(),
    replayed_at timestamptz                      -- 다시 넣은 시각. NULL = 아직 남아 있음
);
CREATE INDEX IF NOT EXISTS dead_letters_pending ON dead_letters (created_at) WHERE replayed_at IS NULL;

DROP FUNCTION IF EXISTS fk_problem(text, jsonb);    -- 첫 버전 이름(외래 키만 봄)

-- 이 행을 넣으면 안 되는 이유. 괜찮으면 NULL
CREATE OR REPLACE FUNCTION row_problem(tbl text, j jsonb) RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE c record; ok boolean;
BEGIN
    -- 1) 부모 기록
    IF j ? 'agent_id' AND j->>'agent_id' IS NOT NULL AND NOT EXISTS (SELECT 1 FROM agents WHERE agent_id = j->>'agent_id') THEN
        RETURN 'agent 없음: ' || (j->>'agent_id');
    END IF;
    IF tbl <> 'calls' AND j->>'call_id' IS NOT NULL AND NOT EXISTS (SELECT 1 FROM calls WHERE call_id = j->>'call_id') THEN
        RETURN 'call 없음: ' || (j->>'call_id');
    END IF;
    IF tbl = 'calls' AND EXISTS (
           SELECT 1 FROM unnest(ARRAY[j->>'judge_ver', j->>'converter_ver', j->>'vocoder_ver', j->>'kws_ver']) v
           WHERE v IS NOT NULL AND NOT EXISTS (SELECT 1 FROM model_versions m WHERE m.version_id = v)) THEN
        RETURN 'model_version 없음';
    END IF;
    -- 2) 필수 칸
    FOR c IN SELECT attname FROM pg_attribute
             WHERE attrelid = tbl::regclass AND attnum > 0 AND NOT attisdropped AND attnotnull LOOP
        IF j->>c.attname IS NULL THEN
            RETURN '빈 필수 칸: ' || c.attname;
        END IF;
    END LOOP;
    -- 3) 값 검사. 제약 식을 그대로 이 행에 대어 본다(NULL은 통과 = PostgreSQL CHECK와 같은 규칙)
    FOR c IN SELECT conname, pg_get_expr(conbin, conrelid) AS expr FROM pg_constraint
             WHERE conrelid = tbl::regclass AND contype = 'c' LOOP
        EXECUTE format('SELECT (%s) FROM jsonb_populate_record(NULL::%I, $1) AS r', c.expr, tbl) INTO ok USING j;
        IF ok IS FALSE THEN
            RETURN '값 검사 위반: ' || c.conname;
        END IF;
    END LOOP;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION divert_orphan() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    j jsonb := to_jsonb(NEW);
    why text := row_problem(TG_TABLE_NAME, j);
BEGIN
    IF why IS NULL THEN
        RETURN NEW;
    END IF;
    INSERT INTO dead_letters (table_name, row_data, reason) VALUES (TG_TABLE_NAME, j, why);
    RETURN NULL;                                   -- 이 행은 건너뛴다(오류 없이)
END $$;

-- Flink가 쓰는 테이블 전부. 이름순으로 같은 행의 다른 BEFORE 트리거보다 먼저 돈다
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['calls', 'abuse_events', 'agent_reports', 'agent_feedback', 'setting_changes', 'agent_settings',
                             'agent_status_live', 'agent_exposure_1m', 'conversion_usage_1d', 'protection_actions'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS a_divert_orphan ON %I', t);
        EXECUTE format('CREATE TRIGGER a_divert_orphan BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION divert_orphan()', t);
    END LOOP;
END $$;

-- 이제 들어갈 수 있는 행을 다시 넣는다. 넣은 건수를 돌려준다. 대시보드 백엔드가 10초마다 부른다.
-- 같은 키의 행이 이미 있으면 그대로 둔다(그 사이 들어온 새 값을 옛 값으로 덮지 않게).
-- 예외: 통화 행은 종료 정보만 채운다. 통화 시작·종료 행이 둘 다 빠졌다 들어오면 종료가 버려져 "통화 중"으로 남기 때문
CREATE OR REPLACE FUNCTION replay_dead_letters() RETURNS integer LANGUAGE plpgsql AS $$
DECLARE d record; n integer := 0;
BEGIN
    FOR d IN SELECT id, table_name, row_data FROM dead_letters
             WHERE replayed_at IS NULL ORDER BY id FOR UPDATE SKIP LOCKED LOOP
        CONTINUE WHEN row_problem(d.table_name, d.row_data) IS NOT NULL;
        IF d.table_name = 'calls' THEN
            INSERT INTO calls SELECT * FROM jsonb_populate_record(NULL::calls, d.row_data)
            ON CONFLICT (call_id) DO UPDATE SET ended_at = EXCLUDED.ended_at, end_reason = EXCLUDED.end_reason
            WHERE calls.ended_at IS NULL AND EXCLUDED.ended_at IS NOT NULL;
        ELSE
            EXECUTE format('INSERT INTO %I SELECT * FROM jsonb_populate_record(NULL::%I, $1) ON CONFLICT DO NOTHING',
                           d.table_name, d.table_name) USING d.row_data;
        END IF;
        UPDATE dead_letters SET replayed_at = now() WHERE id = d.id;
        n := n + 1;
    END LOOP;
    RETURN n;
END $$;

COMMIT;
