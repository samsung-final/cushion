"""쿠션 이벤트 보내기 (형식: contracts/events.md).

KAFKA_BOOTSTRAP(예: localhost:9092)이 있으면 Kafka로, 없으면 JSON 한 줄씩 표준 출력(또는 EVENTS_FILE)으로 보낸다.
엔진(engine/stream_gpu/server.py)과 가상 통화 생성기(engine/sim/call_simulator.py)가 같이 쓴다.
"""
import json
import os
import sys
import uuid
from datetime import datetime, timezone

SCHEMA_VERSION = 1
MODELS = {"judge": "judge3-v1", "converter": "conv-ko-team2", "vocoder": "knnvc-hifigan", "kws": "kws-v12.1"}


def iso(t: datetime) -> str:
    """UTC, 밀리초, Z로 끝나는 ISO 8601."""
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Emitter:
    def __init__(self, bootstrap=None, path=None):
        bootstrap = bootstrap or os.environ.get("KAFKA_BOOTSTRAP")
        self.producer, self.out = None, None
        if bootstrap:
            from confluent_kafka import Producer           # pip install confluent-kafka
            self.producer = Producer({"bootstrap.servers": bootstrap, "linger.ms": 20, "acks": "1"})
        else:
            path = path or os.environ.get("EVENTS_FILE")
            self.out = open(path, "a", encoding="utf-8") if path else sys.stdout
        self.sent = 0

    def send(self, topic, event_type, t, agent_id, call_id=None, run_mode=None, **fields):
        ev = {"schema_version": SCHEMA_VERSION, "event_id": str(uuid.uuid4()), "event_type": event_type, "event_time": iso(t),
              "call_id": call_id, "agent_id": agent_id}
        if topic.startswith("call."):
            ev.update(run_mode=run_mode or "live", models=MODELS)
        ev.update(fields)
        line = json.dumps(ev, ensure_ascii=False, separators=(",", ":"))
        if self.producer is not None:
            self.producer.produce(topic, key=(call_id or agent_id).encode(), value=line.encode())
            self.producer.poll(0)
        else:
            self.out.write(f"{topic}\t{line}\n")
        self.sent += 1
        return ev

    def flush(self):
        if self.producer is not None:
            self.producer.flush(10)
        else:
            self.out.flush()


class CallEvents:
    """엔진 한 통화의 이벤트. 조각마다 segment()를 부르고, 끝날 때 end()."""

    def __init__(self, emitter, agent_id, call_id, run_mode="live", recording_ref=None, chunk_ms=240):
        self.e, self.agent_id, self.call_id, self.run_mode, self.ref, self.chunk_ms = emitter, agent_id, call_id, run_mode, recording_ref, chunk_ms
        self.started, self.seq, self.was_mute, self.was_threat = None, 0, False, False

    def _send(self, topic, event_type, t, **f):
        return self.e.send(topic, event_type, t, self.agent_id, self.call_id, self.run_mode, **f)

    def start(self, t):
        self.started = t
        self._send("call.lifecycle", "call_start", t, started_at=iso(t), recording_ref=self.ref)

    def segment(self, t, anger_score, judge_rule, baseline_ready, angry, conversion_enabled, conversion_applied, strength, latency_ms,
                mute=False, kws_score=None, threat=False, threat_score=None, threat_kid=None):
        f = dict(segment_seq=self.seq, duration_ms=self.chunk_ms)
        self._send("call.anger", "anger_score", t, **f, anger_score=None if anger_score is None else round(float(anger_score), 4),
                   judge_rule=judge_rule, baseline_ready=bool(baseline_ready), angry=bool(angry), conversion_enabled=bool(conversion_enabled),
                   conversion_applied=bool(conversion_applied), strength=round(float(strength), 3), latency_ms=int(latency_ms))
        offset = int((t - self.started).total_seconds() * 1000) if self.started else self.seq * self.chunk_ms
        if mute and not self.was_mute:              # 이어진 묵음 조각은 낱말 하나로 보고 첫 조각만 보낸다
            self._send("call.abuse", "abuse", t, **f, offset_ms=max(0, offset), kind="profanity", action="mute", keyword_id=None,
                       score=round(float(kws_score or 0), 4))
        if threat and not self.was_threat:
            self._send("call.abuse", "abuse", t, **f, offset_ms=max(0, offset), kind="threat", action="alert", keyword_id=threat_kid,
                       score=round(float(threat_score or 0), 4))
        self.was_mute, self.was_threat = bool(mute), bool(threat)
        self.seq += 1

    def transcript(self, t, text, offset_ms, duration_ms, abuse=None):
        """STT가 받아 적은 고객 말 한 마디. 상담원 화면 표시 전용(하루 보관, 저장 안 함). abuse: None, "profanity", "threat" 중 하나"""
        text = (text or "").strip()[:500]
        if text:
            self._send("call.transcript", "transcript", t, offset_ms=max(0, int(offset_ms)), duration_ms=max(0, int(duration_ms)),
                       text=text, abuse=abuse)

    def end(self, t, reason="normal"):
        self._send("call.lifecycle", "call_end", t, started_at=iso(self.started or t), ended_at=iso(t), end_reason=reason,
                   recording_ref=self.ref)
