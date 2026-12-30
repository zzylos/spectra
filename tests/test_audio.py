"""Deterministic local test signals, including silence, phase and timing checks."""
from __future__ import annotations

import math
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import wave

from audio import analyze, Analysis, AudioError, Cancelled, Source, Task


def wave_file(path, samples, channels=1, rate=48000):
    with wave.open(str(path), "wb") as f:
        f.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        f.writeframes(b"".join(struct.pack("<h", round(x * 32767)) for x in samples))
    return path


def sine(rate, hz, count, amp=0.5):
    return [amp * math.sin(2 * math.pi * i * hz / rate) for i in range(count)]


class AudioTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "Mix [1] — 音 á & %.wav"

    def test_stereo_opposite_polarity_and_sine_level(self):
        samples = sine(48000, 3000, 48000)
        wave_file(self.path, (v for z in samples for v in (z, -z)), 2)
        data = analyze(self.path, window=4096)
        self.assertEqual(data.frames, 48000)
        self.assertEqual(data.source.channels, 2)
        self.assertEqual(data.nyquist, 24000)
        self.assertGreaterEqual(data.columns, 8192)
        # 3 kHz falls in the pixel spanning 3000..3010 Hz.
        self.assertAlmostEqual(data.level(100, 2099, 200, 2400, False), -6.0206, delta=.02)
        self.assertLess(data.level(100, 1399, 200, 2400, False), -95)
        y = int(math.log(24000 / 3000) / math.log(24000 / 20) * 480)
        self.assertAlmostEqual(data.level(100, y, 200, 480, True), -6.0206, delta=.02)

    def test_channel_selector(self):
        tones = sine(48000, 6000, 4800)
        wave_file(self.path, (v for z in tones for v in (0, z)), 2)
        for ch, expected in [(-1, -6.02), (0, -200.0), (1, -6.02)]:
            d = analyze(self.path, window=1024, channel=ch)
            self.assertAlmostEqual(d.level(10, 179, 20, 240, False), expected, delta=.04)
        with self.assertRaises(AudioError):
            analyze(self.path, channel=2)

    def test_very_short_empty_and_bad_files(self):
        for n in (1, 2, 128, 255, 257):
            wave_file(self.path, [0.0] * n)
            d = analyze(self.path)
            self.assertEqual(d.frames, n)
            self.assertEqual(d.level(1, 1, 2, 2, False), -200.0)
        wave_file(self.path, [])
        with self.assertRaises(AudioError):
            analyze(self.path)
        self.path.write_bytes(b"This is not a valid audio stream.")
        with self.assertRaises(AudioError):
            analyze(self.path)
        with self.assertRaises(AudioError):
            analyze(self.root)

    def test_actual_duration_and_peak_preservation(self):
        # Force an inaccurate duration and two compactions. Compare fine/coarse
        # views, including a one-sample impulse near each end.
        src = Source(self.path, 48000, 1, "PCM", 16, 0, 0.01)
        d = Analysis(src, 512)
        samples = [0.0] * 35201
        samples[1] = samples[-2] = 1.0
        start = 0
        for size in (13, 5, 4096, 123, 16384, 15000):
            buf = samples[start:start + size]
            d._add(struct.pack(f"<{len(buf)}f", *buf))
            start += len(buf)
        d._finish()
        self.assertEqual(d.frames, len(samples))
        self.assertGreaterEqual(d.columns, 8192)
        self.assertLess(d.columns, 16384)
        for x in (0, 199):
            self.assertGreater(d.level(x, 40, 200, 100, False), -44)
        self.assertEqual(d.level(90, 40, 200, 100, False), -200)

    def test_nonuniform_chunks_and_overstated_duration(self):
        for frames in (1, 14, 256, 512, 2507, 5003, 20000):
            src = Source(self.path, 48000, 1, "PCM", 16, 0, 3600)
            d = Analysis(src, 256)
            for i in range(0, frames, 127):
                d._add(struct.pack("<f", .25) * min(127, frames - i))
            d._finish()
            self.assertEqual(d.frames, frames)
            self.assertTrue(math.isfinite(d.level(0, 0, 1, 1, True)))

    def test_native_sample_rates_and_codecs(self):
        for hz, extension, encoder in (
            (96000, "flac", "flac"), (44100, "mp3", "libmp3lame"), (48000, "opus", "libopus"),
            (44100, "m4a", "aac"), (32000, "ogg", "libvorbis"), (8000, "aiff", "pcm_s16be"),
        ):
            with self.subTest(extension=extension):
                wave_file(self.path, sine(hz, 1000, hz // 4), rate=hz)
                converted = self.path.with_suffix("." + extension)
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.path), "-c:a", encoder,
                                str(converted)], check=True)
                d = analyze(converted)
                self.assertEqual(d.source.rate, hz)
                self.assertEqual(d.source.channels, 1)
                self.assertAlmostEqual(d.duration, .25, delta=.035)
                h = hz // 200
                self.assertGreater(d.level(20, h - 11, 40, h, False), -10)

    def test_early_cancellation(self):
        wave_file(self.path, [0] * 10)
        task = Task()
        task.stop.set()
        with self.assertRaises(Cancelled):
            analyze(self.path, task=task)
