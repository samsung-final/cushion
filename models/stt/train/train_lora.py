"""Whisper large-v3-turbo LoRA 미세조정 (RTX 3050 8GB 기준).

- 입력 창 15초(whisper_short.shorten): 30초 창은 이 GPU에서 묶음 2개도 메모리가 넘쳐 9배 느림(12/14 측정).
- 기본 가중치는 fp16으로 얼리고, LoRA(r=32, q·k·v·out·fc1·fc2, 인코더·디코더 모두)만 fp32로 학습. 묶음 2 x 누적 8 = 16.
- 학습률 STT_LR(기본 3e-4), 앞 200걸음 데우기 후 0까지 직선으로 줄임. 500걸음마다 dev CER을 재고 어댑터·옵티마이저를 저장
  (같은 명령을 다시 돌리면 마지막 저장에서 이어서 학습). dev CER이 가장 낮은 어댑터는 best/에 따로 둔다.
사용법: python -I -X utf8 train_lora.py <실행 이름> [에포크 수, 기본 1] [학습 목록 이름, 기본 train → D:/stt_cache/train/<이름>.csv]
출력: D:/stt_cache/ckpt/<실행 이름>/{last,best}/, train.log
"""
import csv, json, os, random, sys, time
import numpy as np, soundfile as sf, torch, torchaudio.functional as AF
from torch.utils.data import DataLoader, Dataset
from transformers import WhisperForConditionalGeneration, WhisperProcessor
from peft import LoraConfig, PeftModel, get_peft_model

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import cer, norm
from whisper_short import shorten

NAME = "openai/whisper-large-v3-turbo"
SEC, BS, ACC, WARM, EVAL_EVERY = 15, 2, 8, 200, 500
LR = float(os.environ.get("STT_LR", "3e-4"))  # r1 3e-4: 500걸음에 571 dev가 9.4→12.3%로 나빠져 r2는 1e-4
proc = WhisperProcessor.from_pretrained(NAME, language="korean", task="transcribe")
proc.tokenizer.set_prefix_tokens(language="korean", task="transcribe", predict_timestamps=False)
START = proc.tokenizer.convert_tokens_to_ids("<|startoftranscript|>")


def load16(path, sr):
    x, s = sf.read(path, dtype="float32")
    if x.ndim > 1:
        x = x.mean(1)
    return AF.resample(torch.from_numpy(x), s, 16000).numpy() if s != 16000 else x


class DS(Dataset):
    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        x = load16(r["path"], int(r["sr"]))
        if str(r.get("phone", "0")) == "1":  # 넓은 대역 녹음(71320)은 전화처럼 8kHz로 깎았다가 되돌림
            x = AF.resample(AF.resample(torch.from_numpy(x), 16000, 8000), 8000, 16000).numpy()
        f = proc.feature_extractor(x, sampling_rate=16000, return_tensors="np").input_features[0][:, : SEC * 100]
        return torch.from_numpy(f), proc.tokenizer(r["text"]).input_ids


def collate(b):
    f = torch.stack([x for x, _ in b]).half()
    n = max(len(y) for _, y in b)
    lab = torch.full((len(b), n), -100, dtype=torch.long)
    for i, (_, y) in enumerate(b):
        lab[i, : len(y)] = torch.tensor(y)
    if (lab[:, 0] == START).all():  # 디코더가 시작 토큰을 스스로 앞에 붙이므로 정답에서는 뺀다
        lab = lab[:, 1:]
    return f, lab


# Windows는 DataLoader 보조 프로세스가 이 파일을 다시 불러오므로, 학습 본체는 main 안에 둔다.
def main():
    RUN = sys.argv[1]
    EPOCHS = float(sys.argv[2]) if len(sys.argv) > 2 else 1
    TRAIN = sys.argv[3] if len(sys.argv) > 3 else "train"
    OUT = f"D:/stt_cache/ckpt/{RUN}"
    os.makedirs(OUT, exist_ok=True)
    LOG = open(f"{OUT}/train.log", "a", encoding="utf-8")


    def log(*a):
        s = time.strftime("[%m-%d %H:%M:%S] ") + " ".join(map(str, a))
        print(s, flush=True); LOG.write(s + "\n"); LOG.flush()


    rows = lambda n: list(csv.DictReader(open(f"D:/stt_cache/train/{n}.csv", encoding="utf-8-sig")))
    train, dev = rows(TRAIN), rows("dev")
    if os.environ.get("STT_DEV_EXTRA"):          # 예: dev_team (src=팀) → dev CER에 칸 하나 더, best는 모든 칸 평균으로 고름
        dev += rows(os.environ["STT_DEV_EXTRA"])
    SRCS = sorted({r["src"] for r in dev})

    base = WhisperForConditionalGeneration.from_pretrained(NAME, dtype=torch.float16).cuda()
    shorten(base, SEC)
    assert base.config.decoder_start_token_id == START
    base.config.use_cache = False
    base.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    base.enable_input_require_grads()
    if os.path.exists(f"{OUT}/last/adapter_config.json"):
        model = PeftModel.from_pretrained(base, f"{OUT}/last", is_trainable=True)
        state = json.load(open(f"{OUT}/last/state.json"))
    elif os.environ.get("STT_INIT"):             # 다른 실행의 어댑터(예: r2 best)에서 출발, 걸음·옵티마이저는 새로
        model = PeftModel.from_pretrained(base, os.environ["STT_INIT"], is_trainable=True)
        state = {"step": 0, "best": None, "init": os.environ["STT_INIT"]}
    else:
        model = get_peft_model(base, LoraConfig(r=32, lora_alpha=64, lora_dropout=0.05,
                                                target_modules=["q_proj", "k_proj", "v_proj", "out_proj", "fc1", "fc2"]))
        state = {"step": 0, "best": None}
    for p in model.parameters():
        if p.requires_grad:
            p.data = p.data.float()
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=LR, weight_decay=0.0)
    scaler = torch.amp.GradScaler("cuda")
    if state["step"]:
        o = torch.load(f"{OUT}/last/opt.pt", weights_only=False)
        opt.load_state_dict(o["opt"]); scaler.load_state_dict(o["scaler"])
    TOTAL = int(len(train) * EPOCHS / (BS * ACC))
    for g in opt.param_groups:
        g.setdefault("initial_lr", LR)  # 이어서 학습할 때 LambdaLR가 요구함
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1, (s + 1) / WARM) * max(0.0, 1 - s / TOTAL), last_epoch=state["step"] - 1)
    log(f"시작 걸음 {state['step']}/{TOTAL}, 학습 {len(train)} dev {len(dev)}, 학습 매개변수 {sum(p.numel() for p in params) / 1e6:.1f}M")


    @torch.no_grad()
    def evaluate():
        model.eval(); base.config.use_cache = True
        res = {}
        for src in SRCS:
            rs = [r for r in dev if r["src"] == src]
            pairs = []
            for i in range(0, len(rs), 8):
                b = rs[i:i + 8]
                f = torch.stack([DS(b)[j][0] for j in range(len(b))]).half().cuda()
                with torch.autocast("cuda", dtype=torch.float16):
                    out = model.generate(input_features=f, language="ko", task="transcribe", max_new_tokens=200)
                for r, h in zip(b, proc.batch_decode(out, skip_special_tokens=True)):
                    pairs.append((norm(r["text"]), norm(h)))
            res[src] = cer(pairs)
        model.train(); base.config.use_cache = False
        return res


    def save(tag, extra=None):
        d = f"{OUT}/{tag}"
        model.save_pretrained(d)
        if tag == "last":
            torch.save({"opt": opt.state_dict(), "scaler": scaler.state_dict()}, f"{d}/opt.pt")
        json.dump({**state, **(extra or {})}, open(f"{d}/state.json", "w"))


    if state["step"] == 0:
        r0 = evaluate(); log("학습 전 dev CER", {k: round(100 * v, 2) for k, v in r0.items()})
    order = list(range(len(train)))
    random.Random(0).shuffle(order)
    order = (order * int(np.ceil(EPOCHS)))[: TOTAL * BS * ACC]
    start = state["step"] * BS * ACC
    dl = DataLoader(DS([train[i] for i in order[start:]]), batch_size=BS, collate_fn=collate, num_workers=2, persistent_workers=True)
    model.train()
    t0, run_loss, k = time.time(), 0.0, 0
    for f, lab in dl:
        with torch.autocast("cuda", dtype=torch.float16):
            loss = model(input_features=f.cuda(), labels=lab.cuda()).loss / ACC
        scaler.scale(loss).backward()
        run_loss += loss.item(); k += 1
        if k % ACC:
            continue
        scaler.unscale_(opt); torch.nn.utils.clip_grad_norm_(params, 1.0)
        scaler.step(opt); scaler.update(); opt.zero_grad(set_to_none=True); sched.step()
        state["step"] += 1
        if state["step"] % 50 == 0:
            log(f"걸음 {state['step']}/{TOTAL} 손실 {run_loss / 50:.4f} 학습률 {sched.get_last_lr()[0]:.2e} {(time.time() - t0) / 50:.2f}초/걸음")
            run_loss, t0 = 0.0, time.time()
        if state["step"] % EVAL_EVERY == 0 or state["step"] == TOTAL:
            r = evaluate(); avg = sum(r.values()) / len(r)
            log(f"걸음 {state['step']} dev CER", {k2: round(100 * v, 2) for k2, v in r.items()})
            if state["best"] is None or avg < state["best"]:
                state["best"] = avg; save("best", {"dev": r})
            save("last"); t0 = time.time()
    log("끝", state)


if __name__ == "__main__":
    main()
