"""Inference-only HuBERT and pitch extraction for the original RVC assets."""
import numpy as np
import torch
import torch.nn.functional as F

from download import ASSETS, FILES, valid
from vendor.rmvpe import E2E

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE = torch.float16 if DEVICE == "cuda" else torch.float32


class Dictionary:
    """Inert substitute for the unused fairseq training dictionary."""


class Content:
    def __init__(self):
        path = ASSETS / "hubert_base.pt"
        if not valid(path, FILES[path.name]):
            raise ValueError("HuBERT checksum failed. Run Setup.cmd again.")
        with torch.serialization.safe_globals([(Dictionary, "fairseq.data.dictionary.Dictionary")]):
            ck = torch.load(path, weights_only=True, map_location="cpu")
        self.weights = w = {k: v.to(DEVICE, DTYPE) for k, v in ck["model"].items()}
        prefix = "encoder.pos_conv.0.weight_"
        v = w[prefix+"v"].float()
        self.pos = (v * w[prefix+"g"] / v.norm(dim=(0, 1), keepdim=True)).to(DTYPE)
        # One projection per layer for Q, K and V on every audio window.
        for i in range(12):
            path = f"encoder.layers.{i}.self_attn."
            for suffix in (".weight", ".bias"):
                w[path+"qkv"+suffix] = torch.cat(
                    [w.pop(path+k+"_proj"+suffix) for k in "qkv"])

    def __call__(self, audio, v1):
        w = self.weights

        def pair(name):
            return w[name+".weight"], w[name+".bias"]

        def norm(x, name):
            return F.layer_norm(x, (x.shape[-1],), *pair(name))

        x = audio[None, None].to(DTYPE)
        for i, stride in enumerate((5, 2, 2, 2, 2, 2, 2)):
            path = f"feature_extractor.conv_layers.{i}."
            x = F.conv1d(x, w[path+"0.weight"], stride=stride)
            if i == 0:
                x = F.group_norm(x, x.size(1), *pair(path+"2"))
            x = F.gelu(x)
        x = F.linear(norm(x.transpose(1, 2), "layer_norm"), *pair("post_extract_proj"))
        pos = F.conv1d(x.transpose(1, 2), self.pos, w["encoder.pos_conv.0.bias"],
                       padding=64, groups=16)
        x = norm(x + F.gelu(pos[:, :, :-1]).transpose(1, 2), "encoder.layer_norm")
        for i in range(9 if v1 else 12):
            path = f"encoder.layers.{i}."
            qkv = F.linear(x, *pair(path+"self_attn.qkv"))
            q, k, v = qkv.view(1, -1, 3, 12, 64).permute(2, 0, 3, 1, 4).unbind(0)
            attn = F.scaled_dot_product_attention(q, k, v)
            a = attn.transpose(1, 2).reshape_as(x)
            x = norm(x + F.linear(a, *pair(path+"self_attn.out_proj")), path+"self_attn_layer_norm")
            h = F.gelu(F.linear(x, *pair(path+"fc1")))
            x = norm(x + F.linear(h, *pair(path+"fc2")), path+"final_layer_norm")
        return F.linear(x, *pair("final_proj")) if v1 else x


class Pitch:
    def __init__(self):
        self.net = E2E(4, 1, (2, 2))
        self.net.load_state_dict(torch.load(ASSETS/"rmvpe.pt", weights_only=True, map_location="cpu"))
        self.net.eval()
        # Fold the fixed normalization into RMVPE's convolution weights once.
        nn = torch.nn
        for seq in list(self.net.modules()):
            if isinstance(seq, nn.Sequential):
                for i in range(len(seq)-1):
                    if isinstance(seq[i], (nn.Conv2d, nn.ConvTranspose2d)) and isinstance(seq[i+1], nn.BatchNorm2d):
                        seq[i] = nn.utils.fusion.fuse_conv_bn_eval(
                            seq[i], seq[i+1], transpose=isinstance(seq[i], nn.ConvTranspose2d))
                        seq[i+1] = nn.Identity()
        self.net.to(DEVICE, DTYPE)
        if DEVICE == "cuda":
            self.net.to(memory_format=torch.channels_last)
        # Area-normalized HTK triangular mel filters for 16 kHz RMVPE.
        edges = np.geomspace(730, 8700, 130) - 700
        ramps = edges[:, None] - np.linspace(0, 8000, 513)
        sides = np.diff(edges)[:, None]
        bands = np.minimum(-ramps[:-2]/sides[:-1], ramps[2:]/sides[1:])
        self.bank = torch.tensor(np.maximum(0, bands)*2/(edges[2:]-edges[:-2])[:, None],
                                 dtype=torch.float32, device=DEVICE)
        self.window = torch.hann_window(1024, device=DEVICE)
        self.bins = torch.arange(360, device=DEVICE)

    def __call__(self, audio, semitones):
        spec = torch.stft(audio, 1024, 160, window=self.window, return_complex=True)
        mel = (self.bank @ spec.abs()).clamp_min(1e-5).log()
        frames = mel.shape[-1]
        m = F.pad(mel, (0, -frames % 32))
        score = self.net(m[None].to(DTYPE))[0, :frames].float()
        peak, pos = score.max(-1)
        local = score * ((self.bins - pos[:, None]).abs() <= 4)
        cents = (local * self.bins).sum(-1) / local.sum(-1).clamp_min(1e-7) * 20 + 1997.3794
        hz = torch.where(peak > .03, 10 * torch.exp2(cents/1200 + semitones/12), 0.)
        mel = 1127 * torch.log1p(hz/700)
        coarse = ((mel - 77.75497) * 254 / (1064.4 - 77.75497) + 1).clamp(1, 255)
        return coarse.round().long()[None], hz[None]
