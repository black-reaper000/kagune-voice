"""Bounded playback with a small adaptive reserve for real-time device jitter."""
from collections import deque
import math

import numpy as np

from voices import resample


class RateBridge:
    """Keep FIR context across blocks for devices running at different rates."""
    def __init__(self, src, dst):
        self.src, self.dst = src, dst
        g = math.gcd(src, dst)
        # One delay period must span both halves of the resampling kernel.
        periods = math.ceil(12*g/min(src, dst))
        self.pad = src//g*periods
        self.skip = dst//g*periods
        self.history = np.zeros(2*self.pad, np.float32) if src != dst else None

    def __call__(self, x):
        if self.history is None:
            return x
        if len(x)*self.dst % self.src or len(x) < self.pad:
            return resample(x, self.src, self.dst)
        extended = np.concatenate((self.history, x))
        self.history[:] = extended[-len(self.history):]
        y = resample(extended, self.src, self.dst)
        return y[self.skip:-self.skip].copy()


class Playback:
    """Only the producer appends, only the audio callback advances the cursor."""
    def __init__(self, rate, ms):
        self.rate = rate
        self.block = rate*ms//1000
        self.buffers = deque()
        self.written = self.read = self.offset = self.drops = 0
        self.last = 0.
        self.playing = False
        self.reserve = 20
        self.stable = 0
        self.fade = np.linspace(0, 1, rate//500, dtype=np.float32)
        self.fade_out = 1-self.fade
        self.fade_in_left = 0

    def push(self, chunk):
        queued = self.written-self.read
        if queued > self.block*2+self.rate//16:
            self.drops += 1
            return
        if not self.written:
            chunk = np.pad(chunk, (self.rate*self.reserve//1000, 0))
        elif np.max(np.abs(chunk)) < .0005:
            # Correct clock drift during pauses instead of cutting syllables.
            delta = self.rate*self.reserve//1000 - queued
            if abs(delta) > self.rate//100:
                step = min(abs(delta), self.rate//200)
                chunk = np.pad(chunk, (step, 0)) if delta > 0 else chunk[step:]
        self.written += len(chunk)
        self.buffers.append(chunk)

    def play(self, outdata, frames, timing, status):
        outdata.fill(0)
        cursor = 0
        while self.buffers and cursor < frames:
            self.playing = True
            first = self.buffers[0]
            count = min(len(first)-self.offset, frames-cursor)
            dest = outdata[cursor:cursor+count]
            dest[:] = first[self.offset:self.offset+count, None]
            if self.fade_in_left:
                n = min(count, self.fade_in_left)
                i = len(self.fade)-self.fade_in_left
                dest[:n] *= self.fade[i:i+n, None]
                self.fade_in_left -= n
            cursor += count
            self.offset += count
            self.read += count
            if self.offset == len(first):
                self.buffers.popleft()
                self.offset = 0
        if cursor:
            self.last = float(outdata[cursor-1, 0])
        if self.playing and (cursor < frames or status):
            self.drops += 1
            self.stable = 0
            self.reserve = min(55, self.reserve+10)
            if cursor < frames:
                n = min(len(self.fade), frames-cursor)
                outdata[cursor:cursor+n] = self.last*self.fade_out[:n, None]
                self.fade_in_left = len(self.fade)
                self.playing = False
        elif self.playing:
            self.stable += frames
            if self.stable >= self.rate*10:
                self.reserve = max(20, self.reserve-5)
                self.stable = 0
