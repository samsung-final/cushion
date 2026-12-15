"""쿠션 대시보드 백엔드 (FastAPI).

하는 일
  1. 알림: Kafka protection.action → WebSocket(/ws/alerts)으로 화면에 바로 전송(1초 이내 목표)
     고객 말 자막: call.transcript → 그 상담원 화면에만 전송. 저장하지 않고 관리자 화면에도 보내지 않는다
  2. 상담원 버튼·설정: 신고·변환 설정·"잘못 바뀜"을 agent.report / agent.control / agent.feedback 토픽으로 보냄(DB에 직접 쓰지 않음)
  3. 화면 데이터: PostgreSQL mart_* 뷰만 읽음. 관리자 '확인' 버튼만 protection_actions.status를 바꿈
  4. web/dist(빌드된 React 화면)를 같은 주소로 제공

실행: cd dashboard && uvicorn api.main:app --port 8000   (환경 변수 DATABASE_URL, KAFKA_BOOTSTRAP)
형식: contracts/events.md
"""
import asyncio
import json
import os
import re
import urllib.request
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal, Optional

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://cushion:cushion_dev@localhost:5433/cushion")
KAFKA = os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092")
FLINK = os.environ.get("FLINK_URL", "http://localhost:8081")   # 작업 상태 확인용(Flink REST)
DEV = os.environ.get("DASHBOARD_DEV") == "1"     # 화면 디자인용: 가짜 알림 보내기(/api/dev/alert) 허용
AGENT_RE = r"^agent-[0-9]{3,6}$"
CALL_RE = r"^call-[0-9A-Za-z-]{1,19}$"
WEB_DIST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "dist")


class Hub:
    """WebSocket 연결 목록. agent_id를 준 연결은 그 상담원 알림만 받는다(관리자 화면은 전부)."""

    def __init__(self):
        self.clients: dict[WebSocket, Optional[str]] = {}

    async def send_all(self, alert: dict, agent_only: bool = False):
        """agent_only=True(자막)면 그 상담원 화면에만. 관리자 화면(agent_id 없는 연결)에는 안 보낸다."""
        dead = []
        for ws, agent in list(self.clients.items()):
            if (agent or agent_only) and alert.get("agent_id") != agent:
                continue
            try:
                await ws.send_json(alert)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.pop(ws, None)


hub = Hub()
state: dict = {}
seen_actions: "OrderedDict[str, None]" = OrderedDict()   # 이미 보낸 action_id(최근 5000개)


def first_time(action_id: Optional[str]) -> bool:
    """같은 조치가 Kafka에 여러 번 올 수 있다(노출 근거 값 갱신, 작업 재시작). 화면에는 한 번만 보낸다."""
    if not action_id:
        return True
    if action_id in seen_actions:
        return False
    seen_actions[action_id] = None
    if len(seen_actions) > 5000:
        seen_actions.popitem(last=False)
    return True


async def relay_alerts():
    """protection.action·call.transcript를 읽어 화면으로. 지난 것은 다시 보내지 않는다(latest부터). Kafka가 없으면 10초마다 다시 시도."""
    while True:
        consumer = AIOKafkaConsumer("protection.action", "call.transcript", bootstrap_servers=KAFKA, group_id=f"dashboard-{uuid.uuid4().hex[:8]}",
                                    auto_offset_reset="latest", enable_auto_commit=False)
        try:
            await consumer.start()
        except Exception as e:
            print(f"Kafka 연결 실패({KAFKA}), 10초 뒤 다시: {e}", flush=True)
            await asyncio.sleep(10)
            continue
        try:
            await _relay(consumer)
        except Exception as e:
            print("알림 수신 중단, 다시 연결:", e, flush=True)
        finally:
            await consumer.stop()


async def _relay(consumer):
    async for msg in consumer:
        if msg.value is None:
            continue
        try:
            alert = json.loads(msg.value)
        except ValueError:
            continue
        if msg.topic == "call.transcript":
            line = {k: alert.get(k) for k in ("event_type", "event_time", "agent_id", "call_id", "offset_ms", "duration_ms", "text", "abuse")}
            await hub.send_all(line, agent_only=True)
            continue
        if not first_time(alert.get("action_id")):
            continue
        alert["received_at"] = now_iso()
        await hub.send_all(alert)


async def refresh_marts_loop():
    """하루 분석용 구체화 뷰(mart_admin_daily, mart_admin_abuse)를 5분마다 새로 고침."""
    while True:
        try:
            async with state["pool"].connection() as conn:
                await conn.execute("SELECT refresh_marts()")
        except Exception as e:                     # DB가 잠깐 끊겨도 다음 주기에 다시
            print("refresh_marts 실패:", e, flush=True)
        await asyncio.sleep(300)


async def replay_loop():
    """10초마다 dead_letters에서 부모 기록이 생긴 행을 다시 넣는다(#32).
    Flink 싱크끼리는 쓰는 순서가 보장되지 않아, 통화 행보다 그 통화의 상태·알림 행이 먼저 오면 잠깐 빠졌다가 여기서 들어간다."""
    while True:
        try:
            async with state["pool"].connection() as conn:
                n = (await (await conn.execute("SELECT replay_dead_letters() AS n")).fetchone())["n"]
            if n:
                print(f"dead_letters에서 {n}건 다시 넣음", flush=True)
        except Exception as e:
            print("replay_dead_letters 실패:", e, flush=True)
        await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(app: FastAPI):
    state["pool"] = AsyncConnectionPool(DATABASE_URL, min_size=1, max_size=5, kwargs={"row_factory": dict_row}, open=False)
    await state["pool"].open()
    state["producer"] = AIOKafkaProducer(bootstrap_servers=KAFKA, linger_ms=5)
    try:
        await state["producer"].start()
    except Exception as e:                # DB만 띄운 디자인 작업: 화면은 열리고 버튼만 503
        print(f"Kafka 없이 시작({KAFKA}): 상담원 버튼·설정 보내기는 꺼짐 - {e}", flush=True)
        state["producer"] = None
    tasks = [asyncio.create_task(relay_alerts()), asyncio.create_task(refresh_marts_loop()), asyncio.create_task(replay_loop())]
    yield
    for t in tasks:
        t.cancel()
    if state["producer"] is not None:
        await state["producer"].stop()
    await state["pool"].close()


app = FastAPI(title="cushion dashboard", lifespan=lifespan)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def send_event(topic: str, event_type: str, agent_id: str, call_id: Optional[str], **fields):
    if state["producer"] is None:
        raise HTTPException(503, "Kafka가 꺼져 있어 보낼 수 없습니다(docker compose up -d kafka kafka-init)")
    ev = {"schema_version": 1, "event_id": str(uuid.uuid4()), "event_type": event_type, "event_time": now_iso(),
          "call_id": call_id, "agent_id": agent_id, **fields}
    await state["producer"].send_and_wait(topic, key=(call_id or agent_id).encode(), value=json.dumps(ev, ensure_ascii=False).encode())
    return ev


async def fetch(sql: str, params=(), agent_scope: Optional[str] = None):
    async with state["pool"].connection() as conn:
        async with conn.transaction():
            if agent_scope:      # mart_agent_me는 이 트랜잭션에서만 그 상담원 행을 보여 준다
                await conn.execute("SELECT set_config('cushion.agent_id', %s, true)", (agent_scope,))
            cur = await conn.execute(sql, params)
            return await cur.fetchall()


# ---------------- 상담원 화면 ----------------
class ControlIn(BaseModel):
    conversion_enabled: bool
    auto_mode: bool
    strength: float = Field(ge=0, le=1)
    voice_id: Literal["kim", "choi", "bang", "cha", "tts_m", "tts_f"]
    denoise_enabled: bool = True


class ReportIn(BaseModel):
    call_id: str = Field(pattern=CALL_RE)
    reason: Literal["abuse", "threat", "sexual", "other"]


class FeedbackIn(BaseModel):
    call_id: str = Field(pattern=CALL_RE)
    target: Literal["conversion", "mute", "threat_alert"]
    segment_seq: int = Field(ge=0, default=0)


@app.get("/api/agents")
async def agents():
    return await fetch("SELECT agent_id, display_name, team FROM mart_admin_live ORDER BY agent_id")


@app.get("/api/agents/{agent_id}/me")
async def me(agent_id: str):
    if not re.match(AGENT_RE, agent_id):
        raise HTTPException(400, "bad agent_id")
    rows = await fetch("SELECT * FROM mart_agent_me", agent_scope=agent_id)
    if not rows:
        raise HTTPException(404, "no such agent")
    return rows[0]


@app.post("/api/agents/{agent_id}/control")
async def control(agent_id: str, body: ControlIn):
    me_row = await me(agent_id)
    return await send_event("agent.control", "control", agent_id, me_row.get("call_id"), **body.model_dump())


async def own_call(agent_id: str, call_id: str):
    """신고·피드백은 그 상담원의 지금 통화에만. 남의 통화나 끝난 통화 번호로 보내면 409."""
    if (await me(agent_id)).get("call_id") != call_id:
        raise HTTPException(409, "지금 통화가 아닙니다(통화가 끝났거나 다른 상담원의 통화)")


@app.post("/api/agents/{agent_id}/report")
async def report(agent_id: str, body: ReportIn):
    await own_call(agent_id, body.call_id)
    return await send_event("agent.report", "report", agent_id, body.call_id, source="button", reason=body.reason)


class TerminateIn(BaseModel):
    call_id: str = Field(pattern=CALL_RE)


@app.post("/api/agents/{agent_id}/terminate")
async def terminate(agent_id: str, body: TerminateIn):
    """경고 후 종료. call.termination을 보내면 Flink가 신고(termination_system)·관리자 알림·휴식 권고로 처리한다.
    실제로 전화를 끊는 것은 기존 전화 시스템의 몫이다."""
    await own_call(agent_id, body.call_id)
    return await send_event("call.termination", "termination", agent_id, body.call_id, run_mode="live")


@app.post("/api/agents/{agent_id}/feedback")
async def feedback(agent_id: str, body: FeedbackIn):
    await own_call(agent_id, body.call_id)
    return await send_event("agent.feedback", "feedback", agent_id, body.call_id, target=body.target, segment_seq=body.segment_seq)


# ---------------- 관리자 화면 ----------------
@app.get("/api/admin/live")
async def live():
    return await fetch("SELECT * FROM mart_admin_live ORDER BY (state = 'in_call') DESC, anger_now DESC NULLS LAST, agent_id")


@app.get("/api/admin/protection")
async def protection(status: Optional[Literal["open", "acknowledged", "done"]] = None, limit: int = 50):
    limit = max(1, min(limit, 200))
    if status:
        return await fetch("SELECT * FROM mart_admin_protection WHERE status = %s ORDER BY created_at DESC LIMIT %s", (status, limit))
    return await fetch("SELECT * FROM mart_admin_protection ORDER BY (status = 'open') DESC, created_at DESC LIMIT %s", (limit,))


@app.get("/api/admin/minutes")
async def minutes(minutes: int = 60):
    """상담원별 1분 폭언 노출(최근 n분). 상황판의 분 단위 노출 표에 쓴다. 상담원·분마다 한 행(abuse_ms 0~60000)."""
    minutes = max(10, min(minutes, 180))
    return await fetch(
        "SELECT agent_id, window_start, abuse_ms FROM mart_admin_minutes "
        "WHERE window_start >= date_trunc('minute', now()) - make_interval(mins => %s) ORDER BY window_start",
        (minutes,),
    )


@app.post("/api/admin/protection/{action_id}/{new_status}")
async def set_status(action_id: str, new_status: Literal["acknowledged", "done"]):
    """관리자가 알림을 확인·처리함. 이 화면에서 DB에 쓰는 유일한 곳(운영 이벤트가 아니라 관리자 업무 기록).
    상태는 앞으로만 간다: open → acknowledged → done (완료를 다시 '확인'으로 되돌리지 않음)."""
    if not re.match(r"^[0-9a-f]{32}$", action_id):
        raise HTTPException(400, "bad action_id")
    async with state["pool"].connection() as conn:
        cur = await conn.execute(
            "UPDATE protection_actions SET status = %s, acknowledged_at = coalesce(acknowledged_at, now()) "
            "WHERE action_id = %s AND (status = 'open' OR %s = 'done') RETURNING action_id, status",
            (new_status, action_id, new_status))
        row = await cur.fetchone()
        if not row:
            cur = await conn.execute("SELECT status FROM protection_actions WHERE action_id = %s", (action_id,))
            old = await cur.fetchone()
    if not row:
        raise HTTPException(409 if old else 404, f"이미 {old['status']} 상태" if old else "no such action")
    return row


@app.websocket("/ws/alerts")
async def ws_alerts(ws: WebSocket, agent_id: Optional[str] = None):
    await ws.accept()
    hub.clients[ws] = agent_id
    try:
        while True:
            await ws.receive_text()           # 화면 쪽 ping. 끊기면 예외
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.pop(ws, None)


@app.post("/api/dev/alert")
async def dev_alert(agent_id: str = "agent-001", rule: Literal["exposure_10m", "exposure_daily", "report", "termination", "threat"] = "exposure_10m"):
    """디자인용 가짜 알림(DASHBOARD_DEV=1일 때만). Kafka·Flink 없이 알림 팝업·토스트 모양을 볼 수 있다."""
    if not DEV:
        raise HTTPException(404)
    kind = {"threat": "preserve_recording", "exposure_daily": "task_switch"}.get(rule, "rest")
    alert = {"action_id": uuid.uuid4().hex, "event_type": "protection", "event_time": now_iso(), "agent_id": agent_id, "call_id": None,
             "rule": rule, "kind": kind, "evidence_ms": 72000 if rule.startswith("exposure") else None, "retention_hold": rule == "threat"}
    await hub.send_all(alert)
    return alert


@app.post("/api/dev/transcript")
async def dev_transcript(agent_id: str = "agent-001", text: str = "주문한 물건이 아직도 안 왔어요", abuse: Optional[Literal["profanity", "threat"]] = None):
    """디자인용 가짜 자막(DASHBOARD_DEV=1일 때만). STT 없이 자막 모양을 볼 수 있다. 지금 통화 번호를 붙여 보낸다."""
    if not DEV:
        raise HTTPException(404)
    m = await me(agent_id)
    started = m.get("call_started_at")
    offset = int((datetime.now(timezone.utc) - started).total_seconds() * 1000) if started else 0
    line = {"event_type": "transcript", "event_time": now_iso(), "agent_id": agent_id, "call_id": m.get("call_id"),
            "offset_ms": max(0, offset - 1500), "duration_ms": 1500, "text": text[:500], "abuse": abuse}
    await hub.send_all(line, agent_only=True)
    return line


def flink_state() -> str:
    """가장 최근에 시작한 Flink 작업의 상태(RUNNING, RESTARTING, FAILED 등). 작업이 없으면 NONE, 연결이 안 되면 UNREACHABLE."""
    try:
        with urllib.request.urlopen(f"{FLINK}/jobs/overview", timeout=2) as r:
            jobs = json.load(r).get("jobs", [])
    except Exception:
        return "UNREACHABLE"
    return max(jobs, key=lambda j: j["start-time"])["state"] if jobs else "NONE"


@app.get("/api/admin/pipeline")
async def pipeline():
    """데이터 처리(Flink) 상태와 아직 못 넣은 행 수. 상황판 맨 위에 띄워, 처리가 멈추면 바로 보이게 한다(#32)."""
    rows = await fetch("SELECT count(*) AS n, min(created_at) AS oldest FROM dead_letters WHERE replayed_at IS NULL")
    return {"flink": await asyncio.to_thread(flink_state), "dead_letters": rows[0]["n"], "oldest_dead_letter": rows[0]["oldest"]}


@app.get("/api/health")
async def health():
    rows = await fetch("SELECT count(*) AS agents FROM mart_admin_live")
    return {"db": "ok", "agents": rows[0]["agents"], "kafka": state["producer"] is not None, "ws_clients": len(hub.clients)}


if os.path.isdir(WEB_DIST):
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
