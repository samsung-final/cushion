# dashboard

쿠션 화면 세 가지(상담원 화면, 관리자 상황판, Grafana 분석 화면). 운영 데이터는 사내 PostgreSQL에만 있다. 모델 버전별 성능 대시보드는 Databricks(데이터 인프라 담당).

| 화면 | 주소 | 만든 도구 | 데이터 |
|---|---|---|---|
| 상담원 화면 · 관리자 상황판 | http://localhost:5173 (개발) / :8000 (빌드본) | React + Vite + Mantine (`web/`) | 백엔드 `api/` |
| 관리자 분석 화면 | http://localhost:3000 | Grafana (`grafana/`) | PostgreSQL `mart_*` 뷰 |

- **백엔드 `api/main.py` (FastAPI):** 알림(`protection.action` 토픽)을 WebSocket으로 화면에 바로 보냄(1초 이내 목표), 고객 말 자막(`call.transcript`)은 그 상담원 화면에만 보냄(저장 안 함, 관리자 화면 제외), 상담원 버튼·설정을 Kafka 토픽으로 보냄(DB에 직접 쓰지 않음), `mart_*` 뷰를 읽어 화면에 줌, 관리자 "확인·완료" 버튼, 하루 분석 뷰 5분마다 새로 고침.
- 화면은 테이블이 아니라 **`mart_*` 뷰만** 읽는다. 뷰 설명은 `../docs/db_erd.md`, 이벤트 형식은 `../contracts/events.md`.

## 화면 구성 원칙 (12/14 갱신)

- **상담원 화면 = 오른쪽 패널(360px).** 상담원은 하루 종일 기존 상담 프로그램(CRM)을 보므로 쿠션은 옆에 붙는 패널만 더한다. 왼쪽 회색 영역은 CRM 자리 표시(가짜 고객 정보를 그리지 않음).
  - 위에서부터: 어두운 머리 줄(상태·통화 시간) → "지금 통화" 이름-값 줄(듣는 소리, 고객 감정 3단계) → 고객 말 자막(STT, 지금 통화만·저장 안 함. 욕설·협박이 걸린 말은 가리지 않고 빨간 줄로 보이며 신고·경고 후 종료·"욕설 아님"(잘못 묵음 기록) 버튼) → 변환 방식 한 줄(화날 때만·항상·끄기) → 신고(사유 고르면 바로 전송) → 경고 후 통화 종료(`call.termination` 전송, 실제 끊기는 기존 전화 시스템) → 폭언 노출과 기준 막대(최근 1시간 중 10분, 하루 30분)
  - 알림은 통화를 가리는 팝업 대신 패널 위쪽 띠로, 상담원이 닫을 때까지 남김(협박은 빨간 띠, 나머지는 옅은 주황 띠)
- **관리자 화면 = 상황판.** 벽 화면·두 번째 모니터용. **스크롤 없이 화면 높이에 꽉 맞춤**(넘치는 목록만 안에서 스크롤, 1100px 미만은 세로로 쌓임).
  - 맨 위: 상태 한 줄(통화 중, 대기·휴식, 변환 사용, 위험, 주의, 처리할 조치, 오늘 노출 합계, 오늘 통화, 시계)
  - 왼쪽: 팀별 좌석(칸 바탕 = 상담 상태, 굵은 테두리 = 위험: 고객 화남·1시간 노출 10분 초과는 빨강, 주의·노출 절반은 노랑) → 상담원 현황 표(위험한 순, 최근 1시간 노출 막대) → 최근 1시간 분 단위 노출 표(한 줄 = 상담원, 한 칸 = 1분, 한 색 5단계 진하기, 오른쪽 끝 1시간 합계. `GET /api/admin/minutes`)
  - 오른쪽: 실시간 알림 자리(화면을 연 뒤 들어온 알림 최근 30건, 협박은 빨간 줄, 20초 동안 "새" 표시, 바로 확인) → 보호 조치 대기열 표(확인·완료)
  - 알림은 떠다니는 팝업으로 띄우지 않는다(표를 가림). 팝업은 버튼 실패 같은 오류에만
  - 처리 안 한 조치는 칸 색에 넣지 않는다. 쌓이면 모든 칸이 빨개져 정말 위험한 사람을 못 찾는다. 칸·표에는 글자로만
- 상태 색은 `api.ts`의 `STATUS` 하나로 쓰고, 색만으로 알리지 않게 항상 글자(평온·주의·화남, 위험 이유)를 같이 붙인다.
- 모양: 서체 Pretendard(패키지로 넣어 인터넷 없이도 나옴), 공통 색·선은 `src/styles.css`의 변수. 숫자는 자릿수 맞춤(`.num`). 모서리 작게, 그림자·그라데이션 없음. 보라색(`--c-convert`)은 "변환 중" 표시에만 쓴다.
- 하루·주간 추이는 Grafana(분석 화면) 담당. 상황판에는 최근 1시간 분 단위 노출 표 하나만 둔다(선·막대 차트는 넣지 않음).

**기존 DB를 쓰던 사람:** 아직 실행하지 않은 `data-platform/db/migrations/`의 파일을 번호 순서로 실행한다. 방법은 [data-platform/README.md](../data-platform/README.md)의 "기존 DB 갱신".

## 디자인 작업 (Kafka·Flink 없이)

필요한 것: Docker Desktop(WSL 연동 켜기), Python 3.11+, Node 20+.

```bash
# 1. DB와 Grafana만 띄우고 가짜 7일치 데이터 넣기 (메모리 약 400MB)
cd data-platform
docker compose up -d postgres grafana
python3 db/seed/seed_fake.py | docker exec -i cushion-postgres psql -U cushion -d cushion -q

# 2. 백엔드 (다른 터미널)
cd dashboard
python3 -m venv .venv && .venv/bin/pip install -r api/requirements.txt
DASHBOARD_DEV=1 .venv/bin/uvicorn api.main:app --port 8000 --reload

# 3. 화면 (다른 터미널) → http://localhost:5173 , 파일을 저장하면 바로 반영
cd dashboard/web
npm install
npm run dev
```

| 고칠 곳 | 파일 |
|---|---|
| 상담원 화면 | `web/src/pages/AgentPage.tsx` |
| 관리자 알림·현황 | `web/src/pages/AdminPage.tsx` |
| 상단 메뉴·색·글꼴 | `web/src/App.tsx`, `web/src/main.tsx` |
| Grafana 패널 | 화면에서 고친 뒤 **Share → Export → JSON**으로 `grafana/dashboards/cushion-ops.json` 덮어쓰기 (안 하면 저장소에 안 남음) |

- Kafka 없이 띄우면 화면은 다 보이고, 상담원 버튼(신고·설정)만 503이 난다.
- **가짜 알림으로 알림 띠·토스트 보기** (`DASHBOARD_DEV=1`일 때만): `curl -X POST "localhost:8000/api/dev/alert?agent_id=agent-001&rule=threat"` (rule: `exposure_10m`, `exposure_daily`, `report`, `termination`, `threat`)
- **가짜 자막 보기** (`DASHBOARD_DEV=1`, 그 상담원이 통화 중일 때): `curl -X POST "localhost:8000/api/dev/transcript?agent_id=agent-001&text=배송이%20늦어요&abuse=profanity"` (abuse 생략 = 보통 말, `profanity`, `threat`)
- 기존 Kafka에는 자막 토픽을 한 번 만든다: `docker exec cushion-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --if-not-exists --topic call.transcript --partitions 3 --config retention.ms=86400000`
- Grafana 편집 로그인: `admin` / `cushion_dev` (보기는 로그인 없이).

## 전체 실행 (알림까지 실시간)

```bash
cd data-platform
docker compose up -d --build                     # PostgreSQL·Kafka·Flink·Grafana
python3 db/seed/seed_fake.py --agents-only | docker exec -i cushion-postgres psql -U cushion -d cushion -q
docker compose run --rm flink-sql
KAFKA_BOOTSTRAP=localhost:9092 python3 ../engine/sim/call_simulator.py --agents 12 --minutes 15 --hot agent-001
```
그다음 위 2·3번(백엔드·화면). `agent-001`은 화난 고객만 받아 최근 1시간 노출이 10분을 넘으면 휴식 권고 알림이 뜬다(약 10분 뒤. `--minutes`를 15 이상으로 준다).

## 주소·포트

| 무엇 | 이 PC에서 | 비고 |
|---|---|---|
| PostgreSQL | `localhost:5433` | 5432가 아님(Windows에 PostgreSQL이 깔려 있으면 5432를 이미 씀). 계정 `cushion`/`cushion_dev`(로컬 개발용) |
| Kafka | `localhost:9092` | |
| 백엔드 | `localhost:8000` | 빌드된 화면(`web/dist`)도 같이 제공 |
| 화면 개발 서버 | `localhost:5173` | `/api`, `/ws`는 8000으로 넘김 |
| Grafana | `localhost:3000` | |
| Flink 화면 | `localhost:8081` | |

모든 포트는 `127.0.0.1`에만 열려 **그 PC에서만** 접속된다. 각자 자기 PC에서 띄워 작업한다.

## AI 도구로 작업할 때 (Claude Code·Cursor·Copilot 등에 이 절을 그대로 주면 됨)

**맡은 일:** `dashboard/web`(React 화면)과 `dashboard/grafana`(분석 화면)의 디자인·사용성 개선. 데이터 구조와 백엔드 동작은 바꾸지 않는다.

**먼저 읽을 것:** 이 README → `web/src/api.ts`(화면이 받는 데이터 타입·호출 함수 전부) → 고칠 페이지 파일 하나.

**구조**
- `web/src/main.tsx`: Mantine 테마(실행 색 `blue`, 서체 Pretendard, 작은 모서리)·알림 위치. 공통 색·선은 `web/src/styles.css` 변수.
- `web/src/App.tsx`: 상단 메뉴. 페이지 전환은 주소 끝 `#agent` / `#admin`.
- `web/src/pages/*.tsx`: 상담원 화면과 관리자 화면. 각 페이지가 `api.ts`의 함수로 데이터를 받는다.
- `web/src/api.ts`: 타입(`Me`, `LiveRow`, `ProtectionRow`, `Alert`), 백엔드 호출, 알림 WebSocket, 한글 라벨(`RULE_LABEL`, `KIND_LABEL`, `VOICES`).
- UI 라이브러리: Mantine 7 (`@mantine/core`, `@mantine/notifications`, `@mantine/hooks`). 차트가 필요하면 `@mantine/charts`(Recharts 기반)를 추가한다.

**지킬 것**
1. 화면 글자는 한국어. 쉬운 말로(예: "baseline" 대신 "평소 목소리").
2. `api.ts`의 타입·필드 이름을 바꾸지 않는다. 백엔드(`api/main.py`)와 DB 뷰(`data-platform/db/sql/02_views.sql`)가 그 이름으로 준다. 필요한 데이터가 없으면 직접 만들지 말고 담당자에게 요청한다.
3. 화면에서 DB에 직접 쓰거나 SQL을 부르지 않는다. 데이터는 `api.ts` 함수로만.
4. 상담원 화면은 통화 중에 보는 화면이다. 큰 글자, 한눈에 보이는 상태, 깜빡임·소리 같은 자극 최소화.
5. 분노 점수 기준: 0.7 이상 화남(빨강), 0.4 이상 주의(노랑), 그 아래 평온(초록). `api.ts`의 `angerLevel` 한 곳과 `AdminPage`의 `risk`에 있다. 바꾸면 두 곳 다.
6. 새 패키지는 꼭 필요할 때만. `node_modules/`, `dist/`, `.venv/`는 커밋하지 않는다(.gitignore에 있음).
7. 녹음·음성 파일, 실제 상담원 이름·통화 내용은 저장소에 넣지 않는다. 화면 예시는 가짜 데이터(`seed_fake.py`)만.

**작업 순서**
1. 위 "디자인 작업" 절대로 DB·Grafana·백엔드(`DASHBOARD_DEV=1`)·`npm run dev`를 띄운다.
2. 고친다. 알림 띠·토스트는 `curl -X POST "localhost:8000/api/dev/alert?agent_id=agent-001&rule=threat"`로 확인.
3. 끝나면 반드시 `cd dashboard/web && npm run build`가 에러 없이 끝나는지 확인(타입 검사 포함).
4. 브랜치를 새로 만들어(`design/...`) PR로 올린다. main에 바로 push하지 않는다.

**Grafana 패널을 고칠 때:** `grafana/dashboards/cushion-ops.json`을 직접 고치거나, 화면에서 고친 뒤 JSON으로 내보내 덮어쓴다. 쿼리는 `mart_*` 뷰만 쓴다(Grafana 계정은 읽기 전용이라 다른 테이블은 권한 오류). 데이터 원본 uid는 `cushion-pg`. 파일을 저장하면 Grafana가 10초 안에 다시 읽는다(브라우저 새로 고침).

**자주 나는 문제**
- 화면이 "불러오지 못했습니다": 백엔드(8000)가 꺼졌거나 DB가 안 떠 있음 → `curl localhost:8000/api/health`.
- 백엔드가 DB 연결 시간 초과: DB 포트는 **5433**. 5432로 접속하면 Windows의 다른 PostgreSQL에 붙는다.
- 상담원 화면 숫자가 다 0·"대기": 가짜 데이터는 지난 통화라 실시간 값이 없다. 움직이는 값을 보려면 "전체 실행" 절의 시뮬레이터를 돌린다(Kafka·Flink 필요).
- 신고·설정 버튼이 503: Kafka 없이 띄워서 정상. 디자인만 볼 때는 무시.

## 남은 것

- 검증 실험(체감 스트레스, 버튼식·자동식 비교)은 이 폴더에서 따로 관리 예정.
- 로그인·권한: 지금은 상담원을 화면에서 고른다(시연용). 실제 도입 시에는 로그인한 상담원으로 고정해야 한다.
