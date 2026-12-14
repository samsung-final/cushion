import { Button, SegmentedControl, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert, angerLevel, api, elapsed, EXPOSURE_10M_MS, KIND_LABEL, kst, LiveRow, min, ProtectionRow, RULE_LABEL, sec, STATE_LABEL, STATUS,
  subscribeAlerts,
} from "../api";
import { useNow } from "../hooks/useNow";

// 관리자 상황판.
// 콜센터 관리자는 벽 화면·두 번째 모니터에 띄워 두고 "누가 지금 힘든가"와 "처리할 조치"만 본다.
//   맨 위: 상태 한 줄 · 왼쪽: 좌석 배치도(칸 바탕 = 상담 상태, 굵은 테두리 = 위험) · 오른쪽: 조치 대기열 표
// 하루·주간 추이 분석은 Grafana(분석 화면)에서 본다.

type Risk = "critical" | "warning" | "none";

// 위험은 지금 상태로만 정한다: 통화 중 고객이 화났거나, 최근 10분 노출이 기준을 넘으면 빨강. 그 아래 단계면 노랑.
// 처리 안 한 조치는 오른쪽 대기열에서 다루므로 칸 색에 넣지 않는다(쌓이면 모든 칸이 빨개져 아무것도 못 알아봄)
function risk(r: LiveRow): { level: Risk; why: string } {
  const anger = r.state === "in_call" ? r.anger_now ?? 0 : 0;
  if (r.abuse_ms_10m >= EXPOSURE_10M_MS) return { level: "critical", why: `10분 노출 ${sec(r.abuse_ms_10m)}` };
  if (anger >= 0.7) return { level: "critical", why: "고객 화남" };
  if (anger >= 0.4) return { level: "warning", why: "고객 주의" };
  if (r.abuse_ms_10m >= EXPOSURE_10M_MS * 0.5) return { level: "warning", why: `10분 노출 ${sec(r.abuse_ms_10m)}` };
  return { level: "none", why: "" };
}

export default function AdminPage() {
  const now = useNow();
  const [live, setLive] = useState<LiveRow[]>([]);
  const [prot, setProt] = useState<ProtectionRow[]>([]);
  const [queue, setQueue] = useState<"todo" | "all">("todo");
  const [lastAlert, setLastAlert] = useState<{ a: Alert; latencyMs: number } | null>(null);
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
    reload();
    const t = window.setInterval(reload, 2000);
    return () => window.clearInterval(t);
  }, [reload]);

  useEffect(
    () =>
      subscribeAlerts((a) => {
        setLastAlert({ a, latencyMs: Date.now() - new Date(a.event_time).getTime() });   // 이벤트 시각 → 화면 도착(같은 PC 시계 기준)
        notifications.show({
          color: a.rule === "threat" ? "red" : "orange",
          title: `${names.current.get(a.agent_id) ?? a.agent_id}: ${KIND_LABEL[a.kind] ?? a.kind}`,
          message: `${RULE_LABEL[a.rule] ?? a.rule}${a.evidence_ms ? ` (노출 ${sec(a.evidence_ms)})` : ""}, ${kst(a.event_time)}`,
          autoClose: a.rule === "threat" ? false : 8000,
        });
        reload();
      }),
    [reload],
  );

  const act = async (id: string, s: "acknowledged" | "done") => {
    try {
      await api.setStatus(id, s);
    } catch (e) {
      notifications.show({ color: "red", title: "상태를 바꾸지 못했습니다", message: `${e}. 다른 관리자가 먼저 처리했을 수 있습니다. 목록을 새로 읽었습니다.` });
    }
    reload();
  };

  const inCall = live.filter((r) => r.state === "in_call").length;
  const openTotal = live.reduce((s, r) => s + r.open_actions, 0);   // 목록(최근 50건)이 아니라 상담원별 전체 대기 건수의 합
  const atRisk = live.filter((r) => risk(r).level === "critical").length;
  const shown = queue === "todo" ? prot.filter((p) => p.status !== "done") : prot;
  const teams = useMemo(() => {
    const m = new Map<string, LiveRow[]>();
    for (const r of [...live].sort((a, b) => a.agent_id.localeCompare(b.agent_id))) m.set(r.team, [...(m.get(r.team) ?? []), r]);
    return [...m.entries()];
  }, [live]);

  return (
    <div style={{ display: "grid", gap: 12 }}>
      {loadErr && <div className="panel" style={{ padding: "8px 12px", color: "var(--c-critical)", fontSize: 13 }}>현황을 불러오지 못했습니다. 백엔드(8000)와 DB가 켜져 있는지 확인하세요. ({loadErr})</div>}

      {/* 상태 한 줄 */}
      <div className="statusbar num" role="status" aria-live="polite">
        <div>통화 중<b>{inCall} <small style={{ fontSize: 13, fontWeight: 400, color: "var(--c-ink-2)" }}>/ {live.length}명</small></b></div>
        <div>변환 중<b>{live.filter((r) => r.state === "in_call" && r.conversion_on).length}명</b></div>
        <div className={atRisk ? "alert" : undefined}>위험 표시<b>{atRisk}명</b></div>
        <div className={openTotal ? "alert" : undefined}>처리할 조치<b>{openTotal}건</b></div>
        <div>오늘 폭언 노출 합계<b>{Math.round(live.reduce((s, r) => s + (r.abuse_ms_today ?? 0), 0) / 60000)}분</b></div>
        <div style={{ marginLeft: "auto", alignSelf: "center", fontSize: 12 }}>
          2초마다 갱신{lastAlert && <>, 마지막 알림은 {(lastAlert.latencyMs / 1000).toFixed(1)}초 만에 도착</>}
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 430px", gap: 12, alignItems: "start" }} className="admin-grid">
        {/* 좌석 배치도 */}
        <section className="panel" aria-label="좌석 배치도">
          <div className="panel-head">
            좌석 배치도
            <span style={{ display: "flex", gap: 14, fontWeight: 400, fontSize: 12, color: "var(--c-ink-2)" }}>
              <Legend swatch={{ background: "#eaf6ec", border: "1px solid #b9dcbf" }} label="통화 중" />
              <Legend swatch={{ background: "#fff", border: "1px solid var(--c-line)" }} label="대기" />
              <Legend swatch={{ background: "#fff", outline: `2px solid ${STATUS.critical}`, outlineOffset: -1 }} label="위험" />
              <Legend swatch={{ background: "#fff", outline: `2px solid ${STATUS.warning}`, outlineOffset: -1 }} label="주의" />
            </span>
          </div>
          <div style={{ padding: 12, display: "grid", gap: 14 }}>
            {teams.length === 0 && <Text size="sm" c="dimmed">등록된 상담원이 없습니다. 가짜 데이터를 넣으려면 data-platform/README.md를 보세요.</Text>}
            {teams.map(([team, rows]) => (
              <div key={team}>
                <div style={{ fontSize: 13, fontWeight: 700, marginBottom: 6 }}>
                  {team} <span className="num" style={{ fontWeight: 400, color: "var(--c-ink-2)" }}>통화 {rows.filter((r) => r.state === "in_call").length}/{rows.length}</span>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: 6 }}>
                  {rows.map((r) => <Seat key={r.agent_id} r={r} now={now} />)}
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* 조치 대기열 */}
        <section className="panel" aria-label="보호 조치" style={{ display: "flex", flexDirection: "column", maxHeight: "calc(100vh - 160px)" }}>
          <div className="panel-head">
            보호 조치
            <SegmentedControl size="xs" value={queue} onChange={(v) => setQueue(v as "todo" | "all")}
              data={[{ value: "todo", label: "처리할 것" }, { value: "all", label: "최근 50건" }]} aria-label="보호 조치 목록 범위" />
          </div>
          <div style={{ overflowY: "auto", overscrollBehavior: "contain" }}>
            {shown.length === 0 ? (
              <Text size="sm" c="dimmed" ta="center" py="xl">처리할 조치가 없습니다.</Text>
            ) : (
              <table className="qtable">
                <thead>
                  <tr><th>시각</th><th>상담원</th><th>내용</th><th style={{ textAlign: "right" }}>처리</th></tr>
                </thead>
                <tbody>
                  {shown.slice(0, 50).map((p) => (
                    <tr key={p.action_id} data-rule={p.rule} data-status={p.status}>
                      <td className="num" style={{ whiteSpace: "nowrap" }}>{kst(p.created_at)}</td>
                      <td style={{ whiteSpace: "nowrap" }}><b>{p.display_name}</b><br /><span style={{ color: "var(--c-ink-2)", fontSize: 11.5 }}>{p.team}</span></td>
                      <td>
                        {RULE_LABEL[p.rule] ?? p.rule}{p.evidence_ms ? <span className="num"> {sec(p.evidence_ms)}</span> : null}
                        <br /><span style={{ color: "var(--c-ink-2)" }}>{KIND_LABEL[p.kind] ?? p.kind}</span>
                        {p.retention_hold && p.kind !== "preserve_recording" && <span style={{ color: "var(--c-critical)" }}>, 녹음 보존</span>}
                      </td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                        {p.status === "open" && <Button size="compact-xs" variant="default" onClick={() => act(p.action_id, "acknowledged")}>확인</Button>}{" "}
                        {p.status !== "done" ? <Button size="compact-xs" onClick={() => act(p.action_id, "done")}>완료</Button>
                          : <span style={{ fontSize: 12 }}>완료됨</span>}
                        {p.status === "acknowledged" && <div style={{ fontSize: 11, color: "var(--c-ink-2)", marginTop: 2 }}>확인함</div>}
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
    <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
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
      <div style={{ display: "flex", alignItems: "center", gap: 5, marginTop: 3, color: "var(--c-ink-2)" }}>
        {inCall ? <><span className="dot" style={{ background: level.color, width: 7, height: 7 }} aria-hidden="true" />고객 {level.label}</> : <span>통화 없음</span>}
        {inCall && r.conversion_on && <span style={{ color: "var(--c-convert)", fontWeight: 700, marginLeft: "auto" }}>변환</span>}
      </div>
      <div className="num" style={{ marginTop: 3, color: k.level === "critical" ? "var(--c-critical)" : k.level === "warning" ? "#9a6a00" : "var(--c-ink-2)", fontWeight: k.level === "none" ? 400 : 700 }}>
        {k.why || (r.open_actions > 0 ? `미처리 조치 ${r.open_actions}건` : `10분 노출 ${sec(r.abuse_ms_10m)}`)}
      </div>
    </div>
  );
}
