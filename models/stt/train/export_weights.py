"""학습한 LoRA(peft 폴더) → 엔진용 가중치 하나(stt-v1.pt). 엔진은 peft 없이 이 파일로 W += B·A·(alpha/r)를 한다.
실행: python -I export_weights.py <peft 폴더> <출력 .pt> <버전>   예) D:/stt_cache/ckpt/r3/best data/models/stt/stt-v1.pt stt-v1
"""
import hashlib
import json
import os
import sys

import torch
from safetensors import safe_open

src, out, ver = sys.argv[1:4]
cfg = json.load(open(os.path.join(src, "adapter_config.json"), encoding="utf-8"))
assert cfg["peft_type"] == "LORA" and not cfg["use_rslora"] and not cfg["use_dora"] and not cfg["fan_in_fan_out"]
f = safe_open(os.path.join(src, "adapter_model.safetensors"), "pt")
lora = {}
for k in f.keys():
    if k.endswith(".lora_A.weight"):
        name = k[len("base_model.model."):-len(".lora_A.weight")]
        lora[name] = (f.get_tensor(k), f.get_tensor(k.replace(".lora_A.", ".lora_B.")))
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
torch.save(dict(version=ver, base=cfg["base_model_name_or_path"], r=cfg["r"], alpha=cfg["lora_alpha"], lora=lora), out)
print(out, len(lora), "개 층,", round(os.path.getsize(out) / 2**20, 1), "MB, sha256", hashlib.sha256(open(out, "rb").read()).hexdigest())
