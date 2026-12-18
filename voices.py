"""RVC checkpoint validation and low-latency conversion."""
import math
from functools import lru_cache
import warnings

import numpy as np
import torch
from scipy.signal import firwin, resample_poly

from download import ASSETS, ROOT
from networks import Content, Pitch, DEVICE, DTYPE
from vendor import models

LIBRARY = ROOT / "voices"
LIBRARY.mkdir(exist_ok=True)
torch.set_num_threads(3)
torch.backends.cuda.matmul.allow_tf32 = True
torch.backends.cudnn.allow_tf32 = True


@lru_cache(maxsize=32)
def _kernel(factor):
    return firwin(20*factor+1, 1/factor, window=("kaiser", 5.)).astype(np.float32)


def resample(x, src, dst):
    if src == dst:
        return x
    g = math.gcd(src, dst)
    up, down = dst//g, src//g
    return resample_poly(x, up, down, window=_kernel(max(up, down))).astype("float32", copy=False)


def load_generator(path, base=False):
    try:
        data = torch.load(path, map_location="cpu", weights_only=True)
        if base:
            weights = data["model"]
            cfg = [1025, 32, 192, 192, 768, 2, 6, 3, 0, "1", [3, 7, 11],
                   [[1, 3, 5]]*3, [10, 10, 2, 2], 512, [16, 16, 4, 4], 109, 256, 40000]
        else:
            weights = data["weight"]
            cfg = list(data["config"])
        dim = weights["enc_p.emb_phone.weight"].shape[1]
        f0 = "enc_p.emb_pitch.weight" in weights
        cfg[-3] = speakers = weights["emb_g.weight"].shape[0]
        rate = cfg[-1] = int(str(cfg[-1]).replace("k", "000"))
        if (len(cfg) != 18 or dim not in (256, 768) or rate not in (32000, 40000, 48000)
                or not 1 <= speakers <= 16384 or cfg[2:7] != [192, 192, 768, 2, 6]
                or cfg[7] != 3 or cfg[9] != "1" or cfg[10] != [3, 7, 11]
                or cfg[11] != [[1, 3, 5]]*3 or cfg[13] not in (256, 512)
                or cfg[-2] != 256 or len(cfg[12]) not in (4, 5)
                or len(cfg[14]) != len(cfg[12]) or math.prod(cfg[12]) != rate//100
                or not all(type(n) is int and 1 <= n <= 32 for n in [*cfg[12], *cfg[14]])
                or not 1 <= cfg[0] <= 4096):
            raise ValueError("Unexpected RVC configuration")
        factory = getattr(models, f"SynthesizerTrnMs{dim}NSFsid" + ("" if f0 else "_nono"))
        net = factory(*cfg, is_half=DEVICE=="cuda")
        del net.enc_q
        missing, extra = net.load_state_dict(weights, strict=False)
        if missing:
            raise ValueError("Missing generator parameters")
        net.eval()
        net.remove_weight_norm()
        return net, dict(version="v1" if dim==256 else "v2", f0=f0, speakers=speakers,
                         rate=rate, dim=dim)
    except Exception as exc:
        raise ValueError("Use an exported RVC v1 or v2 .pth with weight and config. "
                         "Training checkpoints and other architectures are unsupported.") from exc


class Converter:
    def __init__(self, key, shared):
        base = key == "studio"
        path = ASSETS / "f0G40k.pth" if base else LIBRARY/key/"voice.pth"
        net, self.meta = load_generator(path, base)
        self.net = net.to(DEVICE, DTYPE)
        self.rate = self.meta["rate"]
        self.content = shared.get("content")
        if self.content is None:
            self.content = shared["content"] = Content()
        if self.meta["f0"] and "pitch" not in shared:
            shared["pitch"] = Pitch()
        self.pitch = shared.get("pitch")
        self.bank = None
        self.cache = None
        self.use_graph = DEVICE == "cuda"
        index = path.with_suffix(".index")
        if index.exists():
            from retrieval import Bank
            self.bank = Bank(index, self.meta["dim"])

    @torch.inference_mode()
    def process(self, audio16, sr, controls, tail=None):
        # Audio windows and tail lengths are exact multiples of 10 milliseconds.
        x = torch.from_numpy(audio16).to(DEVICE)
        sid = min(self.meta["speakers"] - 1, max(0, int(controls["speaker"])))
        params = torch.tensor([controls["pitch"], controls["index"]/100, sid], device=DEVICE)
        if self.use_graph:
            if self.cache is None or self.cache[1].shape != x.shape or self.cache[-1] != tail:
                self.cache = None
                self.capture(x, params, tail)
        if self.cache:
            graph, samples, knobs, result, _ = self.cache
            samples.copy_(x)
            knobs.copy_(params)
            graph.replay()
        else:
            result = self.infer(x, params, tail)
        y = result.cpu().numpy()
        if not np.isfinite(y).all():
            raise ValueError("Invalid model output. Try another voice.")
        return resample(y, self.rate, sr)

    def capture(self, x, params, tail):
        # One fixed-size graph per active voice. Copy controls on every replay.
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(3):
                self.infer(x, params, tail)
        torch.cuda.current_stream().wait_stream(stream)
        graph = torch.cuda.CUDAGraph()
        try:
            with torch.cuda.graph(graph, stream=stream):
                result = self.infer(x, params, tail)
            self.cache = graph, x, params, result, tail
        except RuntimeError as error:
            warnings.warn(f"CUDA graph unavailable. Using eager inference. {error}")
            self.use_graph = False

    def infer(self, x, params, tail):
        frames = x.numel() // 160
        features = self.content(x, self.meta["dim"]==256)
        if self.bank:
            features = self.bank.mix(features, params[1].to(DTYPE))
        features = features.repeat_interleave(2, dim=1)
        if features.size(1) < frames:
            features = torch.cat([features, features[:, -1:].expand(-1, frames-features.size(1), -1)], 1)
        args = [features[:, :frames], torch.full((1,), frames, device=DEVICE)]
        if self.meta["f0"]:
            coarse, hz = self.pitch(x, params[0])
            args.extend([coarse[:, :frames], hz[:, :frames]])
        args.append(params[2:3].long())
        if tail is not None:
            args.extend([frames-tail, tail])
        return self.net.infer(*args)[0][0, 0].float()
