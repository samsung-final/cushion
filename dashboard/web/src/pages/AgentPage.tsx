import {
  Accordion, Alert as MAlert, Box, Button, Group, Menu, Progress, SegmentedControl, Select, Slider, Text,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useEffect, useRef, useState } from "react";
import {
  Alert, angerLevel, api, elapsed, EXPOSURE_10M_MS, EXPOSURE_DAY_MS, KIND_LABEL, Me, min, RULE_LABEL, sec, STATE_LABEL, STATUS,
  subscribeAlerts, VOICES,
} from "../api";
import { useNow } from "../hooks/useNow";

// 상담원 화면.
// 상담원은 하루 종일 기존 상담 프로그램(CRM)을 보며 일하므로, 쿠션은 화면 오른쪽에 붙는 좁은 패널로 둔다.
// 통화 중에 보는 화면이라 숫자보다 상태(말·색·표시)를 먼저 보이고, 손이 가는 버튼은 신고·변환 두 개만 크게 둔다.
// 알림은 통화를 끊는 팝업 대신 패널 위쪽 띠로 보이고, 상담원이 닫을 때까지 남는다.

type Mode = "auto" | "always" | "off";
type Form = { conversion_enabled: boolean; auto_mode: boolean; strength: number; voice_id: string };
const toMode = (f: Form): Mode => (!f.conversion_enabled ? "off" : f.auto_mode ? "auto" : "always");
const REASONS = [
  { value: "abuse", label: "폭언·욕설" },
  { value: "threat", label: "협박" },
  { value: "sexual", label: "성희롱" },
  { value: "other", label: "기타" },
];

export default function AgentPage() {
  const now = useNow();
  const [agents, setAgents] = useState<{ value: string; label: string }[]>([]);
  const [agentId, setAgentId] = useState<string>(localStorage.getItem("cushion.agent") ?? "agent-001");
  const [me, setMe] = useState<Me | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const loadedFor = useRef<string | null>(null);

  useEffect(() => {
    api.agents().then((a) => setAgents(a.map((x) => ({ value: x.agent_id, label: `${x.display_name} (${x.agent_id})` }))));
  }, []);

  useEffect(() => {
    localStorage.setItem("cushion.agent", agentId);
    loadedFor.current = null;
    setForm(null);
    setAlerts([]);
    let stop = false;
    const tick = async () => {
      try {
        const m = await api.me(agentId);
        if (stop) return;
        setMe(m);
        setErr(null);
        if (loadedFor.current !== agentId) {      // 설정은 처음 한 번만 DB 값으로 채움(바꾸는 중에 덮어쓰지 않게)
          loadedFor.current = agentId;
          setForm({ conversion_enabled: m.conversion_enabled ?? true, auto_mode: m.auto_mode ?? true, strength: m.strength ?? 0.8, voice_id: m.voice_id ?? "choi" });
        }
      } catch (e) {
        if (!stop) setErr(String(e));
      }
    };
    tick();
    const t = window.setInterval(tick, 1000);
    return () => {
      stop = true;
      window.clearInterval(t);
    };
  }, [agentId]);

  useEffect(() => subscribeAlerts((a) => setAlerts((xs) => [a, ...xs.filter((x) => x.action_id !== a.action_id)].slice(0, 3)), agentId), [agentId]);

  const save = async (next: Form) => {
    setForm(next);
    try {
      await api.control(agentId, next);
    } catch (e) {
      notifications.show({ color: "red", title: "설정을 보내지 못했습니다", message: String(e) });
    }
  };
  const send = async (fn: () => Promise<unknown>, ok: { title: string; message: string; color?: string }) => {
    try {
      await fn();
      notifications.show(ok);
    } catch (e) {
      notifications.show({ color: "red", title: "보내지 못했습니다", message: String(e) });
    }
  };

  const inCall = me?.state === "in_call" && !!me.call_id;
  const anger = inCall ? me!.anger_now : null;
  const level = angerLevel(anger);
  const exp10 = me?.abuse_ms_10m ?? 0;
  const expDay = me?.abuse_ms_today ?? 0;
  const stateColor = inCall ? STATUS.good : me?.state === "resting" ? STATUS.warning : STATUS.idle;

  const stateLabel = STATE_LABEL[me?.state ?? "idle"] ?? me?.state;

  return (
    <div style={{ display: "flex", gap: 12, height: "calc(100vh - 68px)" }}>
      {/* 기존 상담 프로그램 자리(쿠션이 만드는 화면이 아님) */}
      <Box className="panel" visibleFrom="md" style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", borderStyle: "dashed", background: "transparent" }}>
        <Text c="dimmed" size="sm" ta="center" maw={360}>
          회사가 쓰던 상담 프로그램(CRM)이 이 자리에 그대로 열립니다.<br />쿠션은 오른쪽 패널만 더합니다.
        </Text>
      </Box>

      {/* 쿠션 패널 */}
      <aside className="panel" style={{ width: 360, flex: "none", display: "flex", flexDirection: "column", overflow: "hidden" }} aria-label="쿠션 패널">
        {/* 머리: 상태와 통화 시간. 통화 중에 가장 먼저 보는 줄 */}
        <div style={{ background: "var(--c-bar)", color: "#fff", padding: "10px 14px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 12, color: "#c8d2dc", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{me?.display_name ?? agentId}</div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: 15 }}>
              <span className="dot" style={{ background: stateColor }} aria-hidden="true" />{stateLabel}
            </div>
          </div>
          <div className="num" style={{ fontSize: 26, fontWeight: 700, color: inCall ? "#fff" : "#7d8a97" }} aria-label="통화 시간">
            {inCall ? elapsed(me!.call_started_at, now) : "00:00"}
          </div>
        </div>

        <div style={{ flex: 1, minHeight: 0, overflowY: "auto", overscrollBehavior: "contain" }}>
          {err && <MAlert color="red" variant="light" radius={0}>화면 정보를 불러오지 못했습니다. 백엔드(8000)가 켜져 있는지 확인하세요. ({err})</MAlert>}

          {/* 알림 띠: 통화를 끊지 않고 위에 남는다 */}
          <div aria-live="polite">
            {alerts.map((a) => (
              <MAlert key={a.action_id} color={a.rule === "threat" ? "red" : "orange"} variant={a.rule === "threat" ? "filled" : "light"} radius={0}
                styles={{ root: { borderBottom: "1px solid var(--c-line)" } }}
                title={KIND_LABEL[a.kind] ?? a.kind} withCloseButton closeButtonLabel="알림 닫기"
                onClose={() => setAlerts((xs) => xs.filter((x) => x.action_id !== a.action_id))}>
                {a.rule === "threat"
                  ? "협박으로 보이는 말이 감지됐습니다. 관리자에게 알렸고 이 통화 녹음은 보존됩니다. 필요하면 경고 후 통화를 종료하세요."
                  : `${RULE_LABEL[a.rule] ?? a.rule}${a.evidence_ms ? ` ${sec(a.evidence_ms)}` : ""} 기준을 넘었습니다. 이번 통화가 끝나면 쉬어 주세요.`}
              </MAlert>
            ))}
          </div>

          {/* 지금 통화 */}
          <div className="panel-head" style={{ borderTop: 0 }}>지금 통화</div>
          <dl className="rows">
            <dt>듣는 소리</dt>
            <dd>
              {!inCall ? <span style={{ color: "var(--c-ink-2)" }}>통화 없음</span>
                : me?.conversion_on ? <b style={{ color: "var(--c-convert)" }}>차분한 목소리로 바꿔 듣는 중</b>
                : "고객 원래 목소리"}
            </dd>
            <dt>고객 감정</dt>
            <dd>
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <span className="dot" style={{ background: level.color }} aria-hidden="true" /><b>{level.label}</b>
                {inCall && <span style={{ color: "var(--c-ink-2)", fontSize: 12 }}>{me?.baseline_ready ? "평소 목소리와 비교" : "통화 초반 기준"}</span>}
              </div>
              <Progress mt={6} size={5} radius={0} value={(anger ?? 0) * 100} color={level.color} aria-label="분노 정도" />
            </dd>
          </dl>

          {/* 조작 */}
          <div style={{ padding: 12, display: "grid", gap: 10, borderBottom: "1px solid var(--c-line)" }}>
            {form && (
              <div>
                <Text size="xs" c="dimmed" mb={4} id="mode-label">목소리 변환</Text>
                <SegmentedControl fullWidth size="sm" value={toMode(form)} aria-labelledby="mode-label"
                  onChange={(v) => save({ ...form, conversion_enabled: v !== "off", auto_mode: v === "auto" })}
                  data={[{ value: "auto", label: "화날 때만" }, { value: "always", label: "항상" }, { value: "off", label: "끄기" }]} />
              </div>
            )}
            <Menu position="bottom" width="target" withinPortal>
              <Menu.Target>
                <Button color="red" size="md" fullWidth disabled={!inCall}>신고하기</Button>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Label>사유를 고르면 관리자에게 바로 전달됩니다</Menu.Label>
                {REASONS.map((r) => (
                  <Menu.Item key={r.value} onClick={() => send(() => api.report(agentId, { call_id: me!.call_id!, reason: r.value }),
                    { color: "red", title: `신고했습니다: ${r.label}`, message: "관리자에게 전달했습니다. 통화가 끝나면 쉬어 주세요." })}>{r.label}</Menu.Item>
                ))}
              </Menu.Dropdown>
            </Menu>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <span style={{ color: "var(--c-ink-2)" }}>처리가 이상했나요?</span>
              <span style={{ display: "flex", gap: 4 }}>
                <Button variant="subtle" size="compact-xs" disabled={!inCall} onClick={() => send(() => api.feedback(agentId, { call_id: me!.call_id!, target: "conversion" }),
                  { title: "변환 오류로 기록했습니다", message: "모델을 고칠 때 씁니다." })}>변환 오류</Button>
                <Button variant="subtle" size="compact-xs" disabled={!inCall} onClick={() => send(() => api.feedback(agentId, { call_id: me!.call_id!, target: "mute" }),
                  { title: "묵음 오류로 기록했습니다", message: "모델을 고칠 때 씁니다." })}>묵음 오류</Button>
              </span>
            </div>
          </div>

          {/* 오늘 */}
          <div className="panel-head">오늘 <small className="num">통화 {me?.calls_today ?? 0}건, 신고 {me?.reports_today ?? 0}건</small></div>
          <div style={{ padding: "4px 12px 12px" }}>
            <Meter label="최근 10분 폭언 노출" value={exp10} limit={EXPOSURE_10M_MS} text={`${sec(exp10)} / ${sec(EXPOSURE_10M_MS)}`} hint="기준을 넘으면 휴식을 권고합니다" />
            <Meter label="오늘 폭언 노출" value={expDay} limit={EXPOSURE_DAY_MS} text={`${min(expDay)} / ${min(EXPOSURE_DAY_MS)}`} hint="기준을 넘으면 업무 전환을 권고합니다" />
          </div>

          {/* 세부 설정 */}
          {form && (
            <Accordion radius={0} styles={{ item: { borderTop: "1px solid var(--c-line)", borderBottom: 0 } }}>
              <Accordion.Item value="detail">
                <Accordion.Control><Text size="sm" fw={600}>변환 세부 설정</Text></Accordion.Control>
                <Accordion.Panel>
                  <Text size="xs" c="dimmed" id="strength-label">세기 <span className="num">{Math.round(form.strength * 100)}%</span></Text>
                  <Slider min={0} max={1} step={0.1} value={form.strength} disabled={!form.conversion_enabled} label={(v) => `${Math.round(v * 100)}%`}
                    aria-labelledby="strength-label" onChange={(v) => setForm({ ...form, strength: v })} onChangeEnd={(v) => save({ ...form, strength: v })} mb="sm" />
                  <Select size="xs" label="차분한 목소리" data={VOICES} value={form.voice_id} disabled={!form.conversion_enabled}
                    onChange={(v) => v && save({ ...form, voice_id: v })} allowDeselect={false} />
                </Accordion.Panel>
              </Accordion.Item>
            </Accordion>
          )}
        </div>

        {/* 시연용: 실제로는 로그인한 상담원으로 고정 */}
        <div style={{ borderTop: "1px solid var(--c-line)", padding: "6px 12px", background: "var(--c-head)" }}>
          <Select size="xs" data={agents} value={agentId} onChange={(v) => v && setAgentId(v)} searchable allowDeselect={false}
            label="시연용 상담원 바꾸기" styles={{ label: { fontSize: 11, color: "var(--c-ink-2)" } }} />
        </div>
      </aside>
    </div>
  );
}

// 기준 대비 진행 막대: 기준의 70%부터 주의색, 넘으면 위험색(색과 글자를 같이 보임)
function Meter({ label, value, limit, text, hint }: { label: string; value: number; limit: number; text: string; hint: string }) {
  const r = value / limit;
  const color = r >= 1 ? STATUS.critical : r >= 0.7 ? STATUS.warning : STATUS.good;
  return (
    <Box mt="sm">
      <Group justify="space-between">
        <Text size="xs">{label}</Text>
        <Text size="xs" className="num" fw={r >= 1 ? 700 : 400} c={r >= 1 ? "red.8" : undefined}>{r >= 1 ? "기준 초과 " : ""}{text}</Text>
      </Group>
      <Progress size={5} radius={0} mt={4} value={Math.min(100, r * 100)} color={color} aria-label={label} />
      <Text size="11px" c="dimmed" mt={2}>{hint}</Text>
    </Box>
  );
}
