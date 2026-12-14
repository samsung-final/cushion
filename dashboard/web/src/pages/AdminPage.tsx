import { Badge, Button, Card, Group, Indicator, Progress, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useCallback, useEffect, useState } from "react";
import { Alert, api, KIND_LABEL, kst, LiveRow, ProtectionRow, RULE_LABEL, sec, subscribeAlerts } from "../api";

// 관리자 화면: 보호 조치 알림(WebSocket, 도착 즉시) + 실시간 현황(2초마다) + 조치 처리 버튼.
// 추이·하루 분석은 Grafana(분석 화면)에서 본다.
export default function AdminPage() {
  const [live, setLive] = useState<LiveRow[]>([]);
  const [prot, setProt] = useState<ProtectionRow[]>([]);
  const [lastAlert, setLastAlert] = useState<{ a: Alert; latencyMs: number } | null>(null);

  const reload = useCallback(async () => {
    const [l, p] = await Promise.all([api.live(), api.protection()]);
    setLive(l);
    setProt(p);
  }, []);

  useEffect(() => {
    reload().catch(() => undefined);
    const t = window.setInterval(() => reload().catch(() => undefined), 2000);
    return () => window.clearInterval(t);
  }, [reload]);

  useEffect(
    () =>
      subscribeAlerts((a) => {
        const latencyMs = Date.now() - new Date(a.event_time).getTime();   // 이벤트 시각 → 화면 도착(같은 PC 시계 기준)
        setLastAlert({ a, latencyMs });
        notifications.show({
          color: a.rule === "threat" ? "red" : "orange",
          title: `${a.agent_id} · ${KIND_LABEL[a.kind] ?? a.kind}`,
          message: `${RULE_LABEL[a.rule] ?? a.rule}${a.evidence_ms ? ` (노출 ${sec(a.evidence_ms)})` : ""} · ${kst(a.event_time)}`,
          autoClose: a.rule === "threat" ? false : 8000,
        });
        reload().catch(() => undefined);
      }),
    [reload],
  );

  const inCall = live.filter((r) => r.state === "in_call");
  const open = prot.filter((p) => p.status === "open");

  const act = async (id: string, s: "acknowledged" | "done") => {
    try {
      await api.setStatus(id, s);
    } catch (e) {
      notifications.show({ color: "red", title: "상태를 바꾸지 못했습니다", message: String(e) });
    }
    reload().catch(() => undefined);
  };

  return (
    <Stack>
      <Title order={3}>관리자 알림·현황</Title>
      <SimpleGrid cols={{ base: 2, sm: 4 }}>
        <Card withBorder><Text c="dimmed" size="sm">통화 중</Text><Text fw={700} size="xl">{inCall.length} / {live.length}명</Text></Card>
        <Card withBorder><Text c="dimmed" size="sm">변환 중</Text><Text fw={700} size="xl">{inCall.filter((r) => r.conversion_on).length}명</Text></Card>
        <Card withBorder><Text c="dimmed" size="sm">처리 안 한 조치</Text><Text fw={700} size="xl" c={open.length ? "red" : undefined}>{open.length}건</Text></Card>
        <Card withBorder>
          <Text c="dimmed" size="sm">마지막 알림 도착</Text>
          <Text fw={700} size="xl">{lastAlert ? `${(lastAlert.latencyMs / 1000).toFixed(1)}초` : "-"}</Text>
          <Text size="xs" c="dimmed">이벤트 시각 → 화면(목표 1초 이내)</Text>
        </Card>
      </SimpleGrid>

      <Card withBorder>
        <Title order={5} mb="sm">보호 조치</Title>
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr><Table.Th>시각</Table.Th><Table.Th>상담원</Table.Th><Table.Th>규칙</Table.Th><Table.Th>조치</Table.Th><Table.Th>근거</Table.Th><Table.Th>녹음</Table.Th><Table.Th>상태</Table.Th><Table.Th /></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {prot.slice(0, 20).map((p) => (
              <Table.Tr key={p.action_id}>
                <Table.Td>{kst(p.created_at)}</Table.Td>
                <Table.Td>{p.display_name} <Text span size="xs" c="dimmed">{p.team}</Text></Table.Td>
                <Table.Td><Badge color={p.rule === "threat" ? "red" : "gray"} variant="light">{RULE_LABEL[p.rule] ?? p.rule}</Badge></Table.Td>
                <Table.Td>{KIND_LABEL[p.kind] ?? p.kind}</Table.Td>
                <Table.Td>{p.evidence_ms ? sec(p.evidence_ms) : "-"}</Table.Td>
                <Table.Td>{p.retention_hold ? <Badge color="red" variant="outline">보존</Badge> : "-"}{p.recording_ref ? <Text size="xs" c="dimmed">{p.recording_ref}</Text> : null}</Table.Td>
                <Table.Td><Badge color={p.status === "open" ? "red" : p.status === "acknowledged" ? "yellow" : "teal"}>{{ open: "대기", acknowledged: "확인", done: "완료" }[p.status]}</Badge></Table.Td>
                <Table.Td>
                  <Group gap={4}>
                    {p.status === "open" && <Button size="xs" variant="light" onClick={() => act(p.action_id, "acknowledged")}>확인</Button>}
                    {p.status !== "done" && <Button size="xs" variant="light" color="teal" onClick={() => act(p.action_id, "done")}>완료</Button>}
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>

      <Card withBorder>
        <Title order={5} mb="sm">실시간 현황</Title>
        <Table>
          <Table.Thead>
            <Table.Tr><Table.Th>상담원</Table.Th><Table.Th>상태</Table.Th><Table.Th w="30%">분노 점수</Table.Th><Table.Th>변환</Table.Th><Table.Th>직전 10분 노출</Table.Th></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {live.map((r) => (
              <Table.Tr key={r.agent_id}>
                <Table.Td>{r.display_name} <Text span size="xs" c="dimmed">{r.agent_id} · {r.team}</Text></Table.Td>
                <Table.Td>
                  <Indicator inline processing={r.state === "in_call"} color={r.state === "in_call" ? "teal" : "gray"} size={8} position="middle-start" offset={-8}>
                    <Text ml="md" size="sm">{r.state === "in_call" ? "통화 중" : r.state === "resting" ? "휴식" : "대기"}</Text>
                  </Indicator>
                </Table.Td>
                <Table.Td>
                  {r.anger_now === null ? "-" : (
                    <Progress value={r.anger_now * 100} color={r.anger_now >= 0.7 ? "red" : r.anger_now >= 0.4 ? "orange" : "teal"} />
                  )}
                </Table.Td>
                <Table.Td>{r.conversion_on ? <Badge color="violet">변환 중</Badge> : "-"}</Table.Td>
                <Table.Td>
                  <Text c={r.abuse_ms_10m >= 60000 ? "red" : undefined} fw={r.abuse_ms_10m >= 60000 ? 700 : undefined}>{sec(r.abuse_ms_10m)}</Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
    </Stack>
  );
}
