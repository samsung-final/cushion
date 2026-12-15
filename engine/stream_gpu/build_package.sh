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
mkdir -p "$O/kws"; cp "$ROOT/models/kws/kws_stream.py" "$O/kws/"   # 욕설 묵음·협박 알림(CUSHION_ALL=1일 때 씀)
KWV=kws-v12.1   # 욕설 필터 버전(kws_stream.py의 VERSION과 같게). 가중치(670MB)는 git에 없고 팀 안에서 받음
KWW=${KWS_WEIGHTS:-$ROOT/data/models/kws/$KWV.pt}
if [ -f "$KWW" ]; then cp "$KWW" "$O/kws/$KWV.pt"; else echo "알림: 욕설 필터 가중치 $KWW 가 없어 묶음에서 CUSHION_ALL=1을 쓸 수 없음"; fi
mkdir -p "$O/denoise"; cp "$ROOT/models/denoise/denoise_stream.py" "$O/denoise/"   # 잡음 제거(DENOISE=1일 때만 씀)
DNV=denoise-v3   # 잡음 제거 버전(denoise_stream.py의 Denoiser.WEIGHTS와 같게). 가중치(5.6MB)는 git에 없고 팀 안에서 zip으로 받음
DNW=${DN_WEIGHTS:-$ROOT/data/models/denoise/$DNV.pt}
if [ -f "$DNW" ]; then cp "$DNW" "$O/denoise/$DNV.pt"; else echo "알림: 잡음 제거 가중치 $DNW 가 없어 묶음에서 DENOISE=1을 쓸 수 없음"; fi
mkdir -p "$O/stt"; cp "$ROOT/models/stt/stt_stream.py" "$ROOT/models/stt/requirements-extra.txt" "$O/stt/"   # 통화 받아 적기(STT=1일 때만 씀)
STV=stt-v1   # 받아 적기 버전(stt_stream.py의 SttStream.WEIGHTS와 같게). 가중치(106MB)는 git에 없고 팀 안에서 zip으로 받음
STW=${STT_WEIGHTS:-$ROOT/data/models/stt/$STV.pt}
if [ -f "$STW" ]; then cp "$STW" "$O/stt/$STV.pt"; else echo "알림: 받아 적기 가중치 $STW 가 없어 STT=1이면 원래 Whisper로 받아 적음"; fi
WSP=$ROOT/data/models/stt/whisper-large-v3-turbo   # 원래 Whisper(1.6GB): 시연 PC가 켤 때 인터넷에서 받지 않게 묶음에 넣음. 없으면 여기서 한 번 받음
if [ ! -f "$WSP/model.safetensors" ]; then
  python3 -c "import sys; from huggingface_hub import snapshot_download as d; d('openai/whisper-large-v3-turbo', local_dir=sys.argv[1], allow_patterns=['*.json', '*.txt', 'model.safetensors'])" "$WSP" \
    || echo "알림: Whisper를 받지 못해 묶음에서 STT=1을 쓸 수 없음(pip install huggingface_hub 후 다시)"
fi
if [ -f "$WSP/model.safetensors" ]; then cp -r "$WSP" "$O/stt/"; fi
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
