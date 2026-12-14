import {
  Accordion, Alert as MAlert, Badge, Box, Button, Divider, Group, Menu, Paper, Progress, SegmentedControl, Select, SimpleGrid, Skeleton,
  Slider, Stack, Text,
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

  return (
    <Group align="stretch" wrap="nowrap" gap="md" h="calc(100vh - 88px)">
      {/* 기존 상담 프로그램 자리(쿠션이 만드는 화면이 아님) */}
      <Paper withBorder radius="md" p="lg" style={{ flex: 1, borderStyle: "dashed", background: "var(--mantine-color-gray-0)" }} visibleFrom="md">
        <Text c="dimmed" fw={600}>기존 상담 프로그램(CRM) 화면 자리</Text>
        <Text c="dimmed" size="sm" mb="lg">고객 정보·상담 이력·메모는 회사가 쓰던 프로그램을 그대로 씁니다. 쿠션은 오른쪽 패널만 더합니다.</Text>
        <Stack gap="sm">
          {[70, 90, 55, 80, 40, 85, 60].map((w, i) => <Skeleton key={i} h={14} w={`${w}%`} animate={false} />)}
        </Stack>
      </Paper>

      {/* 쿠션 패널 */}
      <Paper withBorder radius="md" w={380} miw={340} p={0} style={{ display: "flex", flexDirection: "column", overflow: "hidden" }}>
        {/* 머리: 상태와 통화 시간 */}
        <Box px="md" py="sm" style={{ borderBottom: "1px solid var(--mantine-color-gray-3)" }}>
          <Group justify="space-between" wrap="nowrap">
            <div>
              <Text size="xs" c="dimmed">쿠션 · {me?.display_name ?? agentId}</Text>
              <Group gap={6} mt={2}>
                <Box w={10} h={10} style={{ borderRadius: 5, background: stateColor }} />
                <Text fw={700}>{STATE_LABEL[me?.state ?? "idle"] ?? me?.state}</Text>
              </Group>
            </div>
            <Text ff="monospace" fz={28} fw={700} c={inCall ? undefined : "dimmed"}>{inCall ? elapsed(me!.call_started_at, now) : "--:--"}</Text>
          </Group>
        </Box>

        {/* 가운데만 스크롤: 내용이 길어도 띠·버튼이 눌려 찌그러지지 않게 Stack을 스크롤 상자 안에 둔다 */}
        <Box style={{ flex: 1, minHeight: 0, overflowY: "auto" }}>
        <Stack gap="sm" p="md">
          {err && <MAlert color="red" variant="light">불러오지 못했습니다: {err}</MAlert>}

          {/* 알림 띠: 통화를 끊지 않고 위에 남는다 */}
          {alerts.map((a) => (
            <MAlert key={a.action_id} color={a.rule === "threat" ? "red" : "yellow"} variant="filled" radius="md"
              title={`⚠ ${KIND_LABEL[a.kind] ?? a.kind}`} withCloseButton onClose={() => setAlerts((xs) => xs.filter((x) => x.action_id !== a.action_id))}>
              {a.rule === "threat"
                ? "협박으로 보이는 말이 감지됐습니다. 관리자에게 알렸고 이 통화 녹음은 보존됩니다. 필요하면 경고 후 통화를 종료하세요."
                : `${RULE_LABEL[a.rule] ?? a.rule}${a.evidence_ms ? ` ${sec(a.evidence_ms)}` : ""} 기준을 넘었습니다. 이번 통화가 끝나면 쉬어 주세요.`}
            </MAlert>
          ))}

          {/* 지금 통화 보호 상태 */}
          <Paper withBorder radius="md" p="sm">
            <Text size="xs" c="dimmed">지금 듣는 목소리</Text>
            <Group justify="space-between" mt={4} wrap="nowrap">
              <Text fw={700} size="lg" c={me?.conversion_on ? "violet.7" : undefined}>
                {!inCall ? "통화 없음" : me?.conversion_on ? "차분한 목소리로 바꿔 듣는 중" : "고객 원래 목소리"}
              </Text>
              {me?.conversion_on && <Badge color="violet" variant="light">변환</Badge>}
            </Group>
            <Divider my="sm" />
            <Group justify="space-between">
              <Text size="xs" c="dimmed">고객 감정(원래 목소리 기준)</Text>
              <Group gap={6}>
                <Box w={10} h={10} style={{ borderRadius: 5, background: level.color }} />
                <Text fw={700} size="sm">{level.label}</Text>
              </Group>
            </Group>
            <Progress mt={6} size="sm" value={(anger ?? 0) * 100} color={level.color} />
            <Text size="xs" c="dimmed" mt={4}>{!inCall ? "" : me?.baseline_ready ? "이 고객의 평소 목소리와 비교 중" : "통화 초반이라 엄격한 기준으로 판단 중"}</Text>
          </Paper>

          {/* 변환 방식: 한 번에 고르는 세 칸 */}
          {form && (
            <div>
              <Text size="xs" c="dimmed" mb={4}>목소리 변환</Text>
              <SegmentedControl fullWidth value={toMode(form)}
                onChange={(v) => save({ ...form, conversion_enabled: v !== "off", auto_mode: v === "auto" })}
                data={[{ value: "auto", label: "화날 때만" }, { value: "always", label: "항상" }, { value: "off", label: "끄기" }]} />
              <Text size="xs" c="dimmed" mt={4}>꺼도 감정 판단과 노출 기록은 계속됩니다.</Text>
            </div>
          )}

          {/* 신고: 사유를 고르면 바로 보냄 */}
          <Menu position="bottom" width="target" withinPortal>
            <Menu.Target>
              <Button color="red" size="lg" fullWidth disabled={!inCall}>신고하기</Button>
            </Menu.Target>
            <Menu.Dropdown>
              <Menu.Label>사유를 고르면 바로 관리자에게 전달됩니다</Menu.Label>
              {REASONS.map((r) => (
                <Menu.Item key={r.value} onClick={() => send(() => api.report(agentId, { call_id: me!.call_id!, reason: r.value }),
                  { color: "red", title: `신고했습니다: ${r.label}`, message: "관리자에게 전달됐고, 통화가 끝나면 휴식이 권고됩니다." })}>{r.label}</Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
          <Group grow gap="xs">
            <Button variant="default" size="xs" disabled={!inCall} onClick={() => send(() => api.feedback(agentId, { call_id: me!.call_id!, target: "conversion" }),
              { title: "기록했습니다", message: "잘못 바뀐 구간으로 모델 개선에 씁니다." })}>변환이 이상해요</Button>
            <Button variant="default" size="xs" disabled={!inCall} onClick={() => send(() => api.feedback(agentId, { call_id: me!.call_id!, target: "mute" }),
              { title: "기록했습니다", message: "잘못 묵음된 구간으로 모델 개선에 씁니다." })}>묵음이 이상해요</Button>
          </Group>

          {/* 오늘 */}
          <Paper withBorder radius="md" p="sm">
            <Text size="xs" c="dimmed" mb={6}>오늘</Text>
            <SimpleGrid cols={3} spacing="xs">
              <div><Text size="xs" c="dimmed">통화</Text><Text fw={700}>{me?.calls_today ?? 0}건</Text></div>
              <div><Text size="xs" c="dimmed">폭언 노출</Text><Text fw={700}>{min(expDay)}</Text></div>
              <div><Text size="xs" c="dimmed">신고</Text><Text fw={700}>{me?.reports_today ?? 0}건</Text></div>
            </SimpleGrid>
            <Meter label="직전 10분 노출" value={exp10} limit={EXPOSURE_10M_MS} text={`${sec(exp10)} / ${sec(EXPOSURE_10M_MS)}`} hint="넘으면 휴식 권고" />
            <Meter label="오늘 노출" value={expDay} limit={EXPOSURE_DAY_MS} text={`${min(expDay)} / ${min(EXPOSURE_DAY_MS)}`} hint="넘으면 업무 전환 권고" />
          </Paper>

          {/* 세부 설정 */}
          {form && (
            <Accordion variant="contained" radius="md">
              <Accordion.Item value="detail">
                <Accordion.Control><Text size="sm">변환 세부 설정</Text></Accordion.Control>
                <Accordion.Panel>
                  <Text size="xs" c="dimmed">세기 {Math.round(form.strength * 100)}%</Text>
                  <Slider min={0} max={1} step={0.1} value={form.strength} disabled={!form.conversion_enabled} label={(v) => `${Math.round(v * 100)}%`}
                    onChange={(v) => setForm({ ...form, strength: v })} onChangeEnd={(v) => save({ ...form, strength: v })} mb="sm" />
                  <Select size="xs" label="차분한 목소리" data={VOICES} value={form.voice_id} disabled={!form.conversion_enabled}
                    onChange={(v) => v && save({ ...form, voice_id: v })} />
                </Accordion.Panel>
              </Accordion.Item>
            </Accordion>
          )}
        </Stack>
        </Box>

        {/* 시연용: 실제로는 로그인한 상담원으로 고정 */}
        <Box px="md" py="xs" style={{ borderTop: "1px solid var(--mantine-color-gray-3)" }}>
          <Select size="xs" data={agents} value={agentId} onChange={(v) => v && setAgentId(v)} searchable aria-label="시연용 상담원 바꾸기"
            leftSection={<Text size="10px" c="dimmed">시연</Text>} leftSectionWidth={36} />
        </Box>
      </Paper>
    </Group>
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
        <Text size="xs" fw={r >= 1 ? 700 : 400}>{r >= 1 ? "⚠ " : ""}{text}</Text>
      </Group>
      <Progress size="sm" mt={4} value={Math.min(100, r * 100)} color={color} />
      <Text size="10px" c="dimmed" mt={2}>{hint}</Text>
    </Box>
  );
}
