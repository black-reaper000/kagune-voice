"""Local regression tests. No audio device is opened."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import faiss
import numpy as np
import soundfile as sf
import app
from audio_engine import Engine, DEFAULTS, Downsampler, StreamProcessor, resample
from echo import EchoGuard
from playback import Playback, RateBridge
from retrieval import rows


class KaguneTests(unittest.TestCase):
    def test_incremental_resampling(self):
        rng = np.random.default_rng(41)
        for ms in (40, 60, 80, 160, 320):
            history = np.zeros(48*940, np.float32)
            sampler = Downsampler(len(history))
            n = ms*48
            for _ in range(30):
                history[:-n] = history[n:]
                history[-n:] = rng.normal(0, .1, n)
                np.testing.assert_allclose(sampler.update(history, n),
                    resample(history, 48000, 16000), atol=1e-6)

    def test_device_resampling_has_no_block_seams(self):
        for src,dst in [(48000,44100),(44100,48000),(96000,48000)]:
            bridge = RateBridge(src, dst)
            signal = np.random.default_rng(4).normal(0,.1,src).astype("float32")
            y = np.concatenate([bridge(x) for x in np.split(signal, 25)])
            reference = resample(signal, src, dst)
            np.testing.assert_allclose(y[bridge.skip:], reference[:-bridge.skip], atol=1e-6)

    def test_playback_recovery(self):
        player = Playback(48000, 60)
        data = np.full(2880, .4, np.float32)
        block = np.empty((480,2), np.float32)
        player.push(data)
        for _ in range(8):
            player.play(block, 480, None, False)
        self.assertEqual(player.drops, 0)
        self.assertTrue(np.allclose(block, .4))
        player.play(block, 480, None, False)
        self.assertEqual(player.drops, 1)
        self.assertAlmostEqual(block[0,0], .4)
        self.assertEqual(block[-1,0], 0.)
        player.push(data)
        player.play(block, 480, None, False)
        self.assertEqual(block[0,0], 0.)
        self.assertAlmostEqual(block[-1,0], .4)
        self.assertEqual(player.reserve, 30)

    def test_gate_holds_across_soft_syllables(self):
        proc = StreamProcessor("clean", None, 40, live=False)
        speech = np.full(proc.n, .03, np.float32)
        proc.run(speech, DEFAULTS)
        quiet = proc.run(speech*.01, DEFAULTS)
        self.assertTrue(np.allclose(quiet, speech*.01))
        for _ in range(3):
            closed = proc.run(speech*.01, DEFAULTS)
        self.assertFalse(closed.any())

    def test_speaker_return_and_double_talk(self):
        rng = np.random.default_rng(82)
        for ms in (60, 80, 160, 320):
            n = ms*48
            guard = EchoGuard(n)
            signal = rng.normal(0, .1, n*4).astype("float32")
            for part in np.split(signal, 4):
                guard.remember(part)
            leak = .075*signal[-n-1590:-1590] + .025*signal[-n-1815:-1815]
            cleaned = guard.process(leak)
            self.assertLess(cleaned.std(), leak.std()*.15)
            speech = rng.normal(0, .07, n).astype("float32")
            together = guard.process(speech+leak)
            np.testing.assert_allclose(together[96:], (speech+leak)[96:])

    def test_matches_faiss(self):
        faiss.omp_set_num_threads(1)
        x = np.random.default_rng(42).normal(size=(256, 256)).astype("float32")
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/"test.index"
            for kind in ["Flat", "IVF4,Flat"]:
                index = faiss.index_factory(256, kind)
                index.train(x)
                index.add(x)
                file.write_bytes(bytes(faiss.serialize_index(index)))
                y = rows(file, 256)
                np.testing.assert_array_equal(x[x[:, 0].argsort()], y[y[:, 0].argsort()])
                with self.assertRaises(ValueError):
                    rows(file, 768)

    def test_invalid_upload(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, "LIBRARY", Path(tmp)):
            with self.assertRaises(ValueError):
                app.import_voice(io.BytesIO(b"bad"), 3, 3, "bad")
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_audio(self):
        src = io.BytesIO()
        t = np.arange(24444)/16000
        sf.write(src, .16*np.sin(t*2*np.pi*160), 16000, format="WAV")
        engine = Engine()
        for key in ["low", "high", "robot", "clean", "studio"]:
            result = engine.convert(key, dict(DEFAULTS, pitch=4), src.getvalue())
            signal, rate = sf.read(io.BytesIO(result))
            self.assertEqual(len(signal), 3*len(t))
            self.assertEqual(rate, 48000)
            self.assertTrue(np.isfinite(signal).all())
            self.assertGreater(signal.std(), 0.00001)
        proc = engine.processor("studio", 80)
        for i in range(4):
            out = proc.run(np.sin(t[:3840]*300).astype("float32")*.1, DEFAULTS)
            self.assertEqual(len(out), 3840)
            self.assertTrue(np.isfinite(out).all())


if __name__ == "__main__":
    unittest.main()
