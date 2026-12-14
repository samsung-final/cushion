import { Badge, Box, Button, Grid, Group, Paper, Progress, ScrollArea, SegmentedControl, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert, angerLevel, api, elapsed, EXPOSURE_10M_MS, KIND_LABEL, kst, LiveRow, min, ProtectionRow, RULE_LABEL, sec, STATE_LABEL, STATUS,
  subscribeAlerts,
} from "../api";
import { useNow } from "../hooks/useNow";

// 관리자(슈퍼바이저) 상황판.
// 콜센터 관리자는 벽 화면·두 번째 모니터에 띄워 두고 "누가 지금 힘든가"와 "처리할 조치"만 본다.
//   위: 핵심 숫자 4개 · 왼쪽: 팀별 좌석판(상담원 카드) · 오른쪽: 조치 대기열(도착 즉시, 확인·완료 버튼)
// 하루·주간 추이 분석은 Grafana(분석 화면)에서 본다.

type Severity = "critical" | "warning" | "normal";

function severity(r: LiveRow): Severity {
  const inCall = r.state === "in_call";
  if (r.open_actions > 0 || (inCall && (r.anger_now ?? 0) >= 0.7) || r.abuse_ms_10m >= EXPOSURE_10M_MS) return "critical";
  if ((inCall && (r.anger_now ?? 0) >= 0.4) || r.abuse_ms_10m >= EXPOSURE_10M_MS * 0.5) return "warning";
  return "normal";
}
const SEV_COLOR: Record<Severity, string> = { critical: STATUS.critical, warning: STATUS.warning, normal: "transparent" };

export default function AdminPage() {
  const now = useNow();
  const [live, setLive] = useState<LiveRow[]>([]);
  const [prot, setProt] = useState<ProtectionRow[]>([]);
  const [queue, setQueue] = useState<"open" | "all">("open");
  const [lastAlert, setLastAlert] = useState<{ a: Alert; latencyMs: number } | null>(null);
  const names = useRef(new Map<string, string>());   // 알림에 이름을 붙이려고. 알림 연결을 2초마다 다시 맺지 않게 ref로 둠

  const reload = useCallback(async () => {
    const [l, p] = await Promise.all([api.live(), api.protection()]);
    setLive(l);
    setProt(p);
    names.current = new Map(l.map((r) => [r.agent_id, r.display_name]));
  }, []);

  useEffect(() => {
    reload().catch(() => undefined);
    const t = window.setInterval(() => reload().catch(() => undefined), 2000);
    return () => window.clearInterval(t);
  }, [reload]);

  useEffect(
    () =>
      subscribeAlerts((a) => {
        setLastAlert({ a, latencyMs: Date.now() - new Date(a.event_time).getTime() });   // 이벤트 시각 → 화면 도착(같은 PC 시계 기준)
        const who = names.current.get(a.agent_id) ?? a.agent_id;
        notifications.show({
          color: a.rule === "threat" ? "red" : "orange",
          title: `⚠ ${who} · ${KIND_LABEL[a.kind] ?? a.kind}`,
          message: `${RULE_LABEL[a.rule] ?? a.rule}${a.evidence_ms ? ` (노출 ${sec(a.evidence_ms)})` : ""} · ${kst(a.event_time)}`,
          autoClose: a.rule === "threat" ? false : 8000,
        });
        reload().catch(() => undefined);
      }),
    [reload],
  );

  const act = async (id: string, s: "acknowledged" | "done") => {
    try {
      await api.setStatus(id, s);
    } catch (e) {
      notifications.show({ color: "red", title: "상태를 바꾸지 못했습니다", message: String(e) });
    }
    reload().catch(() => undefined);
  };

  const inCall = live.filter((r) => r.state === "in_call");
  const openTotal = live.reduce((s, r) => s + r.open_actions, 0);   // 목록(최근 50건)이 아니라 상담원별 전체 대기 건수의 합
  const shown = queue === "open" ? prot.filter((p) => p.status !== "done") : prot;
  const teams = useMemo(() => {
    const m = new Map<string, LiveRow[]>();
    for (const r of [...live].sort((a, b) => a.agent_id.localeCompare(b.agent_id))) m.set(r.team, [...(m.get(r.team) ?? []), r]);
    return [...m.entries()];
  }, [live]);

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={3}>관리자 상황판</Title>
        <Text size="xs" c="dimmed">
          2초마다 갱신 · 알림은 도착 즉시{lastAlert ? ` (마지막 알림 ${(lastAlert.latencyMs / 1000).toFixed(1)}초 만에 도착)` : ""}
        </Text>
      </Group>

      <SimpleGrid cols={{ base: 2, md: 4 }}>
        <Kpi label="통화 중" value={`${inCall.length}`} unit={`/ ${live.length}명`} />
        <Kpi label="변환 중" value={`${inCall.filter((r) => r.conversion_on).length}`} unit="명" />
        <Kpi label="처리 대기 조치" value={`${openTotal}`} unit="건" alert={openTotal > 0} />
        <Kpi label="오늘 폭언 노출(전체)" value={`${Math.round(live.reduce((s, r) => s + (r.abuse_ms_today ?? 0), 0) / 60000)}`} unit="분" />
      </SimpleGrid>

      <Grid gutter="md">
        {/* 좌석판 */}
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Stack gap="md">
            {teams.map(([team, rows]) => (
              <div key={team}>
                <Group gap="xs" mb={6}>
                  <Text fw={700}>{team}</Text>
                  <Text size="xs" c="dimmed">통화 중 {rows.filter((r) => r.state === "in_call").length} / {rows.length}</Text>
                </Group>
                <SimpleGrid cols={{ base: 1, sm: 2, md: 4 }} spacing="sm">
                  {rows.map((r) => <SeatCard key={r.agent_id} r={r} now={now} />)}
                </SimpleGrid>
              </div>
            ))}
          </Stack>
        </Grid.Col>

        {/* 조치 대기열 */}
        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Paper withBorder radius="md" p="sm">
            <Group justify="space-between" mb="xs">
              <Text fw={700}>보호 조치</Text>
              <SegmentedControl size="xs" value={queue} onChange={(v) => setQueue(v as "open" | "all")}
                data={[{ value: "open", label: "처리할 것" }, { value: "all", label: "전체" }]} />
            </Group>
            <ScrollArea.Autosize mah="calc(100vh - 300px)">
              <Stack gap="xs">
                {shown.length === 0 && <Text size="sm" c="dimmed" ta="center" py="lg">처리할 조치가 없습니다</Text>}
                {shown.slice(0, 40).map((p) => <ActionItem key={p.action_id} p={p} onAct={act} />)}
              </Stack>
            </ScrollArea.Autosize>
          </Paper>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}

function Kpi({ label, value, unit, alert }: { label: string; value: string; unit: string; alert?: boolean }) {
  return (
    <Paper withBorder radius="md" p="sm" style={alert ? { borderColor: STATUS.critical } : undefined}>
      <Text size="xs" c="dimmed">{label}</Text>
      <Group gap={4} align="baseline">
        <Text fz={30} fw={700} c={alert ? STATUS.critical : undefined}>{alert ? "⚠ " : ""}{value}</Text>
        <Text size="sm" c="dimmed">{unit}</Text>
      </Group>
    </Paper>
  );
}

// 상담원 카드: 왼쪽 띠 색 = 위험도(조치 대기·화남·10분 노출 초과는 빨강, 주의는 노랑). 색만으로 알리지 않게 글자도 같이 씀
function SeatCard({ r, now }: { r: LiveRow; now: number }) {
  const sev = severity(r);
  const inCall = r.state === "in_call";
  const level = angerLevel(inCall ? r.anger_now : null);
  const ratio = r.abuse_ms_10m / EXPOSURE_10M_MS;
  return (
    <Paper withBorder radius="md" p="xs" style={{ borderLeft: `5px solid ${SEV_COLOR[sev]}`, opacity: inCall || sev !== "normal" ? 1 : 0.7 }}>
      <Group justify="space-between" wrap="nowrap" gap={4}>
        <Text fw={700} size="sm" truncate>{r.display_name}</Text>
        <Text ff="monospace" size="sm" c={inCall ? undefined : "dimmed"}>{inCall ? elapsed(r.call_started_at, now) : STATE_LABEL[r.state] ?? r.state}</Text>
      </Group>
      <Group gap={6} mt={4}>
        <Box w={8} h={8} style={{ borderRadius: 4, background: level.color }} />
        <Text size="xs">{inCall ? `고객 ${level.label}` : "통화 없음"}</Text>
        {r.conversion_on && <Badge size="xs" color="violet" variant="light">변환</Badge>}
        {r.open_actions > 0 && <Badge size="xs" color="red">⚠ 조치 {r.open_actions}</Badge>}
      </Group>
      <Group justify="space-between" mt={6}>
        <Text size="10px" c="dimmed">10분 노출</Text>
        <Text size="10px" fw={ratio >= 1 ? 700 : 400}>{sec(r.abuse_ms_10m)}</Text>
      </Group>
      <Progress size={4} value={Math.min(100, ratio * 100)} color={ratio >= 1 ? STATUS.critical : ratio >= 0.5 ? STATUS.warning : STATUS.good} />
      <Text size="10px" c="dimmed" mt={4}>오늘 {r.calls_today}건 · 노출 {min(r.abuse_ms_today)}</Text>
    </Paper>
  );
}

function ActionItem({ p, onAct }: { p: ProtectionRow; onAct: (id: string, s: "acknowledged" | "done") => void }) {
  const threat = p.rule === "threat";
  const color = p.status === "done" ? STATUS.idle : threat ? STATUS.critical : STATUS.serious;
  return (
    <Paper withBorder radius="sm" p="xs" style={{ borderLeft: `4px solid ${color}`, opacity: p.status === "done" ? 0.6 : 1 }}>
      <Group justify="space-between" wrap="nowrap">
        <Text size="sm" fw={700}>{p.display_name} <Text span size="xs" c="dimmed" fw={400}>{p.team}</Text></Text>
        <Text size="xs" c="dimmed">{kst(p.created_at)}</Text>
      </Group>
      <Text size="sm">
        {threat ? "⚠ " : ""}{RULE_LABEL[p.rule] ?? p.rule} → {KIND_LABEL[p.kind] ?? p.kind}{p.evidence_ms ? ` (노출 ${sec(p.evidence_ms)})` : ""}
      </Text>
      {p.retention_hold && <Text size="xs" c="red">녹음 보존{p.recording_ref ? ` · ${p.recording_ref}` : ""}</Text>}
      <Group justify="space-between" mt={4}>
        <Badge size="sm" variant="light" color={p.status === "open" ? "red" : p.status === "acknowledged" ? "yellow" : "gray"}>
          {{ open: "대기", acknowledged: "확인함", done: "완료" }[p.status]}
        </Badge>
        <Group gap={4}>
          {p.status === "open" && <Button size="compact-xs" variant="light" onClick={() => onAct(p.action_id, "acknowledged")}>확인</Button>}
          {p.status !== "done" && <Button size="compact-xs" variant="light" color="teal" onClick={() => onAct(p.action_id, "done")}>완료</Button>}
        </Group>
      </Group>
    </Paper>
  );
}
