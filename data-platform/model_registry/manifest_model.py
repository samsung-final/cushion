"""등록용 모델: 음성을 처리하지 않고 등록 정보(manifest.json)를 돌려준다. 실제 추론은 사내 엔진이 한다."""
import json

import mlflow
import pandas as pd


class Manifest(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        with open(context.artifacts["manifest"], encoding="utf-8") as f:
            self.text = json.dumps(json.load(f), ensure_ascii=False)

    def predict(self, context, model_input, params=None):
        return pd.DataFrame({"manifest": [self.text] * len(model_input)})


mlflow.models.set_model(Manifest())
