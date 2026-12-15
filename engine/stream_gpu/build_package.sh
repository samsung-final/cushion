#!/usr/bin/env bash
# 그래픽카드 PC용 실시간 변환 패키지 만들기(WSL/리눅스에서 실행).
# 코드(이 폴더) + 화면(models/evc/demo_stream.py의 PAGE) + 변환 모델·평균 시작값·목소리 재료(pool.pt) + kNN-VC 코드를 한 폴더로 모은다.
# 모델·목소리 재료(.pt)는 git에 없으므로 이 컴퓨터의 data/ 에서 가져온다. WavLM·보코더 가중치는 처음 실행 때 내려받는다.
# 사용: bash engine/stream_gpu/build_package.sh [출력 폴더, 기본 ./cushion_gpu_stream]
set -e
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../.." && pwd); O=$(realpath -m "${1:-cushion_gpu_stream}")
HUB=${KNNVC_HUB:-$HOME/.cache/torch/hub/bshall_knn-vc_master}
rm -rf "$O"; mkdir -p "$O/models" "$O/voices" "$O/knnvc"
cp "$HERE/server.py" "$HERE/실행.bat" "$HERE/읽어주세요.txt" "$O/"
cp "$ROOT/engine/events.py" "$O/"   # 통합 시연에서 KAFKA_BOOTSTRAP을 주면 이벤트를 보낸다
mkdir -p "$O/denoise"; cp "$ROOT/models/denoise/denoise_stream.py" "$O/denoise/"   # 잡음 제거(DENOISE=1일 때만 씀)
DNV=denoise-v3   # 잡음 제거 버전(denoise_stream.py의 Denoiser.WEIGHTS와 같게). 가중치(5.6MB)는 git에 없고 팀 안에서 zip으로 받음
DNW=${DN_WEIGHTS:-$ROOT/data/models/denoise/$DNV.pt}
if [ -f "$DNW" ]; then cp "$DNW" "$O/denoise/$DNV.pt"; else echo "알림: 잡음 제거 가중치 $DNW 가 없어 묶음에서 DENOISE=1을 쓸 수 없음"; fi
python3 - "$ROOT/models/evc/demo_stream.py" "$O/page.html" <<'PY'
import ast, sys
src = open(sys.argv[1], encoding="utf-8").read()
page = next(n.value.value for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "PAGE")
open(sys.argv[2], "w", encoding="utf-8").write(page)
PY
cp "$ROOT/data/models/converter_ko_team2/converter_ko.pt" "$ROOT/data/team_rec/prior_mean.pt" "$O/models/"
cp "$ROOT/data/models/judge3/judge3_full.pt" "$O/models/"   # 감정 판별기(통합 시연 CUSHION_ALL=1에서만 씀, 64KB)
for k in kim choi bang cha tts_m tts_f; do [ -f "$ROOT/data/team_rec/${k}_voice/pool.pt" ] && cp "$ROOT/data/team_rec/${k}_voice/pool.pt" "$O/voices/$k.pt"; done
cp "$HUB/hubconf.py" "$HUB/matcher.py" "$HUB/knnvc_utils.py" "$HUB/LICENSE" "$O/knnvc/"
cp -r "$HUB/hifigan" "$HUB/wavlm" "$O/knnvc/"; find "$O/knnvc" -name __pycache__ -prune -exec rm -rf {} +
echo "완료: $O (목소리 재료: $(ls "$O/voices" | tr '\n' ' '))"
