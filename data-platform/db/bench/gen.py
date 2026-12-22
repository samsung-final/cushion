"""시험 DB를 300명·약 1달 규모로 불리는 SQL을 만든다(팀 DB가 아니라 복사한 DB에만 실행. bench.sh가 부름).

    python3 gen.py cols.txt 0,24 0,3
기존 가상 상담원 12명의 통화·감지·집계를 25벌(300명)로 복사하고 7일씩 밀어 4벌(약 1달)로 만든다.
같은 패턴의 반복이라 실제 통화 분포와는 다르다.
"""
import collections
import sys

cols = collections.defaultdict(list)
for line in open(sys.argv[1]):
    t, c, ty = line.strip().split("|")
    cols[t].append((c, ty))
c0, c1 = sys.argv[2].split(",")
w0, w1 = sys.argv[3].split(",")
TIME = {"calls": "started_at", "abuse_events": "event_time", "agent_reports": "event_time",
        "agent_exposure_1m": "window_start", "conversion_usage_1d": "day"}


def expr(c, ty):
    if c == "agent_id":
        return "'agent-' || lpad((substr(agent_id, 7)::int + 12 * g.c)::text, 3, '0')"
    if c == "call_id":
        return "'call-' || left(md5(call_id || ':' || g.c || ':' || g.w), 18)"
    if c == "display_name":
        return "display_name || g.c"
    if ty == "uuid":
        return "gen_random_uuid()"
    if ty.startswith("timestamp"):
        return f"{c} + make_interval(days => 8 * g.w)"
    if ty == "date" and c != "hired_on":
        return f"{c} + 8 * g.w"
    return c


print("set session_replication_role = replica;")   # 복사 데이터라 짝은 맞으므로 FK·트리거 검사를 끔
for t in ["agents", *TIME]:
    names = ", ".join(c for c, _ in cols[t])
    vals = ", ".join(expr(c, ty) for c, ty in cols[t])
    weeks = "0, 0" if t == "agents" else f"{w0}, {w1}"
    print(f"insert into {t} ({names}) select {vals} from (select * from {t} where agent_id <= 'agent-012') s, "
          f"(select c, w from generate_series({c0}, {c1}) c, generate_series({weeks}) w where c + w > 0) g;")
print("refresh materialized view mart_admin_daily; refresh materialized view mart_admin_abuse; analyze;")
