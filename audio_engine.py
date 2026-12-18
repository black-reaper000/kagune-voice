"""Block conversion, synchronized overlap-add, and Windows device routing."""
import ctypes
import io
import math
import queue
import sys
import threading
import time
import traceback

import numpy as np
from scipy.signal import correlate
import sounddevice as sd
import soundfile as sf
import torch

from voices import Converter, DEVICE, resample
from echo import EchoGuard
from playback import Playback, RateBridge

RATE = 48000
EFFECTS = {"low", "high", "robot", "clean"}
DEFAULTS = dict(pitch=0, index=50, gain=0, mix=100, gate=-56, speaker=0)
RANGES = dict(pitch=(-24, 24), index=(0, 100), gain=(-30, 12), mix=(0, 100),
              gate=(-80, -20), speaker=(0, 16383))


def controls(values):
    return {k: min(hi, max(lo, int(values.get(k, DEFAULTS[k])))) for k, (lo, hi) in RANGES.items()}


def devices():
    api = next((a for a in sd.query_hostapis() if a["name"] == "Windows WASAPI"),
               sd.query_hostapis(sd.default.hostapi))
    result = {}
    for mode in ("input", "output"):
        result[mode] = [{"id": i, "name": d["name"], "rate": int(d["default_samplerate"]),
                         "default": i == api["default_"+mode+"_device"]}
                        for i in api["devices"] if (d := sd.query_devices(i))["max_"+mode+"_channels"]]
    if not any("cable input" in d["name"].lower() for d in result["output"]):
        for i, d in enumerate(sd.query_devices()):
            if "VB-Audio Point" in d["name"] and d["max_output_channels"]:
                result["output"].append(dict(id=i, name="VB-Cable (WDM-KS)", default=False,
                                             rate=int(d["default_samplerate"])))
    return result


def level(x):
    return max(-90., 10 * math.log10(1e-10 + float(x @ x)/len(x)))


class Downsampler:
    """Incremental 48-to-16 kHz FIR with the last 10 outputs revised on each block."""
    def __init__(self, n):
        self.samples = np.zeros(n//3, np.float32)

    def update(self, history, n):
        # The 61-tap filter sees 30 samples on either side. Refresh the
        # right edge of the last block now that its future samples exist.
        self.samples[:-n//3] = self.samples[n//3:]
        recent = resample(history[-n-60:], RATE, 16000)
        self.samples[-(n//3+10):] = recent[10:]
        # Match the zero padding at the left edge of a standalone window.
        self.samples[:10] = resample(history[:60], RATE, 16000)[:10]
        return self.samples


class StreamProcessor:
    def __init__(self, key, model, ms, *, live=False):
        self.key, self.model = key, model
        self.n = ms * 48
        self.guard = EchoGuard(self.n) if live else None
        self.delay = (2880 if live else 3840) if model else 0
        # Fit short live windows into three RMVPE groups of 32 frames
        # while retaining at least 780 ms of left context.
        history = self.n + (48000 if model else 4800)
        if live and model and ms <= 160:
            history = 940*48
        self.history = np.zeros(history, np.float32)
        self.down = Downsampler(history) if model else None
        self.overlap = np.zeros(1200 if live else 1920, np.float32)
        self.fade = np.sin(np.linspace(0, np.pi / 2, len(self.overlap), dtype=np.float32)) ** 2
        self.fade_product = 2*self.fade*(1-self.fade)
        self.lag = 0
        self.phase = 0.
        self.clock = 0
        self.prev_gain = 0.
        self.prev_mix = None
        self.gate_gain = 0.
        self.hold = 0
        self.ramp = np.linspace(0, 1, 240, dtype=np.float32)

    def neural(self, p):
        n = self.n
        h = len(self.overlap)
        y = self.model.process(self.down.update(self.history, n), RATE, p, (n + self.delay) // 480)
        # Match the next chunk's waveform phase to the previous unplayed tail.
        area = y[:h + 480]
        energy = np.r_[0., np.cumsum(area**2, dtype=np.float64)]
        norm = np.sqrt((energy[h:]-energy[:-h]+1e-9)*(float(self.overlap@self.overlap)+1e-9))
        corr = correlate(area, self.overlap, mode="valid") / norm
        best = int(np.argmax(corr))
        # Keep the same time offset if two pitch periods match equally well.
        start = self.lag if corr[self.lag] >= corr[best]-.035 else best
        self.lag = start
        out = y[start:start+n].copy()
        # Compensate for the volume dip when adjacent chunks are less
        # correlated, without boosting a well-aligned voiced vowel.
        coherence = min(1., max(0., float(corr[start])))
        denom = np.sqrt(1 - self.fade_product * (1-coherence))
        out[:h] = (self.overlap * (1-self.fade) + out[:h] * self.fade) / denom
        self.overlap = y[start+n:start+n+h].copy()
        return out

    @torch.inference_mode()
    def effect(self, p):
        # Two smoothly crossfaded delay taps, with continuous phase across blocks.
        x = torch.as_tensor(self.history, device=DEVICE)
        t = torch.arange(self.n, device=DEVICE)
        shift = p["pitch"]
        if shift:
            step = (1 - 2**(shift/12)) / 2400
            phase = (self.phase + t*step) % 1
            self.phase = (self.phase + self.n*step) % 1
            def tap(a):
                pos = t + 4800 - a*2400
                i = pos.long()
                return torch.lerp(x[i], x[(i+1).clamp_max(len(x)-1)], pos-i)
            out = torch.lerp(tap(phase), tap((phase+.5)%1), torch.cos(math.pi*phase)**2)
        else:
            out = x[-self.n:]
        if self.key == "robot":
            out = torch.tanh(out*3) * torch.cos((t+self.clock)*(2*math.pi*75/RATE)) * .65
        self.clock = (self.clock + self.n) % RATE
        return out.cpu().numpy()

    def apply_gate(self, dry, y, threshold):
        # Hysteresis, a 60 ms hold and a 40 ms release prevent chattering
        # on quiet syllables. Track the delayed input, not the next block.
        levels = np.mean(dry.reshape(-1, 480)**2, axis=1)
        opening = 10**(threshold/10)
        for i, power in enumerate(levels):
            if threshold <= -80 or power >= opening*(.32 if self.hold else 1.):
                self.hold = 6
            elif self.hold:
                self.hold -= 1
            gain = 1. if self.hold else max(0., self.gate_gain-.25)
            part = y[i*480:i*480+480]
            if gain != self.gate_gain:
                part[:240] *= self.gate_gain + (gain-self.gate_gain)*self.ramp
                part[240:] *= gain
            elif gain != 1.:
                part *= gain
            self.gate_gain = gain

    def run(self, block, p, warm=False):
        n = self.n
        if self.guard is not None and not warm:
            block = self.guard.process(block)
        self.history[:-n] = self.history[n:]
        self.history[-n:] = block
        dry = self.history[-n-self.delay:len(self.history)-self.delay]
        wet = self.neural(p) if self.model else self.effect(p)
        if warm:
            self.overlap.fill(0)
            return np.zeros_like(block)
        mix = p["mix"]/100
        y = wet.copy() if mix == 1 else dry + (wet-dry)*mix
        if self.prev_mix is not None and self.prev_mix != mix:
            blend = self.prev_mix + (mix-self.prev_mix)*self.ramp
            y[:240] = dry[:240] + (wet[:240]-dry[:240])*blend
        self.prev_mix = mix
        self.apply_gate(dry, y, p["gate"])
        gain = 10**(p["gain"]/20)
        y[:240] *= self.prev_gain + (gain-self.prev_gain)*self.ramp
        y[240:] *= gain
        self.prev_gain = gain
        hot = np.abs(y) > .84
        if hot.any():
            peaks = y[hot]
            y[hot] = np.sign(peaks)*(.84+.14*np.tanh((np.abs(peaks)-.84)/.14))
        out = y
        if self.guard is not None and not warm:
            self.guard.remember(out)
        return out


class Engine:
    def __init__(self):
        self.shared = {}
        self.loaded = self.net = None
        self.params = DEFAULTS.copy()
        self.thread = None
        self.halt = threading.Event()
        self.lock = threading.Lock()
        self.error = ""
        self.busy = ""
        self.reset()

    def reset(self):
        self.stats = dict(mic=-90, out=-90, wave=[], time=0, drops=0)

    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def processor(self, key, ms, *, live=False):
        if key in EFFECTS:
            return StreamProcessor(key, None, ms, live=live)
        if self.loaded != key:
            self.net = self.loaded = None
            self.net = Converter(key, self.shared)
            self.loaded = key
        return StreamProcessor(key, self.net, ms, live=live)

    def convert(self, key, params, blob):
        with sf.SoundFile(io.BytesIO(blob)) as f:
            if not 8000 <= f.samplerate <= 192000 or not 1 <= f.channels <= 8 or not 0 < len(f) <= 180*f.samplerate:
                raise ValueError("Choose an audio clip up to 3 minutes and 8 channels.")
            x = resample(f.read(dtype="float32", always_2d=True).mean(1), f.samplerate, RATE)
        if not np.isfinite(x).all():
            raise ValueError("Invalid audio samples.")
        processor = self.processor(key, 1000)
        pad = processor.delay
        total = len(x)+pad
        padded = np.pad(x, (0, pad+(-total % RATE)))
        output = []
        for i in range(0, len(padded), RATE):
            self.busy = f"Converting · {i//RATE + 1} / {len(padded)//RATE}"
            output.append(processor.run(padded[i:i+RATE], params))
        buf = io.BytesIO()
        sf.write(buf, np.concatenate(output)[pad:total], RATE, format="WAV", subtype="PCM_16")
        return buf.getvalue()

    def start(self, key, settings):
        ms = int(settings["ms"])
        if ms not in (40, 60, 80, 120, 160, 240, 320):
            raise ValueError("Invalid block size")
        self.error = ""
        self.reset()
        self.halt.clear()
        self.params = controls(settings)
        dev = devices()
        def select(side):
            for d in dev[side]:
                if d["id"] == int(settings[side]):
                    return d
            raise ValueError(f"Select an available {side} device.")
        src, dst = select("input"), select("output")
        proc = self.processor(key, ms, live=True)
        proc.run(np.zeros(proc.n, np.float32), self.params, warm=True)
        if self.halt.is_set():
            return
        self.thread = threading.Thread(target=self.live, args=(proc, src, dst, ms), daemon=True)
        self.thread.start()

    def stop(self):
        self.halt.set()
        if self.thread:
            self.thread.join(timeout=5)
        self.reset()

    def live(self, proc, src, dst, ms):
        pending = queue.Queue(3)
        playback = Playback(dst["rate"], ms)
        to_engine = RateBridge(src["rate"], RATE)
        to_device = RateBridge(RATE, dst["rate"])
        missed = [0]
        def capture(indata, frames, timing, status):
            if status:
                missed[0] += 1
            if pending.full():
                try:
                    pending.get_nowait()
                    missed[0] += 1
                except queue.Empty:
                    pass
            pending.put_nowait(indata[:, 0].copy())

        # WASAPI uses COM on the thread that starts the streams. PortAudio
        # initializes the main thread only. Balance S_OK and S_FALSE calls.
        com = False
        try:
            if sys.platform == "win32":
                com = ctypes.windll.ole32.CoInitializeEx(None, 0) in (0, 1)
            out_ch = min(2, sd.query_devices(dst["id"])["max_output_channels"])
            with sd.OutputStream(device=dst["id"], samplerate=dst["rate"], channels=out_ch,
                                 blocksize=0, dtype="float32", latency="low", callback=playback.play), \
                 sd.InputStream(device=src["id"], samplerate=src["rate"], channels=1,
                                blocksize=ms*src["rate"]//1000, dtype="float32",
                                latency="low", callback=capture):
                while not self.halt.is_set():
                    try:
                        data = pending.get(timeout=.5)
                    except queue.Empty:
                        if self.halt.is_set():
                            break
                        raise RuntimeError("No microphone data. Check your device and Windows mic permissions.")
                    t = time.perf_counter()
                    block = to_engine(data)[:proc.n]
                    if len(block) < proc.n:
                        block = np.pad(block, (0, proc.n-len(block)))
                    y = proc.run(block, self.params)
                    playback.push(to_device(y))
                    elapsed = round((time.perf_counter()-t)*1000, 1)
                    self.stats = dict(mic=round(level(block), 1), out=round(level(y), 1),
                                      wave=np.abs(y.reshape(96, -1)).max(1).tolist(),
                                      time=elapsed, drops=missed[0]+playback.drops,
                                      reserve=playback.reserve)
        except Exception as exc:
            traceback.print_exc()
            self.error = str(exc)
        finally:
            if com:
                ctypes.windll.ole32.CoUninitialize()
            self.reset()
