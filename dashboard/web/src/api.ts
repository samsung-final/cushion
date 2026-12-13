// 백엔드(dashboard/api/main.py) 호출과 알림 WebSocket

export type Me = {
  agent_id: string;
  display_name: string;
  state: "idle" | "in_call" | "resting";
  call_id: string | null;
  anger_now: number | null;
  baseline_ready: boolean;
  conversion_on: boolean;
  abuse_ms_10m: number;
  conversion_enabled: boolean | null;
  auto_mode: boolean | null;
  strength: number | null;
  voice_id: string | null;
  abuse_ms_today: number;
  reports_today: number;
  open_rest_actions: number;
};

export type LiveRow = {
  agent_id: string;
  display_name: string;
  team: string;
  state: string;
  call_id: string | null;
  anger_now: number | null;
  conversion_on: boolean;
  abuse_ms_10m: number;
  voice_id: string | null;
  strength: number | null;
};

export type ProtectionRow = {
  action_id: string;
  created_at: string;
  agent_id: string;
  display_name: string;
  team: string;
  rule: string;
  kind: string;
  evidence_ms: number | null;
  status: "open" | "acknowledged" | "done";
  call_id: string | null;
  retention_hold: boolean;
  recording_ref: string | null;
};

export type Alert = {
  action_id: string;
  event_time: string;
  agent_id: string;
  call_id: string | null;
  rule: string;
  kind: string;
  evidence_ms: number | null;
  retention_hold: boolean;
};

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export const api = {
  agents: () => call<{ agent_id: string; display_name: string; team: string }[]>("/api/agents"),
  me: (id: string) => call<Me>(`/api/agents/${id}/me`),
  control: (id: string, b: { conversion_enabled: boolean; auto_mode: boolean; strength: number; voice_id: string }) =>
    call(`/api/agents/${id}/control`, b),
  report: (id: string, b: { call_id: string; reason: string }) => call(`/api/agents/${id}/report`, b),
  feedback: (id: string, b: { call_id: string; target: string; segment_seq?: number }) => call(`/api/agents/${id}/feedback`, b),
  live: () => call<LiveRow[]>("/api/admin/live"),
  protection: () => call<ProtectionRow[]>("/api/admin/protection?limit=50"),
  setStatus: (actionId: string, status: "acknowledged" | "done") => call(`/api/admin/protection/${actionId}/${status}`, {}),
};

// 알림 구독. 끊기면 2초 뒤 다시 연결
export function subscribeAlerts(onAlert: (a: Alert) => void, agentId?: string): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let ping: number | undefined;
  const open = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/alerts${agentId ? `?agent_id=${agentId}` : ""}`);
    ws.onmessage = (e) => onAlert(JSON.parse(e.data) as Alert);
    ws.onopen = () => {
      ping = window.setInterval(() => ws?.readyState === WebSocket.OPEN && ws.send("ping"), 20000);
    };
    ws.onclose = () => {
      window.clearInterval(ping);
      if (!closed) window.setTimeout(open, 2000);
    };
  };
  open();
  return () => {
    closed = true;
    ws?.close();
  };
}

export const RULE_LABEL: Record<string, string> = {
  exposure_10m: "10분 노출",
  exposure_daily: "하루 노출",
  report: "상담원 신고",
  termination: "경고 후 종료",
  threat: "협박",
};

export const KIND_LABEL: Record<string, string> = {
  rest: "휴식 권고",
  task_switch: "업무 전환 권고",
  preserve_recording: "녹음 보존",
  notify_manager: "관리자 알림",
};

export const VOICES: { value: string; label: string }[] = [
  { value: "kim", label: "김정찬" },
  { value: "choi", label: "최현서" },
  { value: "bang", label: "방현수" },
  { value: "cha", label: "차희성" },
  { value: "tts_m", label: "TTS 남성" },
  { value: "tts_f", label: "TTS 여성" },
];

export const sec = (ms: number | null | undefined) => `${Math.round((ms ?? 0) / 1000)}초`;
export const min = (ms: number | null | undefined) => `${Math.round((ms ?? 0) / 60000)}분`;
export const kst = (iso: string) =>
  new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", second: "2-digit" });
