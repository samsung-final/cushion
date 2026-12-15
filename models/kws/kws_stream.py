"""욕설 묵음 + 협박 알림 필터 (kws-v12.1). 0.24초 조각마다 묵음할지, 협박 알림을 낼지 알려 준다.

엔진에서 쓰는 법(engine/stream_gpu/server.py, CUSHION_ALL=1):
    kws = KwsFilter(rate=10, device="cuda", wavlm=knn.wavlm)   # 서버 켤 때 한 번. 엔진의 WavLM-Large를 같이 쓴다
    call = kws.new_call()                                      # 통화마다
    r = call.push(chunk)                                       # float32, 16kHz 모노, 3840샘플(0.24초)
    r: {"mute": 이 조각을 묵음할지, "score": 합친 점수, "wavlm", "ctc": 모델별 점수,
        "threat": 협박 조각인지, "threat_start": 이어진 협박의 첫 조각인지, "threat_score", "threat_kid": 낱말 번호 21~25}
rate: 실제 119 통화 고객 구간에서 잘못된 묵음이 시간당 1·5·10·20회가 되는 문턱. 확정값은 10.
weights: 가중치 파일. 없으면 이 파일 옆 → 저장소 data/models/kws/ 에서 찾는다. 환경 변수는 읽지 않는다.

계산: 최근 1초를 전화 음질로 바꿔 WavLM 6·12층 + MLP 5개(V12)와 발음기호 CTC(run3, 차희성)로 점수를 내고,
0.7 * zWavLM + 0.3 * zCTC >= 문턱이면 묵음. z = -log10(욕 없는 조각이 이 점수 이상일 비율).
협박은 CTC 점수만 쓰고 묵음하지 않는다. 미래 소리를 보지 않으므로 늦어지는 샘플은 없다(계산 시간만).
"""
import os
import sys

import numpy as np
import torch
import torch.nn.functional as F
import torchaudio.functional as AF

SR, SR8, HOP, WIN, TAIL = 16000, 8000, 3840, 16000, 32000      # 조각 0.24초, 창 1초, 전화 음질 변환용 2초
SUBS, POOL, DIM, CTC_TAIL = (0, 4, 8), 15, 4096, 24            # WavLM 끝을 0·4·8프레임 당겨 봄, 풀링 0.3초, CTC 끝 0.48초
PEAK_FLOOR = 0.03                                              # 말하기 전 잡음이 크게 키워지지 않게 하는 음량 하한
VERSION = "kws-v12.1"
HERE = os.path.dirname(os.path.abspath(__file__))


def find_weights():
    name = VERSION + ".pt"
    for p in (os.path.join(HERE, name), os.path.join(HERE, "..", "..", "data", "models", "kws", name)):
        if os.path.exists(p):
            return p
    raise FileNotFoundError(f"{name}을 {HERE} 또는 data/models/kws/ 에 넣어 주세요")


def zscore(s, ref):
    n = len(ref) - np.searchsorted(ref, s, side="left")
    return -np.log10((n + 1) / (len(ref) + 1))


def pool(f, sub):
    end = f.shape[1] - sub
    g = f[:, max(0, end - POOL):end]
    return torch.cat([g.mean(1), g[:, -3:].mean(1)], 1).float()


class Ctc:
    """발음기호 CTC. 낱말 발음열이 창 끝 0.48초 안에서 끝나는 확률 합 / 발음 수."""

    def __init__(self, w, dev):
        from transformers import Wav2Vec2Config, Wav2Vec2ForCTC
        self.model = Wav2Vec2ForCTC(Wav2Vec2Config(**w["config"])).half()
        self.model.load_state_dict(w["model"])
        self.model.to(dev).eval()
        self.dev, self.blank, self.delim = dev, w["blank"], w["delim"]
        self.M, self.ext, self.skip, self.last, self.ntok = (w[k].to(dev) for k in ("M", "ext", "skip", "last", "ntok"))

    def scores(self, wins):
        """[창, 16000] 전화 음질 -> [창, 발음열]"""
        x = (wins - wins.mean(1, keepdim=True)) / (wins.std(1, keepdim=True) + 1e-7)
        lp = self.model(x.to(self.dev).half()).logits.float().log_softmax(-1).half().float()
        B, T, _ = lp.shape
        K, S = self.ext.shape
        soft = torch.logsumexp(lp[..., :, None] + self.M[None, None], -2)      # 비슷한 소리(ㄱ/ㄲ/ㅋ 등)는 벌점을 주고 인정
        gap = torch.maximum(lp[..., self.blank], lp[..., self.delim])
        tok = soft[:, :, self.ext.clamp(min=0).flatten()].view(B, T, K, S)
        tok = torch.where(self.ext == -2, gap[..., None, None].expand_as(tok), tok)
        c = torch.where(self.ext == -1, torch.full_like(tok, -1e9), tok)
        D = torch.full((B, K, S), -1e9, device=self.dev)
        ninf, best = torch.full_like(D[..., :1], -1e9), torch.full((B, K), -1e9, device=self.dev)
        for t in range(T):
            s1 = torch.cat([ninf, D[..., :-1]], -1)
            s2 = torch.where(self.skip, torch.cat([ninf, ninf, D[..., :-2]], -1), torch.full_like(D, -1e9))
            m = torch.logaddexp(torch.logaddexp(D, s1), s2)
            m[..., 0] = torch.logaddexp(D[..., 0], torch.zeros_like(D[..., 0]))
            D = m + c[:, t]
            if t >= T - CTC_TAIL:
                best = torch.maximum(best, D.gather(-1, self.last[None, :, None].expand(B, -1, 1))[..., 0])
        return (best / self.ntok).cpu().numpy()


class KwsFilter:
    def __init__(self, rate=10, device=None, wavlm=None, weights=None):
        self.dev = device or ("cuda" if torch.cuda.is_available() else "cpu")
        st = torch.load(weights or find_weights(), map_location="cpu", weights_only=True)
        self.th, self.threat_th, self.w = st["th"][rate], st["threat_th"], st["w"]
        self.A, self.B = [a.numpy() for a in st["A"]], st["B"].numpy()
        self.mlps = []
        for sd in st["mlps"]:
            m = torch.nn.Sequential(torch.nn.Linear(DIM, 256), torch.nn.ReLU(), torch.nn.Dropout(0.2), torch.nn.Linear(256, 1))
            m.load_state_dict(sd)
            self.mlps.append(m.to(self.dev).eval())
        self.mu, self.sd = st["mu"].to(self.dev), st["sd"].to(self.dev)
        c = st["ctc"]
        self.ctc = Ctc(c, self.dev)
        self.kc, self.thr, self.cats, self.tcats, self.tkid = (c[k].numpy() for k in ("kc", "thr", "cats", "tcats", "tkid"))
        if wavlm is None:      # 엔진이 안 넘겨주면 kNN-VC의 WavLM-Large를 따로 읽는다
            wavlm = torch.hub.load("bshall/knn-vc", "knn_vc", prematched=True, trust_repo=True, pretrained=True, device=self.dev).wavlm
        self.wl = wavlm.eval()

    def new_call(self):
        return Call(self)

    @staticmethod
    def phone(tail, peak):
        """최근 2초 -> 전화 음질(8kHz, 300~3400Hz, μ-law) 1초, 지금까지의 최대 음량"""
        x8 = AF.lowpass_biquad(AF.highpass_biquad(AF.resample(tail, SR, SR8), SR8, 300.0), SR8, 3400.0)
        peak = max(peak, float((x8[-HOP // 2:] if peak > 0 else x8).abs().max()))
        x = (x8 / (max(peak, PEAK_FLOOR) + 1e-6) * 0.9).clamp(-1, 1)
        return AF.resample(AF.mu_law_decoding(AF.mu_law_encoding(x, 256), 256), SR8, SR)[-WIN:], peak

    @torch.no_grad()
    def score(self, win):
        """전화 음질 1초 -> 합친 점수, WavLM z, CTC 점수, 협박 점수, 협박 낱말 번호"""
        _, lr = self.wl.extract_features(win[None].to(self.dev), output_layer=12, ret_layer_results=True)[0]
        f6, f12 = lr[6][0].transpose(0, 1), lr[12][0].transpose(0, 1)
        z = (torch.stack([torch.cat([pool(f6, s), pool(f12, s)], 1) for s in SUBS], 1) - self.mu) / self.sd
        za = float(np.mean([zscore(m(z).squeeze(-1).float().max(1).values.cpu().numpy(), a)[0] for m, a in zip(self.mlps, self.A)]))
        s = self.ctc.scores(win[None])[0]
        c = max(s[self.kc == k].max() - self.thr[k] for k in self.cats)
        t = np.array([s[self.kc == k].max() for k in self.tcats])
        return self.w * za + (1 - self.w) * float(zscore(np.array([c]), self.B)[0]), za, float(c), float(t.max()), int(self.tkid[t.argmax()])


class Call:
    """통화 하나의 상태: 최근 2초 소리, 지금까지의 최대 음량."""

    def __init__(self, f):
        self.f, self.buf, self.peak, self.was_threat = f, None, 0.0, False

    def push(self, chunk):
        x = torch.as_tensor(chunk, dtype=torch.float32).flatten()
        assert len(x) == HOP, f"조각은 16kHz 3840샘플이어야 함: {len(x)}"
        # 통화 시작은 0 대신 첫 조각(배경 잡음)을 반복해 채운다: 0이면 숨소리만 있는 조각에서 잘못 묵음됨
        self.buf = torch.cat([x.repeat(TAIL // HOP)[:TAIL - HOP] if self.buf is None else self.buf[HOP:], x])
        win, self.peak = self.f.phone(self.buf, self.peak)
        score, za, c, t, kid = self.f.score(win)
        threat = t >= self.f.threat_th
        start, self.was_threat = threat and not self.was_threat, threat
        return {"mute": score >= self.f.th, "score": score, "wavlm": za, "ctc": c,
                "threat": threat, "threat_start": start, "threat_score": t, "threat_kid": kid}


if __name__ == "__main__":
    # 시험: python kws_stream.py <wav> [cuda|cpu] -> 엔진처럼 0.24초씩 넣어 묵음·협박 시각과 처리 시간을 찍는다
    import time
    import soundfile as sf
    x, sr = sf.read(sys.argv[1], dtype="float32", always_2d=True)
    x = AF.resample(torch.from_numpy(x.mean(1)), sr, SR).numpy()
    kws = KwsFilter(device=sys.argv[2] if len(sys.argv) > 2 else None)
    warm = kws.new_call()
    for _ in range(5):
        warm.push(np.zeros(HOP, np.float32))
    call, rs, ms = kws.new_call(), [], []
    for k in range(len(x) // HOP):
        t0 = time.perf_counter(); rs.append(call.push(x[k * HOP:(k + 1) * HOP])); ms.append((time.perf_counter() - t0) * 1000)
    print("묵음(초):", " ".join(f"{k * .24:.2f}" for k, r in enumerate(rs) if r["mute"]) or "없음")
    print("협박 알림(초):", " ".join(f"{k * .24:.2f}" for k, r in enumerate(rs) if r["threat_start"]) or "없음")
    print(f"조각 {len(ms)}개, 처리 시간 평균 {np.mean(ms):.0f}ms, 상위 5% {np.percentile(ms, 95):.0f}ms, 최대 {max(ms):.0f}ms")
