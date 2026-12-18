"""Detect speaker return in the microphone before neural conversion.

A recent output reference is matched to capture at 16 kHz. Estimate the
speaker-to-mic level only on correlated segments. Keep independent speech
during double talk. No microphone or playback audio is saved.
"""
import numpy as np
from scipy.signal import correlate


class EchoGuard:
    frame = 320  # 20 ms at 16 kHz
    search = 3200  # 200 ms beyond the conversion block covers local audio device buffers

    def __init__(self, n):
        # Keep at least 80 ms of evidence for delay estimation. A short
        # single vowel can otherwise look like a copy of the converted one.
        self.observed = np.zeros(max(n//3, 4*self.frame), np.float32)
        self.ref = np.zeros(len(self.observed) + self.search, np.float32)
        self.delay = None
        self.ratio = 0.
        self.age = 0
        self.gain = 1.
        self.suppressed = 0
        self.echo_tail = 0.
        self.echo_energy = 0.

    @staticmethod
    def down(x):
        return x.reshape(-1, 3).mean(1)

    def remember(self, output):
        y = self.down(output)
        self.ref[:-len(y)] = self.ref[len(y):]
        self.ref[-len(y):] = y

    @staticmethod
    def whiten(x):
        return x[1:] - .9*x[:-1]

    def process(self, block):
        current = self.down(block)
        size = len(current)
        x = self.observed
        x[:-size] = x[size:]
        x[-size:] = current
        n, h = len(x), self.frame
        ref = self.ref
        self.suppressed = 0
        self.age += size
        if self.age > 3*16000:
            self.delay = None
            self.ratio = 0.
        # Each candidate is the start of an equally long playback block.
        # Normalize by local energy so a quiet return can still be detected.
        energy = np.r_[0., np.cumsum(ref*ref, dtype=np.float64)]
        power = energy[n:]-energy[:-n]
        score = correlate(ref, x, mode="valid", method="fft")
        score = np.abs(score) / np.sqrt((power+1e-7)*(float(x@x)+1e-7))
        dr, dx = self.whiten(ref), self.whiten(x)
        energy = np.r_[0., np.cumsum(dr*dr, dtype=np.float64)]
        dpower = energy[n-1:] - energy[:1-n]
        fine_score = np.abs(correlate(dr, dx, mode="valid", method="fft"))
        fine_score /= np.sqrt((dpower+1e-7)*(float(dx@dx)+1e-7))
        score = .30*score + .70*fine_score
        raw = score.copy()
        if self.delay is not None:
            center = self.search-self.delay
            lo, hi = max(0,center-48), min(len(score),center+49)
            score[lo:hi] *= 1.45
        offset = int(score.argmax())
        if self.delay is not None and raw[offset] < .41:
            offset = self.search-self.delay
        reliable = raw[offset] > .43 and fine_score[offset] > .28
        tracked = self.delay is not None and abs(self.search-offset-self.delay) < 48
        aligned = ref[offset:offset+n]
        parts = []
        estimates = []
        for start in range(n-size, n, h):
            a, b = x[start:start+h], aligned[start:start+h]
            aa, bb = float(a@a), float(b@b)
            corr = abs(float(a@b)) / np.sqrt((aa+1e-8)*(bb+1e-8))
            da, db = self.whiten(a), self.whiten(b)
            fine = abs(float(da@db)) / np.sqrt((float(da@da)+1e-8)*(float(db@db)+1e-8))
            ratio = np.sqrt(aa/(bb+1e-8))
            matched = (corr > .47 and fine > .26) or corr > .78 or fine > .62
            if matched and bb > 1e-4 and ratio < 1.5:
                estimates.append(ratio)
            parts.append((aa, bb, corr, fine, matched, ratio))

        # Sustained vowels in the user's voice can resemble the previous
        # vowel. A loud return needs stronger evidence before we lock on.
        if not tracked and estimates and min(estimates) > .50:
            reliable = reliable and fine_score[offset] > .66
        if reliable and estimates and (len(estimates) >= 2 or max(p[2] for p in parts) > .7):
            self.delay = self.search-offset
            val = float(np.median(estimates))
            self.ratio = val if not self.ratio else .8*self.ratio + .2*val
            self.age = 0

        out = block.copy()
        for i, (aa, bb, corr, fine, matched, ratio) in enumerate(parts):
            # A loud independent near-end speaker should remain audible.
            expected = bb*self.ratio**2
            self.echo_energy = max(expected, self.echo_energy*.40)
            likely = (reliable or tracked) and matched and ratio < 1.5 and (
                not self.ratio or ratio < self.ratio*2.1 or corr > .9)
            if tracked and aa < 3.5*self.echo_energy and (corr > .22 or fine > .20):
                likely = True
            if likely:
                self.echo_tail = max(self.echo_energy, aa)
            tail = self.echo_tail > 1e-8 and aa < self.echo_tail*.45
            self.echo_tail *= .38
            mute = likely or tail
            self.suppressed += int(mute)
            target = 0. if mute else 1.
            frame = out[i*h*3:(i+1)*h*3]
            if target != self.gain:
                frame[:96] *= np.linspace(self.gain, target, 96)
            elif mute:
                frame[:96] = 0
            if mute:
                frame[96:] = 0
            self.gain = target
        return out
