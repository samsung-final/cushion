# 모델 등록 (MLflow, Databricks Unity Catalog)

엔진이 쓰는 모델 6개(판별기, 변환, 보코더, 욕설 필터, 받아 적기, 잡음 제거)의 버전을 `workspace.cushion.<모델>`에 등록한다. 버전마다 성능 수치, 설정, 가중치 sha256을 남기고 지금 쓰는 버전에 `@prod` 별칭을 붙인다.

**가중치 파일은 잡음 제거(`denoise`)만 올린다.** 공개 자료로만 학습해서다. 나머지는 AI Hub 데이터와 팀 녹음으로 학습했거나(이용 약관 확인 중, [#9](https://github.com/samsung-final/cushion/issues/9)) 공개 저장소에서 받는 것이라, sha256만 등록하고 파일은 올리지 않는다.

```bash
python3 -m venv .venv && .venv/bin/pip install -r data-platform/model_registry/requirements.txt
databricks auth login --host https://<작업공간>.cloud.databricks.com --profile DEFAULT
export DATABRICKS_CONFIG_PROFILE=DEFAULT

.venv/bin/python data-platform/model_registry/registry.py register       # 바뀐 버전만 등록하고 @prod를 옮김
.venv/bin/python data-platform/model_registry/registry.py check          # 이 PC의 가중치가 @prod 버전과 같은지
.venv/bin/python data-platform/model_registry/registry.py pull denoise   # 올라간 가중치 내려받기(sha256 확인)
```

- **새 버전 등록:** 가중치를 `data/models/`에 두고 `models.json`의 버전·수치를 고친 뒤 `register`. 수치는 각 모델 README에서 옮겨 적은 값이고, 이 코드가 다시 재지는 않는다
- **되돌리기:** Databricks의 모델 화면에서 `@prod` 별칭을 이전 버전으로 옮긴다. 엔진은 별칭을 읽지 않으므로 가중치 파일도 직접 되돌리고 묶음을 다시 만든다
- 등록된 모델을 불러 `predict`하면 음성 처리 대신 등록 정보가 나온다. 추론은 사내 엔진만 한다
- 등록은 모델 하나에 1분 남짓 걸린다. 중간에 끊겨도 다시 `register`하면 남은 것만 이어서 한다
- 실험 기록 위치는 `/Shared/cushion-models`. 바깥 실행의 설정값이 엔진에 함께 쓰는 버전 조합이다
- Databricks 없이 시험: `MLFLOW_TRACKING_URI=sqlite:////tmp/cushion_mlflow.db`를 앞에 붙인다

| 파일 | 내용 |
|---|---|
| `models.json` | 모델별 버전, 가중치 위치, 설정, 성능 수치 |
| `registry.py` | 등록·대조·내려받기 |
| `manifest_model.py` | 등록용 모델(등록 정보를 돌려줌) |
