"""모델 버전을 MLflow(Databricks Unity Catalog)에 등록하고, 사내 가중치가 등록된 것과 같은지 확인한다.

models.json의 버전마다 성능·설정·가중치 sha256을 기록하고 @prod 별칭을 붙인다.
가중치 파일은 upload_weights가 true인 것만 올린다. AI Hub 데이터·팀 녹음으로 학습한 가중치는 사내에만 둔다(이슈 #9).

예)
  python data-platform/model_registry/registry.py register          # 바뀐 버전만 등록
  python data-platform/model_registry/registry.py check             # 이 PC의 가중치 = @prod 버전인지(다르면 종료 코드 1)
  python data-platform/model_registry/registry.py pull denoise      # 올라간 가중치 내려받기
환경 변수: MLFLOW_TRACKING_URI(기본 databricks. 시험은 sqlite:///파일), DATABRICKS_CONFIG_PROFILE
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile

import mlflow
import pandas as pd
from mlflow.exceptions import MlflowException
from mlflow.models import infer_signature

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SCHEMA = "workspace.cushion"
EXPERIMENT = "/Shared/cushion-models"
MODELS = json.load(open(os.path.join(HERE, "models.json"), encoding="utf-8"))


def full(name):
    return f"{SCHEMA}.{name}"


def path_of(m):
    return os.path.join(ROOT, os.path.expanduser(m["weights"]))


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prod(client, name):
    """@prod 버전. 아직 등록하지 않았으면 None(권한·연결 오류는 그대로 낸다)."""
    try:
        return client.get_model_version_by_alias(full(name), "prod")
    except MlflowException as e:
        # Databricks는 NOT_FOUND 계열, 로컬 저장소는 별칭이 없을 때 INVALID_PARAMETER_VALUE
        if "NOT_FOUND" in e.error_code or "DOES_NOT_EXIST" in e.error_code or "alias" in str(e).lower():
            return None
        raise


def register(client):
    missing = [m["weights"] for m in MODELS.values() if not os.path.exists(path_of(m))]
    if missing:
        sys.exit("가중치가 없어 등록하지 않음: " + ", ".join(missing))
    todo = {}
    for name, m in MODELS.items():
        manifest = {"name": name, **m, "sha256": sha256(path_of(m)), "bytes": os.path.getsize(path_of(m))}
        digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:16]
        v = prod(client, name)
        if v and v.tags.get("manifest") == digest:
            print(f"그대로  {name:9} {m['version_id']} (v{v.version})")
        else:
            todo[name] = (manifest, digest)
    if not todo:
        return
    mlflow.set_experiment(EXPERIMENT)
    example = pd.DataFrame({"query": ["info"]})
    signature = infer_signature(example, pd.DataFrame({"manifest": ["{}"]}))
    # 바깥 실행 하나 = 엔진에 함께 쓰는 버전 조합, 안쪽 실행 = 모델 하나
    with mlflow.start_run(run_name="engine-set"):
        mlflow.log_params({name: m["version_id"] for name, m in MODELS.items()})
        for name, (man, digest) in todo.items():
            with mlflow.start_run(run_name=man["version_id"], nested=True), tempfile.TemporaryDirectory() as d:
                mlflow.log_params({**man["params"], "version_id": man["version_id"], "sha256": man["sha256"]})
                mlflow.log_metrics(man["metrics"])
                p = os.path.join(d, "manifest.json")
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(man, f, ensure_ascii=False, indent=2)
                artifacts = {"manifest": p}
                if man["upload_weights"]:
                    artifacts["weights"] = path_of(man)
                info = mlflow.pyfunc.log_model(
                    name="model", python_model=os.path.join(HERE, "manifest_model.py"), artifacts=artifacts,
                    signature=signature, pip_requirements=[f"mlflow=={mlflow.__version__}", "pandas"],
                    registered_model_name=full(name))
                v = str(info.registered_model_version)
                for k, val in {"version_id": man["version_id"], "sha256": man["sha256"], "manifest": digest,
                               "weights": "registry" if man["upload_weights"] else "internal"}.items():
                    client.set_model_version_tag(full(name), v, k, val)
                client.update_model_version(full(name), v, man["description"])
                client.set_registered_model_alias(full(name), "prod", v)   # 다 끝난 뒤에만 옮긴다
            print(f"등록    {name:9} {man['version_id']} (v{v}, 가중치 {'올림' if man['upload_weights'] else '사내 보관'})")


def check(client):
    ok = True
    for name, m in MODELS.items():
        v, p = prod(client, name), path_of(m)
        if v is None:
            state = "등록 안 됨"
        elif not os.path.exists(p):
            state = f"파일 없음: {m['weights']}"
        else:
            state = "같음" if sha256(p) == v.tags["sha256"] else "다름"
        ok &= state == "같음"
        now = f"{v.tags['version_id']} (v{v.version})" if v else "-"
        print(f"{state}  {name:9} @prod = {now}")
    return ok


def pull(client, name):
    v = prod(client, name)
    if v is None or v.tags.get("weights") != "registry":
        sys.exit(f"{name}: 등록된 가중치 파일이 없음(사내 보관 모델은 팀 안에서 전달)")
    dst = path_of(MODELS[name])
    with tempfile.TemporaryDirectory() as d:
        got = mlflow.artifacts.download_artifacts(f"models:/{full(name)}/{v.version}", dst_path=d)
        src = os.path.join(got, "artifacts", os.path.basename(dst))
        if sha256(src) != v.tags["sha256"]:
            sys.exit(f"{name}: 받은 파일의 sha256이 등록 값과 다름")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    print(f"받음    {name} {v.tags['version_id']} → {dst}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["register", "check", "pull"])
    ap.add_argument("name", nargs="?", choices=list(MODELS), help="pull에서 받을 모델")
    a = ap.parse_args()
    if a.command == "pull" and not a.name:
        ap.error("pull에는 모델 이름이 필요함")
    uri = os.environ.get("MLFLOW_TRACKING_URI", "databricks")
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri("databricks-uc" if uri.startswith("databricks") else uri)
    client = mlflow.MlflowClient()
    if a.command == "register":
        register(client)
    elif a.command == "check":
        sys.exit(0 if check(client) else 1)
    else:
        pull(client, a.name)


if __name__ == "__main__":
    main()
