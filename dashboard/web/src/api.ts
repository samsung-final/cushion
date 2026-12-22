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
  denoise_enabled: boolean;
  abuse_ms_today: number;
  reports_today: number;
  open_rest_actions: number;
  updated_at: string | null;
  call_started_at: string | null;
  calls_today: number;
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
  call_started_at: string | null;
  calls_today: number;
  abuse_ms_today: number;
  open_actions: number;
};

export type MinuteRow = { agent_id: string; window_start: string; abuse_ms: number };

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

// 고객 말 자막(STT). 화면에만 띄우고 저장하지 않는다
export type Transcript = {
  event_time: string;
  agent_id: string;
  call_id: string | null;
  offset_ms: number;
  duration_ms: number;
  text: string;
  abuse: "profanity" | "threat" | null;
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
  control: (id: string, b: { conversion_enabled: boolean; auto_mode: boolean; strength: number; voice_id: string; denoise_enabled: boolean }) =>
    call(`/api/agents/${id}/control`, b),
  report: (id: string, b: { call_id: string; reason: string }) => call(`/api/agents/${id}/report`, b),
  terminate: (id: string, b: { call_id: string }) => call(`/api/agents/${id}/terminate`, b),
  feedback: (id: string, b: { call_id: string; target: string; segment_seq?: number }) => call(`/api/agents/${id}/feedback`, b),
  live: () => call<LiveRow[]>("/api/admin/live"),
  protection: () => call<ProtectionRow[]>("/api/admin/protection?limit=50"),
  pipeline: () => call<{ flink: string; dead_letters: number; oldest_dead_letter: string | null }>("/api/admin/pipeline"),
  minutes: (n = 60) => call<MinuteRow[]>(`/api/admin/minutes?minutes=${n}`),
  setStatus: (actionId: string, status: "acknowledged" | "done") => call(`/api/admin/protection/${actionId}/${status}`, {}),
};

// 알림 구독(상담원 화면은 자막도 같은 연결로 받음). 끊기면 2초 뒤 다시 연결
export function subscribeAlerts(onAlert: (a: Alert) => void, agentId?: string, onTranscript?: (t: Transcript) => void): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let ping: number | undefined;
  const open = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/alerts${agentId ? `?agent_id=${agentId}` : ""}`);
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.event_type === "transcript") onTranscript?.(m as Transcript);
      else onAlert(m as Alert);
    };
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
  exposure_10m: "1시간 노출",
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
// 노출 시간: 1분 미만은 초, 그 이상은 분·초
export const dur = (ms: number | null | undefined) => {
  const s = Math.round((ms ?? 0) / 1000);
  return s < 60 ? `${s}초` : s % 60 ? `${Math.floor(s / 60)}분 ${s % 60}초` : `${s / 60}분`;
};
export const min = (ms: number | null | undefined) => `${Math.round((ms ?? 0) / 60000)}분`;
export const kst = (iso: string) =>
  new Date(iso).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", second: "2-digit" });

// 보호 규칙 기준(data-platform/flink/jobs/cushion.sql과 같게)
export const EXPOSURE_10M_MS = 600_000;     // 직전 1시간 폭언 노출 10분 → 휴식 권고 (이름은 예전 그대로)
export const EXPOSURE_DAY_MS = 1_800_000;   // 하루 30분 → 업무 전환 권고

// 상태 색(차트 계열색과 겹치지 않게 고정, 항상 글자와 함께 씀)
export const STATUS = { good: "#0aac23", warning: "#fbb315", serious: "#f18a59", critical: "#dc3c3d", idle: "#868e96" } as const;

// 분노 점수 → 3단계(감정 판별기 기준 0.4·0.7과 같게)
export function angerLevel(v: number | null): { label: string; color: string } {
  if (v === null) return { label: "판단 전", color: STATUS.idle };
  if (v >= 0.7) return { label: "화남", color: STATUS.critical };
  if (v >= 0.4) return { label: "주의", color: STATUS.warning };
  return { label: "평온", color: STATUS.good };
}

export const STATE_LABEL: Record<string, string> = { in_call: "통화 중", idle: "대기", resting: "휴식" };

// 통화 시간 mm:ss (1시간 넘으면 h:mm:ss)
export function elapsed(fromIso: string | null, now: number): string {
  if (!fromIso) return "";
  const s = Math.max(0, Math.floor((now - new Date(fromIso).getTime()) / 1000));
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  const p = (n: number) => String(n).padStart(2, "0");
  return hh ? `${hh}:${p(mm)}:${p(ss)}` : `${p(mm)}:${p(ss)}`;
}
