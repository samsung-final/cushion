import {
  Alert as MAlert, Badge, Button, Card, Group, Modal, RingProgress, Select, SimpleGrid, Slider, Stack, Switch, Text, Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useEffect, useRef, useState } from "react";
import { api, KIND_LABEL, Me, RULE_LABEL, sec, min, subscribeAlerts, VOICES, Alert } from "../api";

// 상담원 화면: 지금 통화의 분노 점수, 변환 설정, 신고·"잘못 바뀜" 버튼, 휴식 권고 팝업.
// 설정·버튼은 백엔드가 Kafka 토픽으로 보낸다(DB에 직접 쓰지 않음). 화면 값은 1초마다 다시 읽는다.
export default function AgentPage() {
  const [agents, setAgents] = useState<{ value: string; label: string }[]>([]);
  const [agentId, setAgentId] = useState<string>(localStorage.getItem("cushion.agent") ?? "agent-001");
  const [me, setMe] = useState<Me | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [form, setForm] = useState<{ conversion_enabled: boolean; auto_mode: boolean; strength: number; voice_id: string } | null>(null);
  const [reason, setReason] = useState<string>("abuse");
  const [popup, setPopup] = useState<Alert | null>(null);
  const loadedFor = useRef<string | null>(null);

  useEffect(() => {
    api.agents().then((a) => setAgents(a.map((x) => ({ value: x.agent_id, label: `${x.agent_id} · ${x.display_name} (${x.team})` }))));
  }, []);

  useEffect(() => {
    localStorage.setItem("cushion.agent", agentId);
    loadedFor.current = null;
    let stop = false;
    const tick = async () => {
      try {
        const m = await api.me(agentId);
        if (stop) return;
        setMe(m);
        setErr(null);
        if (loadedFor.current !== agentId) {      // 설정 칸은 처음 한 번만 DB 값으로 채움(편집 중 덮어쓰지 않게)
          loadedFor.current = agentId;
          setForm({
            conversion_enabled: m.conversion_enabled ?? true,
            auto_mode: m.auto_mode ?? true,
            strength: m.strength ?? 0.8,
            voice_id: m.voice_id ?? "choi",
          });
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

  useEffect(() => subscribeAlerts((a) => setPopup(a), agentId), [agentId]);

  const save = async (next: NonNullable<typeof form>) => {
    setForm(next);
    try {
      await api.control(agentId, next);
    } catch (e) {
      notifications.show({ color: "red", title: "설정을 보내지 못했습니다", message: String(e) });
    }
  };

  // 버튼 공통: 보내고 결과를 알림으로. 실패(Kafka 꺼짐 503, 통화 끝남 409 등)도 화면에 보여 준다
  const send = async (fn: () => Promise<unknown>, ok: { title: string; message: string; color?: string }) => {
    try {
      await fn();
      notifications.show(ok);
    } catch (e) {
      notifications.show({ color: "red", title: "보내지 못했습니다", message: String(e) });
    }
  };

  const inCall = me?.state === "in_call" && !!me.call_id;
  const anger = me?.anger_now ?? null;
  const angerColor = anger === null ? "gray" : anger >= 0.7 ? "red" : anger >= 0.4 ? "orange" : "teal";

  return (
    <Stack maw={1000} mx="auto">
      <Group justify="space-between">
        <Title order={3}>상담원 화면</Title>
        <Select w={340} data={agents} value={agentId} onChange={(v) => v && setAgentId(v)} searchable aria-label="상담원 선택" />
      </Group>
      {err && <MAlert color="red">불러오지 못했습니다: {err}</MAlert>}

      <SimpleGrid cols={{ base: 1, sm: 3 }}>
        <Card withBorder>
          <Text c="dimmed" size="sm">지금 통화</Text>
          <Group mt="xs">
            <Badge size="lg" color={inCall ? "teal" : "gray"}>{inCall ? "통화 중" : me?.state === "resting" ? "휴식 중" : "대기"}</Badge>
            {me?.conversion_on && <Badge size="lg" color="violet">변환 중</Badge>}
          </Group>
          <Text size="xs" c="dimmed" mt="xs">{me?.call_id ?? "-"}</Text>
        </Card>
        <Card withBorder>
          <Text c="dimmed" size="sm">원래 목소리의 분노 점수</Text>
          <Group mt="xs">
            <RingProgress
              size={90}
              thickness={10}
              sections={[{ value: Math.round((anger ?? 0) * 100), color: angerColor }]}
              label={<Text ta="center" fw={700}>{anger === null ? "-" : Math.round(anger * 100)}</Text>}
            />
            <Text size="sm" c="dimmed">{me?.baseline_ready ? "평소 목소리와 비교 중" : "통화 초반(엄격한 기준)"}</Text>
          </Group>
        </Card>
        <Card withBorder>
          <Text c="dimmed" size="sm">폭언 노출</Text>
          <Text fw={700} size="xl" mt="xs">직전 10분 {sec(me?.abuse_ms_10m)}</Text>
          <Text size="sm" c="dimmed">오늘 {min(me?.abuse_ms_today)} · 신고 {me?.reports_today ?? 0}건</Text>
        </Card>
      </SimpleGrid>

      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        <Card withBorder>
          <Title order={5} mb="sm">목소리 변환 설정</Title>
          {form && (
            <Stack>
              <Switch label="변환 사용" checked={form.conversion_enabled} onChange={(e) => save({ ...form, conversion_enabled: e.currentTarget.checked })} />
              <Switch label="분노일 때만 자동으로 켜기" checked={form.auto_mode} disabled={!form.conversion_enabled}
                onChange={(e) => save({ ...form, auto_mode: e.currentTarget.checked })} />
              <div>
                <Text size="sm">세기 {Math.round(form.strength * 100)}%</Text>
                <Slider min={0} max={1} step={0.1} value={form.strength} disabled={!form.conversion_enabled}
                  onChange={(v) => setForm({ ...form, strength: v })} onChangeEnd={(v) => save({ ...form, strength: v })}
                  label={(v) => `${Math.round(v * 100)}%`} />
              </div>
              <Select label="차분한 목소리" data={VOICES} value={form.voice_id} disabled={!form.conversion_enabled}
                onChange={(v) => v && save({ ...form, voice_id: v })} />
              <Text size="xs" c="dimmed">변환을 꺼도 분노 판단과 기록은 계속됩니다.</Text>
            </Stack>
          )}
        </Card>
        <Card withBorder>
          <Title order={5} mb="sm">신고</Title>
          <Stack>
            <Select label="사유" value={reason} onChange={(v) => v && setReason(v)}
              data={[{ value: "abuse", label: "폭언·욕설" }, { value: "threat", label: "협박" }, { value: "sexual", label: "성희롱" }, { value: "other", label: "기타" }]} />
            <Button color="red" disabled={!inCall} onClick={() => send(() => api.report(agentId, { call_id: me!.call_id!, reason }),
              { color: "red", title: "신고했습니다", message: "관리자에게 바로 전달되고 휴식 권고가 만들어집니다." })}>지금 통화 신고</Button>
            <Button variant="light" disabled={!inCall} onClick={() => send(() => api.feedback(agentId, { call_id: me!.call_id!, target: "conversion" }),
              { title: "고마워요", message: "잘못 바뀐 구간으로 기록했습니다(모델 개선에 씀)." })}>변환이 잘못됐어요</Button>
            <Button variant="light" disabled={!inCall} onClick={() => send(() => api.feedback(agentId, { call_id: me!.call_id!, target: "mute" }),
              { title: "고마워요", message: "잘못 묵음된 구간으로 기록했습니다." })}>묵음이 잘못됐어요</Button>
            {!inCall && <Text size="xs" c="dimmed">통화 중일 때만 누를 수 있습니다.</Text>}
          </Stack>
        </Card>
      </SimpleGrid>

      <Modal opened={!!popup} onClose={() => setPopup(null)} title={popup ? KIND_LABEL[popup.kind] ?? popup.kind : ""} centered>
        {popup && (
          <Stack>
            <Text>
              {popup.rule === "threat"
                ? "협박으로 보이는 말이 감지되어 관리자에게 알렸고, 이 통화 녹음은 보존됩니다."
                : `${RULE_LABEL[popup.rule] ?? popup.rule} 기준에 걸렸습니다${popup.evidence_ms ? ` (노출 ${sec(popup.evidence_ms)})` : ""}. 이번 통화가 끝나면 잠시 쉬어 주세요.`}
            </Text>
            <Button onClick={() => setPopup(null)}>확인</Button>
          </Stack>
        )}
      </Modal>
    </Stack>
  );
}
