"""대시보드 미리 보기용 가짜 운영 데이터를 SQL로 만든다(가상 상담원 12명, 최근 7일).
실제 통화가 아니라 모양만 맞춘 숫자다. Flink가 붙으면 이 데이터는 지운다(run_mode='replay', recording_ref는 'fake-' 접두사).

사용: python3 data-platform/db/seed/seed_fake.py | docker exec -i cushion-postgres psql -U cushion -d cushion -v ON_ERROR_STOP=1 -q
지우기: 같은 명령에 --clear
상담원만(파이프라인 시험용): 같은 명령에 --agents-only
"""
import hashlib
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

R = random.Random(12)
NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)
KST = timezone(timedelta(hours=9))
TEAMS = [(1, "1팀 일반 상담"), (2, "2팀 요금·해지"), (3, "3팀 장애 접수")]
NAMES = ["김하늘", "이도윤", "박서연", "최민준", "정유나", "강지호", "조수아", "윤시우", "장하린", "임준서", "한예린", "오태윤"]
VOICES = ["kim", "choi", "bang", "cha", "tts_m", "tts_f"]
PROF = list(range(1, 11))
THREAT = [21, 22, 23, 24, 25]
VERS = ("judge3-v1", "conv-ko-team2", "knnvc-hifigan", "kws-v12")


def q(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(round(v, 4)) if isinstance(v, float) else str(v)
    if isinstance(v, datetime):
        return "'" + v.isoformat(timespec="milliseconds") + "'"
    return "'" + str(v).replace("'", "''") + "'"


def insert(table, cols, rows, conflict=""):
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        print(f"INSERT INTO {table} ({', '.join(cols)}) VALUES")
        print(",\n".join("(" + ", ".join(q(v) for v in r) + ")" for r in chunk) + f" {conflict};")


def md5(*parts):
    return hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()


def main():
    print("BEGIN;")
    print("DELETE FROM protection_actions; DELETE FROM agent_exposure_1m; DELETE FROM conversion_usage_1d; "
          "DELETE FROM agent_status_live; DELETE FROM agent_settings; DELETE FROM setting_changes; DELETE FROM agent_feedback; "
          "DELETE FROM agent_reports; DELETE FROM abuse_events; DELETE FROM calls; DELETE FROM agents; DELETE FROM teams;")
    if "--clear" in sys.argv:
        print("COMMIT;")
        return

    insert("teams", ["team_id", "name"], TEAMS)
    agents = [(f"agent-{i + 1:03d}", TEAMS[i % 3][0], NAMES[i], (NOW - timedelta(days=R.randint(60, 1500))).date(), True)
              for i in range(12)]
    insert("agents", ["agent_id", "team_id", "display_name", "hired_on", "active"], agents)
    if "--agents-only" in sys.argv:                     # 파이프라인 시험용: 상담원·설정만 넣고 운영 기록은 비움
        insert("agent_settings", ["agent_id", "conversion_enabled", "auto_mode", "strength", "voice_id", "updated_at"],
               [(a[0], True, True, 0.8, "choi", NOW) for a in agents])
        print("COMMIT;")
        return
    # 상담원마다 "거친 고객을 많이 받는 정도"를 다르게
    rough = {a[0]: R.choice([0.05, 0.1, 0.1, 0.2, 0.35]) for a in agents}

    calls, abuse, reports, fb, exp, prot, stats = [], [], [], [], [], [], []
    usage = {}
    open_call = {}
    n = 0
    for aid, *_ in agents:
        for d in range(7, -1, -1):
            day0 = (NOW.astimezone(KST) - timedelta(days=d)).replace(hour=9, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
            t = day0 + timedelta(minutes=R.randint(0, 20))
            if d == 0:                                     # 오늘은 지금 시각에 근무 중인 것처럼(실시간 화면 미리 보기용)
                day0 = NOW - timedelta(hours=7, minutes=50)
            end_of_day = day0 + timedelta(hours=8) if d else NOW + timedelta(hours=1)
            daily_ms = 0
            while t < min(end_of_day, NOW):
                n += 1
                cid = f"call-{n:06d}"
                dur = timedelta(seconds=R.randint(90, 600))
                angry = R.random() < rough[aid]
                live = d == 0 and t + dur > NOW            # 지금 통화 중
                end = None if live else t + dur
                reason = None if live else ("warned_termination" if angry and R.random() < 0.15 else R.choice(["normal"] * 9 + ["customer_hangup"]))
                calls.append((cid, aid, t, end, reason, "replay", *VERS, f"fake-rec-{n:06d}"))
                if live:
                    open_call[aid] = (cid, t, angry)
                # 1분 집계
                m = t.replace(second=0, microsecond=0)
                stop = min(t + dur, NOW)
                cs = [0, 0, 0, 0, 0]                       # 통화별 조각 집계(call_stats): 조각 수, 말한 시간, 화남, 변환, 끈 시간
                while m < stop:
                    a_ms = R.randint(8000, 45000) if angry and R.random() < 0.7 else (R.randint(0, 3000) if R.random() < 0.15 else 0)
                    amax = min(1.0, (0.55 + R.random() * 0.45) if a_ms > 8000 else R.random() * 0.5)
                    aavg = amax * R.uniform(0.4, 0.9)
                    mutes = R.choice([0, 0, 1, 2, 3]) if a_ms > 8000 else 0
                    thr = 1 if a_ms > 30000 and R.random() < 0.08 else 0
                    exp.append([aid, m, a_ms, aavg, amax, R.uniform(0.6, 1.0) if a_ms else 0.0])
                    daily_ms += a_ms
                    off = R.random() < 0.1
                    u = usage.setdefault((aid, (m.astimezone(KST)).date()), [0, 0, 0])
                    u[0] += a_ms
                    u[1] += 0 if off else int(a_ms * R.uniform(0.7, 1.0))
                    u[2] += R.randint(10000, 60000) if off else 0
                    sp = int(min(60000, (stop - max(m, t)).total_seconds() * 1000))
                    am = min(a_ms, sp)
                    conv = 0 if off else int(am * R.uniform(0.7, 1.0))
                    cs = [cs[0] + sp // 240, cs[1] + sp, cs[2] + am, cs[3] + conv, cs[4] + (am if off else 0)]
                    for _ in range(mutes):
                        off_ms = max(0, int((m - t).total_seconds() * 1000) + R.randint(0, 59000))
                        abuse.append((str(uuid.UUID(int=R.getrandbits(128))), cid, aid, R.choice(PROF), "profanity", m + timedelta(seconds=R.randint(0, 59)),
                                      max(0, off_ms), off_ms // 240, 240, R.uniform(3.06, 5.5), "mute"))
                    if thr:
                        off_ms = max(0, int((m - t).total_seconds() * 1000) + R.randint(0, 59000))
                        ts = m + timedelta(seconds=R.randint(0, 59))
                        abuse.append((str(uuid.UUID(int=R.getrandbits(128))), cid, aid, R.choice(THREAT), "threat", ts, max(0, off_ms), off_ms // 240, 240,
                                      R.uniform(-1.0, -0.2), "alert"))
                        prot.append([md5(aid, "threat", cid, off_ms), aid, cid, ts, "threat", "preserve_recording", None, None, "open", None, True])
                    m += timedelta(minutes=1)
                lat = R.gauss(118, 8)
                stats.append((cid, cs[0], cs[1], cs[2], cs[3], cs[4], round(lat, 1), int(lat + R.uniform(30, 120)),
                              R.choice([0] * 8 + [1, 2]), stop))
                if angry and not live and R.random() < 0.35:
                    rt = t + dur - timedelta(seconds=R.randint(5, 60))
                    reports.append((str(uuid.UUID(int=R.getrandbits(128))), cid, aid, rt, "button", R.choice(["abuse"] * 4 + ["threat", "sexual", "other"])))
                    prot.append([md5(aid, "report", cid), aid, cid, rt, "report", "rest", None, None, "open", None, False])
                if reason == "warned_termination":
                    reports.append((str(uuid.UUID(int=R.getrandbits(128))), cid, aid, t + dur, "termination_system", "other"))
                    prot.append([md5(aid, "termination", cid), aid, cid, t + dur, "termination", "rest", None, None, "open", None, False])
                if angry and R.random() < 0.05:
                    fb.append((str(uuid.UUID(int=R.getrandbits(128))), cid, aid, t + dur / 2, R.choice(["conversion", "mute"]), R.randint(0, 1500)))
                t = t + dur + timedelta(seconds=R.randint(20, 240))
            if daily_ms >= 30 * 60 * 1000:
                prot.append([md5(aid, "exposure_daily", day0.date()), aid, None, min(end_of_day, NOW), "exposure_daily", "task_switch",
                             daily_ms, None, "open", None, False])

    # 오래된 조치는 처리된 것으로
    for p in prot:
        if p[3] < NOW - timedelta(hours=3):
            p[8], p[9] = R.choice([("done", p[3] + timedelta(minutes=R.randint(2, 30))), ("acknowledged", p[3] + timedelta(minutes=R.randint(1, 10)))])

    insert("calls", ["call_id", "agent_id", "started_at", "ended_at", "end_reason", "run_mode", "judge_ver", "converter_ver", "vocoder_ver", "kws_ver",
                     "recording_ref"], calls)
    insert("call_stats", ["call_id", "segments", "speech_ms", "anger_ms", "converted_ms", "off_ms", "latency_avg_ms", "latency_max_ms",
                          "slow_segments", "updated_at"], stats)
    insert("abuse_events", ["event_id", "call_id", "agent_id", "keyword_id", "kind", "event_time", "offset_ms", "segment_seq", "duration_ms", "score", "action"], abuse)
    insert("agent_reports", ["event_id", "call_id", "agent_id", "event_time", "source", "reason"], reports)
    insert("agent_feedback", ["event_id", "call_id", "agent_id", "event_time", "target", "segment_seq"], fb)
    # 앞 통화 끝과 다음 통화 시작이 같은 1분에 걸리면 한 행으로 합친다(기본 키가 상담원·분)
    merged = {}
    for e in exp:
        k = (e[0], e[1])
        if k not in merged:
            merged[k] = list(e)
            continue
        g = merged[k]
        g[2] = min(60000, g[2] + e[2]); g[4] = max(g[4], e[4]); g[3] = min(max(g[3], e[3]), g[4]); g[5] = max(g[5], e[5])
    insert("agent_exposure_1m", ["agent_id", "window_start", "abuse_ms", "anger_avg", "anger_max", "converted_ratio"],
           [tuple(e) for e in merged.values()])
    insert("conversion_usage_1d", ["agent_id", "day", "anger_ms", "converted_ms", "off_ms"], [(k[0], k[1], *v) for k, v in usage.items()])
    insert("protection_actions", ["action_id", "agent_id", "call_id", "created_at", "rule", "kind", "evidence_ms", "evidence_score", "status",
                                  "acknowledged_at", "retention_hold"], [tuple(p) for p in prot], "ON CONFLICT (action_id) DO NOTHING")
    insert("agent_settings", ["agent_id", "conversion_enabled", "auto_mode", "strength", "voice_id", "updated_at"],
           [(a[0], R.random() > 0.15, R.random() > 0.3, R.choice([0.6, 0.8, 0.8, 1.0]), R.choice(VOICES), NOW - timedelta(days=R.randint(0, 6)))
            for a in agents])
    live = []
    for aid, *_ in agents:
        recent = [e for e in exp if e[0] == aid and e[1] > NOW - timedelta(minutes=60)]
        if aid in open_call:
            cid, _, angry = open_call[aid]
            anger = round(R.uniform(0.6, 0.98) if angry else R.uniform(0.0, 0.3), 3)
            live.append((aid, cid, "in_call", anger, True, anger >= 0.4, min(3600000, sum(e[2] for e in recent)), NOW))
        else:
            live.append((aid, None, R.choice(["idle", "idle", "resting"]), None, False, False, 0, NOW))
    insert("agent_status_live", ["agent_id", "call_id", "state", "anger_now", "baseline_ready", "conversion_on", "abuse_ms_10m", "updated_at"], live)
    print("SELECT refresh_marts();")
    print("COMMIT;")
    print(f"-- calls {len(calls)}, exposure_1m {len(exp)}, abuse {len(abuse)}, reports {len(reports)}, protection {len(prot)}", file=sys.stderr)


if __name__ == "__main__":
    main()
