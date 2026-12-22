-- 쿠션 운영 DB 스키마. 설계: docs/db_erd.md
-- 원칙: 시각은 timestamptz(3)·UTC, 길이는 밀리초 정수, 점수는 0~1 real, 정해진 값은 ENUM, 기본은 NOT NULL.
-- 음성·학습 데이터는 넣지 않는다.

BEGIN;

-- ---------- 도메인: 같은 규칙을 여러 칼럼에 한 번에 ----------
CREATE DOMAIN agent_id_t AS varchar(16) CHECK (VALUE ~ '^agent-[0-9]{3,6}$');
CREATE DOMAIN call_id_t  AS varchar(24) CHECK (VALUE ~ '^call-[0-9A-Za-z-]{1,19}$');
CREATE DOMAIN unit_real  AS real        CHECK (VALUE >= 0 AND VALUE <= 1);
CREATE DOMAIN ms_int     AS integer     CHECK (VALUE >= 0);

-- ---------- 정해진 값 ----------
CREATE TYPE model_component AS ENUM ('judge', 'converter', 'vocoder', 'kws');
CREATE TYPE call_end_reason AS ENUM ('normal', 'customer_hangup', 'warned_termination');
CREATE TYPE run_mode        AS ENUM ('live', 'replay');
CREATE TYPE abuse_kind      AS ENUM ('profanity', 'threat');
CREATE TYPE abuse_action    AS ENUM ('mute', 'alert');
CREATE TYPE report_source   AS ENUM ('button', 'termination_system');
CREATE TYPE report_reason   AS ENUM ('abuse', 'threat', 'sexual', 'other');
CREATE TYPE feedback_target AS ENUM ('conversion', 'mute', 'threat_alert');
CREATE TYPE agent_state     AS ENUM ('idle', 'in_call', 'resting');
CREATE TYPE protection_rule AS ENUM ('exposure_10m', 'exposure_daily', 'report', 'termination', 'threat');
CREATE TYPE protection_kind AS ENUM ('rest', 'task_switch', 'preserve_recording', 'notify_manager');
CREATE TYPE action_status   AS ENUM ('open', 'acknowledged', 'done');

-- ---------- 기준 정보 ----------
CREATE TABLE teams (
    team_id   smallint    PRIMARY KEY,
    name      varchar(40) NOT NULL UNIQUE
);

CREATE TABLE agents (
    agent_id     agent_id_t  PRIMARY KEY,
    team_id      smallint    NOT NULL REFERENCES teams,
    display_name varchar(40) NOT NULL,
    hired_on     date        NOT NULL,
    active       boolean     NOT NULL DEFAULT true
);

CREATE TABLE model_versions (
    version_id  varchar(32)     PRIMARY KEY CHECK (version_id ~ '^[a-z0-9][a-z0-9._-]{1,31}$'),
    component   model_component NOT NULL,
    released_at timestamptz(3)  NOT NULL
);

CREATE TABLE kws_keywords (
    keyword_id smallint     PRIMARY KEY,
    word       varchar(16)  NOT NULL UNIQUE,
    kind       abuse_kind   NOT NULL,
    action     abuse_action NOT NULL,
    active     boolean      NOT NULL DEFAULT true,
    CHECK ((kind = 'profanity' AND action = 'mute') OR (kind = 'threat' AND action = 'alert'))   -- 협박은 묵음하지 않고 알림만
);

-- ---------- 원본 (Flink가 이벤트를 그대로 넣음) ----------
CREATE TABLE calls (
    call_id       call_id_t       PRIMARY KEY,
    agent_id      agent_id_t      NOT NULL REFERENCES agents,
    started_at    timestamptz(3)  NOT NULL,
    ended_at      timestamptz(3),                    -- NULL = 통화 중
    end_reason    call_end_reason,                   -- NULL = 통화 중
    run_mode      run_mode        NOT NULL,
    judge_ver     varchar(32)     NOT NULL REFERENCES model_versions,
    converter_ver varchar(32)     NOT NULL REFERENCES model_versions,
    vocoder_ver   varchar(32)     NOT NULL REFERENCES model_versions,
    kws_ver       varchar(32)     NOT NULL REFERENCES model_versions,
    recording_ref varchar(128),                      -- 기업 녹음 시스템의 통화 번호. 음성은 저장하지 않는다
    CHECK (ended_at IS NULL OR ended_at >= started_at),
    CHECK ((ended_at IS NULL) = (end_reason IS NULL))
);
CREATE INDEX calls_agent_started ON calls (agent_id, started_at DESC);
CREATE INDEX calls_open ON calls (agent_id) WHERE ended_at IS NULL;

CREATE TABLE abuse_events (
    event_id    uuid           PRIMARY KEY,
    call_id     call_id_t      NOT NULL REFERENCES calls,
    agent_id    agent_id_t     NOT NULL REFERENCES agents,
    keyword_id  smallint       REFERENCES kws_keywords,   -- NULL = 낱말 미상(지금 욕설 필터는 조각별 묵음 여부·점수만 알려 준다)
    kind        abuse_kind     NOT NULL,
    event_time  timestamptz(3) NOT NULL,
    offset_ms   ms_int         NOT NULL,              -- 통화 시작부터. 녹음에서 구간을 찾는 데 쓴다
    segment_seq integer        NOT NULL CHECK (segment_seq >= 0),
    duration_ms smallint       NOT NULL CHECK (duration_ms BETWEEN 1 AND 1000),
    score       real           NOT NULL,
    action      abuse_action   NOT NULL,
    CHECK ((kind = 'profanity' AND action = 'mute') OR (kind = 'threat' AND action = 'alert'))
);
CREATE INDEX abuse_events_time ON abuse_events (event_time);
CREATE INDEX abuse_events_call ON abuse_events (call_id);

CREATE TABLE agent_reports (
    event_id   uuid           PRIMARY KEY,
    call_id    call_id_t      NOT NULL REFERENCES calls,
    agent_id   agent_id_t     NOT NULL REFERENCES agents,
    event_time timestamptz(3) NOT NULL,
    source     report_source  NOT NULL,
    reason     report_reason  NOT NULL
);
CREATE INDEX agent_reports_agent_time ON agent_reports (agent_id, event_time);

CREATE TABLE agent_feedback (
    event_id    uuid            PRIMARY KEY,
    call_id     call_id_t       NOT NULL REFERENCES calls,
    agent_id    agent_id_t      NOT NULL REFERENCES agents,
    event_time  timestamptz(3)  NOT NULL,
    target      feedback_target NOT NULL,
    segment_seq integer         NOT NULL CHECK (segment_seq >= 0)
);

CREATE TABLE setting_changes (
    event_id           uuid           PRIMARY KEY,
    call_id            call_id_t      REFERENCES calls,   -- NULL = 통화 밖에서 바꿈
    agent_id           agent_id_t     NOT NULL REFERENCES agents,
    event_time         timestamptz(3) NOT NULL,
    conversion_enabled boolean        NOT NULL,
    strength           unit_real      NOT NULL,
    voice_id           varchar(16)    NOT NULL CHECK (voice_id IN ('kim', 'choi', 'bang', 'cha', 'tts_m', 'tts_f'))
);

-- ---------- 집계 (Flink가 같은 키로 덮어씀) ----------
CREATE TABLE agent_settings (
    agent_id           agent_id_t     PRIMARY KEY REFERENCES agents,
    conversion_enabled boolean        NOT NULL DEFAULT true,
    auto_mode          boolean        NOT NULL DEFAULT true,
    strength           unit_real      NOT NULL DEFAULT 0.8,
    voice_id           varchar(16)    NOT NULL DEFAULT 'choi' CHECK (voice_id IN ('kim', 'choi', 'bang', 'cha', 'tts_m', 'tts_f')),
    denoise_enabled    boolean        NOT NULL DEFAULT true,     -- 고객 쪽 잡음 제거(듣는 소리에만)
    updated_at         timestamptz(3) NOT NULL
);

CREATE TABLE agent_status_live (
    agent_id       agent_id_t     PRIMARY KEY REFERENCES agents,
    call_id        call_id_t      REFERENCES calls,      -- NULL = 통화 없음. 통화가 끝나도 마지막 통화가 남는다(화면 뷰가 calls.ended_at으로 대기 표시)
    state          agent_state    NOT NULL,
    anger_now      unit_real,                            -- NULL = 판단 전
    baseline_ready boolean        NOT NULL DEFAULT false,
    conversion_on  boolean        NOT NULL DEFAULT false,
    abuse_ms_10m   integer        NOT NULL DEFAULT 0 CHECK (abuse_ms_10m BETWEEN 0 AND 3600000),   -- 직전 1시간 노출(이름은 예전 그대로)
    updated_at     timestamptz(3) NOT NULL,
    CHECK ((state = 'in_call') = (call_id IS NOT NULL))
);

CREATE TABLE agent_exposure_1m (
    agent_id        agent_id_t     NOT NULL REFERENCES agents,
    window_start    timestamptz(3) NOT NULL CHECK (date_trunc('minute', window_start) = window_start),
    abuse_ms        integer        NOT NULL CHECK (abuse_ms BETWEEN 0 AND 60000),
    anger_avg       unit_real      NOT NULL,
    anger_max       unit_real      NOT NULL,
    converted_ratio unit_real      NOT NULL,          -- 묵음·협박·신고·종료 횟수는 abuse_events·agent_reports에서 바로 센다
    PRIMARY KEY (agent_id, window_start),
    CHECK (anger_avg <= anger_max)
);
CREATE INDEX agent_exposure_1m_time ON agent_exposure_1m (window_start);

CREATE TABLE conversion_usage_1d (
    agent_id     agent_id_t NOT NULL REFERENCES agents,
    day          date       NOT NULL,                    -- Asia/Seoul 기준 날짜
    anger_ms     ms_int     NOT NULL,
    converted_ms ms_int     NOT NULL,
    off_ms       ms_int     NOT NULL,                    -- 상담원이 변환을 끈 시간
    PRIMARY KEY (agent_id, day),
    CHECK (converted_ms <= anger_ms)
);

CREATE TABLE protection_actions (
    action_id       char(32)        PRIMARY KEY CHECK (action_id ~ '^[0-9a-f]{32}$'),   -- md5(agent, rule, 시간 구간)
    agent_id        agent_id_t      NOT NULL REFERENCES agents,
    call_id         call_id_t       REFERENCES calls,    -- NULL = 하루 누적 규칙
    created_at      timestamptz(3)  NOT NULL,
    rule            protection_rule NOT NULL,
    kind            protection_kind NOT NULL,
    evidence_ms     ms_int,
    evidence_score  unit_real,
    status          action_status   NOT NULL DEFAULT 'open',
    acknowledged_at timestamptz(3),
    retention_hold  boolean         NOT NULL DEFAULT false,   -- 녹음 보존 요청
    CHECK ((status = 'open') = (acknowledged_at IS NULL)),
    CHECK (rule <> 'threat' OR (call_id IS NOT NULL AND retention_hold))   -- 협박은 통화와 녹음 보존이 반드시 붙는다
);
CREATE INDEX protection_actions_open ON protection_actions (created_at DESC) WHERE status = 'open';
CREATE INDEX protection_actions_agent ON protection_actions (agent_id, created_at DESC);

-- Flink의 덮어쓰기(같은 action_id 재전송: 장애 복구·작업 재제출)가 관리자가 처리한 상태를 되돌리지 않게 처음 값을 지킨다
CREATE FUNCTION keep_action_progress() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.created_at := OLD.created_at;
    IF OLD.status <> 'open' AND NEW.status = 'open' THEN
        NEW.status := OLD.status; NEW.acknowledged_at := OLD.acknowledged_at;
    END IF;
    NEW.retention_hold := OLD.retention_hold OR NEW.retention_hold;
    RETURN NEW;
END $$;
CREATE TRIGGER protection_actions_keep BEFORE UPDATE ON protection_actions FOR EACH ROW EXECUTE FUNCTION keep_action_progress();

COMMIT;
