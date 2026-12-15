"""시험 세트(기본 set119) 발화를 공개 STT 모델 그대로(미세조정 없음) 받아 적어 D:/stt_cache/<세트>/hyp_<이름>.csv 로 저장.

이름: whisper_turbo (openai/whisper-large-v3-turbo, GPU fp16, 8k→16k 올림, language=ko) / whisper_guard (같은 모델 + 되풀이 막기)
      zipformer_int8 / zipformer_fp32 (k2-fsa 공식 변환본, KsponSpeech만 학습, CPU 4스레드,
      0.1초씩 흘려 넣는 실시간 방식, 8kHz 그대로 넣으면 sherpa가 16k로 바꿈)
      kang16 / kang32 (kangkyu 174M, KsponSpeech + AI Hub 109·132 약 6,500시간, int8, chunk 16(지연 0.32초)·32(0.64초))
처리 시간(초)도 함께 적어 실시간 배율(처리 시간 / 음성 길이)을 낸다.
사용법: python -I -X utf8 run_stt.py [--set=set571] whisper_turbo zipformer_int8 ...  /  --check <zipformer 이름>: k2 모델에 딸린 test_wavs 4개만 받아 적기
"""
import csv, glob, os, sys, time
import numpy as np, soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import norm

SET = "D:/stt_cache/" + (sys.argv.pop(1)[6:] if len(sys.argv) > 1 and sys.argv[1].startswith("--set=") else "set119")
HF = os.path.expanduser("~/.cache/huggingface/hub")
ZIP = glob.glob(f"{HF}/models--k2-fsa--sherpa-onnx-streaming-zipformer-korean-2024-06-16/snapshots/*")[0]
KANG = glob.glob(f"{HF}/models--kangkyu--icefall-asr-ko-streaming-zipformer-174m/snapshots/*")[0]
# 이름 -> (폴더, 파일 꼬리, 끝 여유 초). kangkyu 끝 여유는 모델 카드 기준(CHUNK x 0.04초).
ZCONF = {"zipformer_int8": (ZIP, "epoch-99-avg-1.int8", 0.66), "zipformer_fp32": (ZIP, "epoch-99-avg-1", 0.66),
         "kang16": (KANG, "epoch-99-avg-1-chunk-16-left-128.int8", 0.64),
         "kang32": (KANG, "epoch-99-avg-1-chunk-32-left-128.int8", 1.28)}


def zipformer(name):
    import sherpa_onnx
    d, s, pad = ZCONF[name]
    rec = sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=f"{d}/tokens.txt", encoder=f"{d}/encoder-{s}.onnx",
        decoder=f"{d}/decoder-{s}.onnx", joiner=f"{d}/joiner-{s}.onnx",
        num_threads=4, sample_rate=16000, feature_dim=80, decoding_method="greedy_search")

    def run(x, sr):
        st = rec.create_stream()
        step = int(0.1 * sr)
        for a in range(0, len(x), step):
            st.accept_waveform(sr, x[a:a + step])
            while rec.is_ready(st):
                rec.decode_stream(st)
        st.accept_waveform(sr, np.zeros(int(pad * sr), np.float32))  # 끝 여유(마지막 조각이 나오게)
        st.input_finished()
        while rec.is_ready(st):
            rec.decode_stream(st)
        return rec.get_result(st)
    return run


def whisper(guard=False, sec=None, lora=None):
    """guard: OpenAI whisper의 되풀이 막기. 출력의 gzip 압축률이 2.4를 넘으면(같은 말 반복) 온도 0.2~1.0으로 다시 뽑는다."""
    import gzip
    import torch, torchaudio.functional as AF
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    name = "openai/whisper-large-v3-turbo"
    proc = WhisperProcessor.from_pretrained(name)
    model = WhisperForConditionalGeneration.from_pretrained(name, torch_dtype=torch.float16).cuda().eval()
    if sec:
        from whisper_short import shorten
        shorten(model, sec)
    if lora:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, lora).merge_and_unload().half().eval()

    @torch.no_grad()
    def run(x, sr):
        y = AF.resample(torch.from_numpy(x), sr, 16000).numpy()
        if sec and len(y) > sec * 16000:  # 창보다 긴 음성은 같은 길이 조각으로 나눠 받아 적고 이어 붙인다
            k = int(np.ceil(len(y) / (sec * 16000)))
            step = int(np.ceil(len(y) / k))
            return " ".join(run_one(y[a:a + step]) for a in range(0, len(y), step))
        return run_one(y)

    @torch.no_grad()
    def run_one(y):
        f = proc(y, sampling_rate=16000, return_tensors="pt").input_features
        f = (f[..., : int(sec * 100)] if sec else f).cuda().half()
        out = model.generate(f, language="ko", task="transcribe", max_new_tokens=200)
        t = proc.batch_decode(out, skip_special_tokens=True)[0]
        if guard:
            for temp in (0.2, 0.4, 0.6, 0.8, 1.0):
                b = t.encode("utf-8")
                if len(b) < 20 or len(b) / len(gzip.compress(b)) <= 2.4:
                    break
                torch.manual_seed(0)
                out = model.generate(f, language="ko", task="transcribe", max_new_tokens=200, do_sample=True, temperature=temp)
                t = proc.batch_decode(out, skip_special_tokens=True)[0]
        torch.cuda.synchronize()
        return t
    return run


def make(name):
    """whisper_guard15 = 되풀이 막기 + 입력 창 15초, whisper_ft=<lora 폴더> = 미세조정본(되풀이 막기·15초 창)."""
    if name.startswith("whisper_ft="):
        return whisper(True, 15, name.split("=", 1)[1])
    if name.startswith("whisper"):
        return whisper("guard" in name, 15 if name.endswith("15") else None)
    return zipformer(name)


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        run = zipformer(sys.argv[2])
        for p in sorted(glob.glob(f"{ZIP}/test_wavs/*.wav")):
            x, sr = sf.read(p, dtype="float32")
            print(os.path.basename(p), sr, run(x, sr))
        sys.exit()
    rows = list(csv.DictReader(open(f"{SET}/list.csv", encoding="utf-8-sig")))
    for name in sys.argv[1:]:
        run = make(name)
        x, sr = sf.read(rows[0]["path"], dtype="float32"); run(x, sr)  # 데우기(첫 호출 준비 시간 빼기)
        out = []
        for r in rows:
            x, sr = sf.read(r["path"], dtype="float32")
            t0 = time.perf_counter(); h = run(x, sr); dt = time.perf_counter() - t0
            out.append({"path": r["path"], "hyp_raw": h.strip(), "hyp": norm(h), "sec": round(dt, 4)})
        tag = name if "=" not in name else "ft_" + os.path.basename(name.rstrip("/"))
        with open(f"{SET}/hyp_{tag}.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
        tot = sum(o["sec"] for o in out); aud = sum(float(r["dur"]) for r in rows)
        print(tag, "끝", len(out), f"처리 {tot:.1f}초 / 음성 {aud:.1f}초 = 배율 {tot / aud:.3f}")
