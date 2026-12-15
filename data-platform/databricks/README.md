# Databricks 모델 운영 (모델 지표 → 모델 대시보드)

사내(노트북)에서 클라우드로 나가는 것은 **모델 버전 단위 숫자뿐**이다(상담원·통화 ID, 시각별 기록, 음성 없음. `docs/architecture.md` 4.8절).

```
PostgreSQL ─ export_model_metrics.py ─▶ /Volumes/workspace/cushion/metrics_in/cushion_metrics_*.csv
                                        ─▶ metrics_bronze (올라온 그대로 + 파일·시각, COPY INTO: 이미 읽은 파일은 다시 안 읽음)
                                        ─▶ metrics_gold   (날짜·모델 조합·run_mode마다 마지막으로 내보낸 값)
                                        ─▶ 대시보드 "쿠션 모델 성능"
```

## 처음 한 번

```bash
# CLI 설치(sudo 없이 ~/.local/bin) 뒤 로그인
databricks auth login --host https://<작업공간>.cloud.databricks.com
# 스키마·지표 볼륨
databricks schemas create cushion workspace
databricks volumes create workspace cushion metrics_in MANAGED
# 작업·대시보드 배포 (이 폴더에서)
cd data-platform/databricks && databricks bundle deploy
```

## 지표 올리기

```bash
python3 data-platform/metrics/export_model_metrics.py --dry-run            # 올리지 않고 표만
python3 data-platform/metrics/export_model_metrics.py --days 7 --run-job   # 최근 7일 올리고 Bronze → Gold 작업 실행
```

- 묶음 = (서울 날짜, 판별기·변환·보코더·욕설 필터 버전, run_mode). 통화 20건 미만 묶음은 숫자가 흔들려 뺀다(`--min-calls`)
- 같은 날을 다시 올려도 된다. Bronze에는 쌓이고, Gold는 가장 늦게 내보낸 값만 쓴다
- `run_mode = replay`(가상 통화 생성기)는 대시보드에 "(시연 데이터)"로 따로 표시된다

| 지표 | 뜻 |
|---|---|
| `wrong_conversion_rate` | 상담원이 "잘못 바뀜"을 누른 통화 비율 (판별기 오탐) |
| `wrong_mute_rate` | "잘못 가림"을 누른 통화 비율 (욕설 필터 오탐) |
| `wrong_threat_rate` | 협박 알림이 잘못됐다고 누른 통화 비율 |
| `report_rate` | 상담원이 폭언 신고한 통화 비율 |
| `warned_termination_rate` | 경고 후 종료한 통화 비율 |
| `mutes_per_hour`, `threats_per_hour` | 통화 1시간당 욕설 묵음·협박 감지 횟수 |
| `anger_ratio` | 말한 시간 중 화남으로 본 비율 |
| `conversion_applied_ratio` | 화남 중 실제로 변환한 비율 |
| `agent_off_ratio` | 화남 중 상담원이 변환을 꺼 둔 비율 |
| `latency_avg_ms`, `slow_segment_ratio` | 0.24초 조각 처리 시간 평균, 240ms를 넘긴 조각 비율 |
| `stats_coverage` | 위 다섯 값의 근거인 조각 집계(`call_stats`)가 있는 통화 비율 |

조각 단위 값은 Flink가 통화마다 모아 `call_stats`에 쓴 것을 쓴다(`db/sql/06_call_stats.sql`). 이 테이블이 생기기 전 통화는 `stats_coverage`가 0이고 비율 칸이 비어 있다.

## 파일

| 파일 | 내용 |
|---|---|
| `databricks.yml` | 배포 묶음 설정(대상 dev, 웨어하우스 "Serverless Starter Warehouse") |
| `resources/model_metrics.job.yml` | 작업: 노트북 하나, 서버리스, 일정 없음(지표를 올릴 때 `--run-job`으로 실행) |
| `src/model_metrics.sql` | Bronze 만들기·COPY INTO·Gold 만들기 |
| `resources/model_metrics.dashboard.yml`, `src/model_metrics.lvdash.json` | 대시보드 |

- 위치는 `workspace.cushion` 고정(Free Edition 기본 카탈로그)
- 볼륨 안의 다른 CSV(예: 연습 파일)는 읽지 않는다(`cushion_metrics_*.csv`만)
- 지우기: `databricks bundle destroy` (테이블·볼륨은 남음. 필요하면 `DROP TABLE workspace.cushion.metrics_bronze` 등)
