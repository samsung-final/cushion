import { Button, SegmentedControl, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert, angerLevel, api, elapsed, dur, EXPOSURE_10M_MS, KIND_LABEL, LiveRow, min, MinuteRow, ProtectionRow, RULE_LABEL, sec, STATE_LABEL, STATUS,
  subscribeAlerts,
} from "../api";
import { useNow } from "../hooks/useNow";

// 관리자 상황판. 두 번째 모니터·벽 화면에 띄워 두고 스크롤 없이 한 화면으로 본다.
//   맨 위: 상태 한 줄(시계 포함)
//   왼쪽: 팀별 좌석(칸 바탕 = 상담 상태, 굵은 테두리 = 위험) → 상담원 현황 표(위험한 순) → 최근 1시간 분 단위 노출 표
//   오른쪽 위: 실시간 알림(화면을 연 뒤 들어온 것, 떠다니는 팝업 대신 고정 자리)   오른쪽 아래: 보호 조치 대기열
// 하루·주간 추이는 Grafana(분석 화면)에서 본다.

type Risk = "critical" | "warning" | "none";
const RISK_ORDER: Record<Risk, number> = { critical: 0, warning: 1, none: 2 };

// 위험은 지금 상태로만 정한다: 통화 중 고객이 화났거나, 최근 1시간 노출이 기준을 넘으면 빨강. 그 아래 단계면 노랑.
// 처리 안 한 조치는 대기열에서 다루므로 칸 색에 넣지 않는다(쌓이면 모든 칸이 빨개져 아무것도 못 알아봄)
function risk(r: LiveRow): { level: Risk; why: string } {
  const anger = r.state === "in_call" ? r.anger_now ?? 0 : 0;
  if (r.abuse_ms_10m >= EXPOSURE_10M_MS) return { level: "critical", why: `1시간 노출 ${dur(r.abuse_ms_10m)}` };
  if (anger >= 0.7) return { level: "critical", why: "고객 화남" };
  if (anger >= 0.4) return { level: "warning", why: "고객 주의" };
  if (r.abuse_ms_10m >= EXPOSURE_10M_MS * 0.5) return { level: "warning", why: `1시간 노출 ${dur(r.abuse_ms_10m)}` };
  return { level: "none", why: "" };
}

const hms = (iso: string | number) =>
  new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
const RISK_COLOR: Record<Risk, string> = { critical: "var(--c-critical)", warning: "#9a6a00", none: "var(--c-ink-2)" };

export default function AdminPage() {
  const now = useNow();
  const [live, setLive] = useState<LiveRow[]>([]);
  const [prot, setProt] = useState<ProtectionRow[]>([]);
  const [queue, setQueue] = useState<"todo" | "all">("todo");
  const [lastAlert, setLastAlert] = useState<{ a: Alert; latencyMs: number } | null>(null);
  const [feed, setFeed] = useState<{ a: Alert; at: number; acked: boolean }[]>([]);   // 실시간 알림 자리(최근 30건)
  const [mins, setMins] = useState<MinuteRow[]>([]);
  const [pipe, setPipe] = useState<{ flink: string; dead_letters: number } | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const names = useRef(new Map<string, string>());   // 알림에 이름을 붙이려고. 알림 연결을 2초마다 다시 맺지 않게 ref로 둠

  const reload = useCallback(async () => {
    try {
      const [l, p] = await Promise.all([api.live(), api.protection()]);
      setLive(l);
      setProt(p);
      setLoadErr(null);
      names.current = new Map(l.map((r) => [r.agent_id, r.display_name]));
    } catch (e) {
      setLoadErr(String(e));
    }
  }, []);

  useEffect(() => {
    notifications.clean();   // 예전 버전이 띄운 닫히지 않는 알림 팝업이 남아 있으면 치운다(알림은 이제 오른쪽 자리에만)
    reload();
    const t = window.setInterval(reload, 2000);
    return () => window.clearInterval(t);
  }, [reload]);

  // 데이터 처리(Flink)가 멈추면 알림·현황이 모두 멈추므로 10초마다 확인해 맨 위에 띄운다
  useEffect(() => {
    const load = () => api.pipeline().then(setPipe).catch(() => setPipe(null));
    load();
    const t = window.setInterval(load, 10000);
    return () => window.clearInterval(t);
  }, []);

  // 분 단위 노출은 1분마다 한 칸씩 늘어나므로 30초마다만 읽는다
  useEffect(() => {
    const load = () => api.minutes(60).then(setMins).catch(() => undefined);
    load();
    const t = window.setInterval(load, 30000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(
    () =>
      subscribeAlerts((a) => {
        setLastAlert({ a, latencyMs: Date.now() - new Date(a.event_time).getTime() });   // 이벤트 시각 → 화면 도착(같은 PC 시계 기준)
        setFeed((xs) => (xs.some((x) => x.a.action_id === a.action_id) ? xs : [{ a, at: Date.now(), acked: false }, ...xs].slice(0, 30)));
        reload();
      }),
    [reload],
  );

  const act = async (id: string, s: "acknowledged" | "done") => {
    try {
      await api.setStatus(id, s);
      setFeed((xs) => xs.map((x) => (x.a.action_id === id ? { ...x, acked: true } : x)));
    } catch (e) {
      notifications.show({ color: "red", title: "상태를 바꾸지 못했습니다", message: `${e}. 다른 관리자가 먼저 처리했을 수 있습니다. 목록을 새로 읽었습니다.` });
    }
    reload();
  };

  const rows = useMemo(
    () => live.map((r) => ({ r, k: risk(r) })).sort((a, b) => RISK_ORDER[a.k.level] - RISK_ORDER[b.k.level] || b.r.abuse_ms_10m - a.r.abuse_ms_10m),
    [live],
  );
  const teams = useMemo(() => {
    const m = new Map<string, LiveRow[]>();
    for (const r of [...live].sort((a, b) => a.agent_id.localeCompare(b.agent_id))) m.set(r.team, [...(m.get(r.team) ?? []), r]);
    return [...m.entries()];
  }, [live]);

  const count = (f: (r: LiveRow) => boolean) => live.filter(f).length;
  const inCall = count((r) => r.state === "in_call");
  const critical = rows.filter((x) => x.k.level === "critical").length;
  const warning = rows.filter((x) => x.k.level === "warning").length;
  const openTotal = live.reduce((s, r) => s + r.open_actions, 0);   // 목록(최근 50건)이 아니라 상담원별 전체 대기 건수의 합
  const pipeOk = pipe?.flink === "RUNNING";
  const shown = queue === "todo" ? prot.filter((p) => p.status !== "done") : prot;

  return (
    <div className="board">
      {/* 상태 한 줄 */}
      <div className="statusbar num" role="status" aria-live="polite">
        <div>통화 중<b>{inCall}<small> / {live.length}명</small></b></div>
        <div>대기·휴식<b>{live.length - inCall}명</b></div>
        <div>변환 사용<b>{count((r) => r.state === "in_call" && r.conversion_on)}명</b></div>
        <div className={critical ? "alert" : undefined}>위험<b>{critical}명</b></div>
        <div className={warning ? "warn" : undefined}>주의<b>{warning}명</b></div>
        <div className={openTotal ? "alert" : undefined}>처리할 조치<b>{openTotal}건</b></div>
        <div>오늘 폭언 노출 합계<b>{Math.round(live.reduce((s, r) => s + (r.abuse_ms_today ?? 0), 0) / 60000)}분</b></div>
        <div>오늘 통화<b>{live.reduce((s, r) => s + (r.calls_today ?? 0), 0)}건</b></div>
        <div className={pipeOk ? undefined : "alert"} title="Flink 작업 상태. 멈추면 data-platform/flink/resubmit.sh로 다시 띄운다">
          데이터 처리<b>{pipe === null ? "확인 불가" : pipeOk ? "정상" : "멈춤"}</b>
          {pipe !== null && (pipe.dead_letters > 0 ? <small style={{ color: "#9a6a00" }}>못 넣은 기록 {pipe.dead_letters}건</small>
            : !pipeOk && <small>{pipe.flink}</small>)}
        </div>
        <div className="clock">
          <b>{hms(now)}</b>
          {loadErr ? <span style={{ color: "var(--c-critical)" }}>연결 끊김: 백엔드(8000)·DB 확인</span>
            : <>2초마다 갱신</>}
        </div>
      </div>

      <div className="board-left">
        {/* 팀별 좌석 */}
        <section className="teams" aria-label="팀별 좌석">
          {teams.length === 0 && <div className="panel" style={{ padding: 16 }}><Text size="sm" c="dimmed">등록된 상담원이 없습니다. 가짜 데이터는 data-platform/README.md를 보세요.</Text></div>}
          {teams.map(([team, rs]) => {
            const risky = rs.filter((r) => risk(r).level === "critical").length;
            return (
              <div className="panel" key={team}>
                <div className="panel-head">
                  {team}
                  <small className="num">
                    통화 {rs.filter((r) => r.state === "in_call").length}/{rs.length}
                    {risky > 0 && <span style={{ color: "var(--c-critical)", fontWeight: 700 }}>, 위험 {risky}</span>}
                  </small>
                </div>
                <div className="seats">{rs.map((r) => <Seat key={r.agent_id} r={r} now={now} />)}</div>
              </div>
            );
          })}
        </section>

        {/* 상담원 현황 표 */}
        <section className="panel fill" aria-label="상담원 현황">
          <div className="panel-head">
            <span>상담원 현황 <small>위험한 순. 막대 끝이 1시간 기준(10분)</small></span>
            <span className="legend">
              <Legend swatch={{ background: "#eaf6ec", border: "1px solid #b9dcbf" }} label="통화 중" />
              <Legend swatch={{ background: "#eef0fb", border: "1px solid #c6cdee" }} label="휴식" />
              <Legend swatch={{ background: "#fff", border: "1px solid var(--c-line)" }} label="대기" />
              <Legend swatch={{ background: "#fff", outline: `2px solid ${STATUS.critical}`, outlineOffset: -1 }} label="위험" />
              <Legend swatch={{ background: "#fff", outline: `2px solid ${STATUS.warning}`, outlineOffset: -1 }} label="주의" />
            </span>
          </div>
          <div className="scroll">
            <table className="qtable">
              <thead>
                <tr>
                  <th>상담원</th><th>팀</th><th>상태</th><th className="r">경과</th><th>고객 감정</th><th>변환</th>
                  <th style={{ width: "24%" }}>최근 1시간 노출</th><th className="r">오늘 통화</th><th className="r">오늘 노출</th><th className="r">미처리</th><th>판단</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ r, k }) => {
                  const c = r.state === "in_call";
                  const lv = angerLevel(c ? r.anger_now : null);
                  const ratio = r.abuse_ms_10m / EXPOSURE_10M_MS;
                  return (
                    <tr key={r.agent_id} data-risk={k.level}>
                      <td><b>{r.display_name}</b></td>
                      <td className="muted">{r.team}</td>
                      <td>{STATE_LABEL[r.state] ?? r.state}</td>
                      <td className="r num">{c ? elapsed(r.call_started_at, now) : ""}</td>
                      <td>{c ? <span className="inline"><span className="dot" style={{ background: lv.color, width: 8, height: 8 }} aria-hidden="true" />{lv.label}</span> : <span className="muted">-</span>}</td>
                      <td>{c && r.conversion_on ? <b style={{ color: "var(--c-convert)" }}>사용</b> : <span className="muted">-</span>}</td>
                      <td>
                        <span className="inline num">
                          <span className="bar" aria-hidden="true">
                            <span style={{ width: `${Math.min(100, ratio * 100)}%`, background: ratio >= 1 ? STATUS.critical : ratio >= 0.5 ? STATUS.warning : STATUS.good }} />
                          </span>
                          <span style={{ minWidth: 44, textAlign: "right" }}>{dur(r.abuse_ms_10m)}</span>
                        </span>
                      </td>
                      <td className="r num">{r.calls_today}건</td>
                      <td className="r num">{min(r.abuse_ms_today)}</td>
                      <td className="r num" style={{ color: r.open_actions ? "var(--c-critical)" : undefined }}>{r.open_actions || ""}</td>
                      <td style={{ color: RISK_COLOR[k.level], fontWeight: k.level === "none" ? 400 : 700 }}>{k.level === "none" ? "정상" : k.why}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        {/* 최근 1시간 분 단위 노출: 한 줄 = 상담원, 한 칸 = 1분, 진할수록 그 1분에 폭언을 오래 들음 */}
        <MinuteGrid agents={teams.flatMap(([, rs]) => rs)} rows={mins} now={now} />
      </div>

      <div className="board-right">
        {/* 실시간 알림 자리: 떠다니는 팝업 대신 여기에 쌓인다 */}
        <section className="panel alarms" aria-label="실시간 알림" aria-live="polite">
          <div className="panel-head">
            <span>실시간 알림 <small className="num">이 화면을 연 뒤 {feed.length}건{lastAlert && `, 마지막 ${(lastAlert.latencyMs / 1000).toFixed(1)}초 만에 도착`}</small></span>
            {feed.length > 0 && <Button size="compact-xs" variant="subtle" color="gray" onClick={() => setFeed([])}>모두 지우기</Button>}
          </div>
          <div className="scroll">
            {feed.length === 0 ? (
              <Text size="sm" c="dimmed" ta="center" py="lg">새 알림이 오면 여기에 쌓입니다. 협박은 빨간 줄로 표시됩니다.</Text>
            ) : feed.map(({ a, at, acked }) => (
              <div key={a.action_id} className="alarm" data-rule={a.rule} data-acked={acked || undefined}>
                <span className="num alarm-time">{hms(a.event_time)}</span>
                <span className="alarm-body">
                  <b>{names.current.get(a.agent_id) ?? a.agent_id}</b>{" "}
                  <span className="alarm-rule">{RULE_LABEL[a.rule] ?? a.rule}</span>
                  {a.evidence_ms ? <span className="num"> {dur(a.evidence_ms)}</span> : null}
                  <span className="muted">, {KIND_LABEL[a.kind] ?? a.kind}</span>
                </span>
                {now - at < 20000 && !acked && <span className="alarm-new">새</span>}
                {acked ? <span className="muted" style={{ fontSize: 12 }}>확인함</span>
                  : <Button size="compact-xs" variant="default" onClick={() => act(a.action_id, "acknowledged")}>확인</Button>}
              </div>
            ))}
          </div>
        </section>

        {/* 보호 조치 대기열 */}
        <section className="panel fill" aria-label="보호 조치">
          <div className="panel-head">
            <span>보호 조치 <small className="num">{shown.length}건 표시</small></span>
            <SegmentedControl size="xs" value={queue} onChange={(v) => setQueue(v as "todo" | "all")}
              data={[{ value: "todo", label: "처리할 것" }, { value: "all", label: "최근 50건" }]} aria-label="보호 조치 목록 범위" />
          </div>
          <div className="scroll">
            {shown.length === 0 ? (
              <Text size="sm" c="dimmed" ta="center" py="xl">처리할 조치가 없습니다.</Text>
            ) : (
              <table className="qtable">
                <thead>
                  <tr><th>시각</th><th>상담원</th><th>사유와 조치</th><th className="r">처리</th></tr>
                </thead>
                <tbody>
                  {shown.map((p) => (
                    <tr key={p.action_id} data-rule={p.rule} data-status={p.status}>
                      <td className="num">{hms(p.created_at)}</td>
                      <td style={{ whiteSpace: "nowrap" }}><b>{p.display_name}</b> <span className="muted">{p.team.split(" ")[0]}</span></td>
                      <td>
                        <span style={{ fontWeight: 700, color: p.rule === "threat" ? "var(--c-critical)" : undefined }}>{RULE_LABEL[p.rule] ?? p.rule}</span>
                        {p.evidence_ms ? <span className="num"> {dur(p.evidence_ms)}</span> : null}
                        <span className="muted">, {KIND_LABEL[p.kind] ?? p.kind}</span>
                      </td>
                      <td className="r" style={{ whiteSpace: "nowrap" }}>
                        {p.status === "done" ? <span className="muted">완료됨</span> : (
                          <>
                            {p.status === "open" ? <Button size="compact-xs" variant="default" onClick={() => act(p.action_id, "acknowledged")}>확인</Button>
                              : <span className="muted" style={{ marginRight: 6 }}>확인함</span>}{" "}
                            <Button size="compact-xs" onClick={() => act(p.action_id, "done")}>완료</Button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>

      </div>
    </div>
  );
}

function Legend({ swatch, label }: { swatch: React.CSSProperties; label: string }) {
  return (
    <span className="inline">
      <span style={{ width: 14, height: 10, borderRadius: 2, ...swatch }} aria-hidden="true" />{label}
    </span>
  );
}

// 좌석 한 칸: 바탕 = 상담 상태, 굵은 테두리 = 위험. 위험 이유를 글자로도 적는다(색만으로 알리지 않음)
function Seat({ r, now }: { r: LiveRow; now: number }) {
  const inCall = r.state === "in_call";
  const k = risk(r);
  const level = angerLevel(inCall ? r.anger_now : null);
  return (
    <div className="seat" data-state={r.state} data-risk={k.level} title={`${r.display_name} (${r.agent_id}), 오늘 ${r.calls_today}건, 오늘 노출 ${min(r.abuse_ms_today)}`}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
        <span className="seat-name">{r.display_name}</span>
        <span className="seat-time num" style={{ color: inCall ? "var(--c-ink)" : "var(--c-ink-2)" }}>{inCall ? elapsed(r.call_started_at, now) : STATE_LABEL[r.state] ?? r.state}</span>
      </div>
      <div className="inline" style={{ marginTop: 3, color: "var(--c-ink-2)" }}>
        {inCall ? <><span className="dot" style={{ background: level.color, width: 7, height: 7 }} aria-hidden="true" />고객 {level.label}</> : <span>통화 없음</span>}
        {inCall && r.conversion_on && <span style={{ color: "var(--c-convert)", fontWeight: 700, marginLeft: "auto" }}>변환</span>}
      </div>
      <div className="num" style={{ marginTop: 3, color: RISK_COLOR[k.level], fontWeight: k.level === "none" ? 400 : 700 }}>
        {k.why || (r.open_actions > 0 ? `미처리 조치 ${r.open_actions}건` : `1시간 노출 ${dur(r.abuse_ms_10m)}`)}
      </div>
    </div>
  );
}

// 분 단위 노출 표. 색은 한 색의 진하기 5단계(0초, 1~9초, 10~19초, 20~39초, 40초 이상)이고 범례에 글자로 적는다
const STEPS = [
  { upto: 0, color: "#eef1f4", label: "0초" },
  { upto: 9999, color: "#fcd9bd", label: "1~9초" },
  { upto: 19999, color: "#f6a868", label: "10~19초" },
  { upto: 39999, color: "#e0702e", label: "20~39초" },
  { upto: 60000, color: "#9c3d12", label: "40초 이상" },
];
const stepOf = (ms: number) => STEPS.find((s) => ms <= s.upto) ?? STEPS[STEPS.length - 1];
const hm = (t: number) => new Date(t).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour12: false, hour: "2-digit", minute: "2-digit" });

function MinuteGrid({ agents, rows, now }: { agents: LiveRow[]; rows: MinuteRow[]; now: number }) {
  const N = 60;
  const end = Math.floor(now / 60000) * 60000;                       // 지금 분(진행 중)
  const cols = Array.from({ length: N }, (_, i) => end - (N - 1 - i) * 60000);
  const byKey = new Map(rows.map((r) => [`${r.agent_id}|${new Date(r.window_start).getTime()}`, r.abuse_ms]));
  return (
    <section className="panel minutes" aria-label="최근 1시간 분 단위 폭언 노출">
      <div className="panel-head">
        <span>최근 1시간 폭언 노출 <small>한 칸 = 1분, 진할수록 그 1분에 오래 들음</small></span>
        <span className="legend">
          {STEPS.map((s) => <span key={s.label} className="inline"><span style={{ width: 12, height: 10, background: s.color }} aria-hidden="true" />{s.label}</span>)}
        </span>
      </div>
      <div className="scroll" style={{ padding: "8px 12px 6px" }}>
        <div className="mgrid" style={{ gridTemplateColumns: `72px repeat(${N}, minmax(0, 1fr)) 64px` }}>
          {agents.map((a) => {
            let total = 0;
            return [
              <span key={a.agent_id + "n"} className="mgrid-name">{a.display_name}</span>,
              ...cols.map((t) => {
                const ms = byKey.get(`${a.agent_id}|${t}`) ?? 0;
                total += ms;
                return <span key={a.agent_id + t} className="mgrid-cell" style={{ background: stepOf(ms).color }} title={`${a.display_name} ${hm(t)} 노출 ${sec(ms)}`} />;
              }),
              <span key={a.agent_id + "t"} className="mgrid-total num">{min(total)}</span>,
            ];
          })}
          <span />
          {cols.map((t, i) => <span key={"x" + t} className="mgrid-axis num">{i % 10 === 0 ? hm(t) : ""}</span>)}
          <span className="mgrid-axis" style={{ textAlign: "right" }}>1시간 합</span>
        </div>
      </div>
    </section>
  );
}
