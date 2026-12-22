"""가상 통화 생성기: 상담원 여러 명이 통화하는 것처럼 엔진 이벤트를 만든다(음성·모델 없이, run_mode=replay).

GPU 없이 Kafka → Flink → PostgreSQL → 대시보드 흐름을 시연·부하 시험하는 용도다.
분노 점수의 움직임은 통합 시연 서버(server.py)의 규칙을 따라 흉내 낸다:
첫 1초는 판단 전, 0.48초마다 점수 갱신, 평소 목소리(차분한 창 6개)가 모이기 전엔 early(0.7) 뒤엔 baseline(0.4), 분노면 2초 유지.

예)
  python3 engine/sim/call_simulator.py --agents 12 --minutes 10                    # 표준 출력으로(Kafka 없이 모양 확인)
  KAFKA_BOOTSTRAP=localhost:9092 python3 engine/sim/call_simulator.py --hot agent-001
  --hot: 그 상담원의 통화는 모두 화난 고객 → 약 10분 뒤 휴식 권고(직전 1시간 노출 10분)가 나는지 볼 수 있다
  --intensity: normal(기본, 평상시: 대부분 차분, 가끔 짧게 화냄 → 상황판 대부분 초록) / high(예전 강도, 부하·알림 시험용)
  --skip agent-001: 그 상담원은 만들지 않음(실제 엔진이 그 상담원으로 돌 때. 설정·통화가 섞이지 않게)
  --speed 4: 4배 빠르게(이벤트 시각도 4배로 흐름. 실제 시각보다 앞서 가므로 부하 시험에만)
"""
import argparse
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from events import CallEvents, Emitter  # noqa: E402

CHUNK = 0.24
RUN = "".join("0123456789abcdefghijklmnopqrstuvwxyz"[int(time.time()) // 36 ** i % 36] for i in range(3, -1, -1))   # 실행 표시 4글자
J_EVERY, J_BASE_N, J_HOLD, EARLY, BASE = 2, 6, 8, 0.7, 0.4
# 통화 프로필 비율(시연용 추정, 실제 비율 근거가 생기면 바꿀 것 #38)
#   normal: 12명·60분 모의(시드 7·8)에서 1분마다 본 좌석 색이 초록 88~92% / 노랑 6~10% / 빨강 2%,
#           빨강 좌석은 많아야 1자리(80% 시간은 0) → --hot 상담원이 눈에 띔
#   high: 예전 값. 빨강 84%(1분마다 평균 10자리, 부하·알림 시험용)
PROFILES = {"normal": (["calm", "flare", "gradual"], [0.88, 0.11, 0.01]),
            "high": (["calm", "gradual", "angry"], [0.6, 0.25, 0.15])}


class Agent:
    def __init__(self, aid, rng, em, hot, intensity):
        self.aid, self.r, self.em, self.hot, self.intensity = aid, rng, em, hot, intensity
        self.call, self.next_at, self.n = None, 0.0, 0
        self.enabled, self.strength, self.voice = True, 0.8, rng.choice(["kim", "choi", "bang", "cha", "tts_m", "tts_f"])

    def control(self, now):
        self.em.send("agent.control", "control", now, self.aid, None, conversion_enabled=self.enabled, auto_mode=True,
                     strength=self.strength, voice_id=self.voice)

    def start_call(self, now, sim_t):
        r = self.r
        self.n += 1
        cid = f"call-sim-{RUN}-{self.aid[-3:]}{self.n:05d}"   # 실행마다 다른 RUN: 다시 돌려도 이전 통화 ID와 겹치지 않음
        prof = "angry" if self.hot else r.choices(*PROFILES[self.intensity])[0]
        if r.random() < 0.05:                                    # 가끔 상담원이 변환을 끔
            self.enabled = not self.enabled
            self.control(now)
        ev = CallEvents(self.em, self.aid, cid, run_mode="replay", recording_ref=f"sim-rec-{cid[len('call-sim-'):]}")
        ev.start(now)
        dur = r.uniform(60, 180) if not self.hot else r.uniform(90, 150)
        # 화난 구간(통화 시작부터 초): angry 전체, gradual 35% 뒤부터, flare 10~25초 한 번, calm 없음
        burst = {"angry": (0, dur), "gradual": (0.35 * dur, dur), "calm": (dur, dur)}.get(prof)
        if prof == "flare":
            ln = r.uniform(10, 25); st = r.uniform(10, max(11, dur - ln)); burst = (st, st + ln)
        self.call = dict(ev=ev, prof=prof, burst=burst, end=sim_t + dur, dur=dur, t0=sim_t, k=0, p=None, rule="wait", bn=0, hold=0, angry_any=False)

    def tick(self, now, sim_t):
        if self.call is None:
            if sim_t >= self.next_at:
                self.start_call(now, sim_t)
            return
        c, r = self.call, self.r
        if sim_t >= c["end"]:
            self.end_call(now, sim_t)
            return
        angry_phase = c["burst"][0] <= sim_t - c["t0"] < c["burst"][1]
        c["k"] += 1
        c["hold"] = max(0, c["hold"] - 1)
        silent = r.random() < 0.15
        if c["k"] % J_EVERY == 0 and sim_t - c["t0"] >= 1.0 and not silent:
            p1 = min(1.0, max(0.0, r.gauss(0.85, 0.12) if angry_phase else r.gauss(0.12, 0.1)))
            if c["bn"] >= J_BASE_N:
                p, c["rule"] = min(1.0, max(0.0, r.gauss(0.75, 0.15) if angry_phase else r.gauss(0.08, 0.08))), "baseline"
                angry = p >= BASE or p1 >= EARLY
            else:
                p, c["rule"] = p1, "early"
                angry = p1 >= EARLY
            if angry:
                c["hold"] = J_HOLD
            elif p1 < 0.5:
                c["bn"] += 1
            c["p"] = p
        angry = c["hold"] > 0
        c["angry_any"] |= angry
        mute = angry and r.random() < 0.03
        threat = angry and r.random() < 0.0015
        c["ev"].segment(now, c["p"], c["rule"], c["bn"] >= J_BASE_N, angry, self.enabled, angry and self.enabled, self.strength,
                        latency_ms=max(40, int(r.gauss(118, 15))), mute=mute, kws_score=r.uniform(3.06, 5.5) if mute else None,
                        threat=threat, threat_score=r.uniform(-1.0, -0.2) if threat else None)

    def end_call(self, now, sim_t):
        c, r, ev = self.call, self.r, self.call["ev"]
        reason = "normal" if r.random() < 0.9 else "customer_hangup"
        if c["angry_any"] and r.random() < 0.3:
            self.em.send("agent.report", "report", now - timedelta(seconds=2), self.aid, ev.call_id,
                         source="button", reason=r.choice(["abuse", "abuse", "abuse", "threat", "other"]))
        if c["angry_any"] and r.random() < 0.1:
            reason = "warned_termination"
            self.em.send("call.termination", "termination", now - timedelta(seconds=1), self.aid, ev.call_id, run_mode="replay")
        if c["angry_any"] and r.random() < 0.05:
            self.em.send("agent.feedback", "feedback", now - timedelta(seconds=3), self.aid, ev.call_id,
                         target=r.choice(["conversion", "mute"]), segment_seq=max(0, ev.seq - r.randint(1, 50)))
        ev.end(now, reason)
        self.call, self.next_at = None, sim_t + r.uniform(5, 25)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agents", type=int, default=12)
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--hot", action="append", default=[], help="항상 화난 고객만 받는 상담원 ID(여러 번 가능)")
    ap.add_argument("--intensity", choices=PROFILES, default="normal")
    ap.add_argument("--skip", action="append", default=[], help="만들지 않을 상담원 ID(실제 엔진이 쓰는 상담원)")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    em = Emitter()
    ids = [f"agent-{i + 1:03d}" for i in range(a.agents)]
    agents = [Agent(aid, random.Random(rng.random()), em, aid in a.hot, a.intensity) for aid in ids]   # 난수는 모두 뽑아 --skip이 다른 상담원을 바꾸지 않게
    agents = [ag for ag in agents if ag.aid not in a.skip]
    t_start, wall0 = datetime.now(timezone.utc), time.perf_counter()
    for ag in agents:
        ag.control(t_start)
        ag.next_at = ag.r.uniform(0, 8)
    steps = int(a.minutes * 60 / CHUNK)
    log = sys.stderr
    for s in range(steps):
        sim_t = s * CHUNK
        now = t_start + timedelta(seconds=sim_t)
        for ag in agents:
            ag.tick(now, sim_t)
        if s % int(60 / CHUNK) == 0:
            live = sum(ag.call is not None for ag in agents)
            print(f"[sim] {sim_t / 60:5.1f}분  통화 중 {live}/{len(agents)}  보낸 이벤트 {em.sent}", file=log, flush=True)
        em.flush() if s % 20 == 0 else None
        lag = (s + 1) * CHUNK / a.speed - (time.perf_counter() - wall0)
        if lag > 0:
            time.sleep(lag)
    end = t_start + timedelta(seconds=steps * CHUNK)
    for ag in agents:
        if ag.call is not None:
            ag.end_call(end, steps * CHUNK)
    em.flush()
    print(f"[sim] 끝: 이벤트 {em.sent}개", file=log)


if __name__ == "__main__":
    main()
