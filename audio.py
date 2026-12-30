"""Local-file decoding and the Python interface to the streaming STFT."""
from __future__ import annotations

import ctypes as ct
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from select import select
import subprocess
import tempfile
import threading
from time import monotonic
import weakref

from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parent
WINDOWS = (256, 512, 1024, 2048, 4096, 8192)
SIZES = {"1080p": (1920, 1080), "4K": (3840, 2160), "8K": (7680, 4320)}
AUDIO_PATTERNS = (
    "*.wav *.wave *.flac *.mp3 *.m4a *.m4b *.aac *.ogg *.opus *.oga "
    "*.aif *.aiff *.aifc *.alac *.ape *.wma *.wv *.mka *.ac3 *.dts "
    "*.mp2 *.mpc *.caf *.au *.webm *.mp4 *.mkv *.mov"
)


class AudioError(Exception):
    """An error with a short explanation suitable for the UI."""


class Cancelled(Exception):
    """The user cancelled, replaced the file or closed the window."""


class Task:
    def __init__(self, notify=lambda fraction, message: None):
        self.stop = threading.Event()
        self.notify = notify
        self.last = 0.0

    def check(self):
        if self.stop.is_set():
            raise Cancelled

    def emit(self, fraction, message, *, force=False):
        self.check()
        now = monotonic()
        if force or now - self.last > 0.06:
            self.notify(fraction, message)
            self.last = now


@dataclass(frozen=True)
class Source:
    path: Path
    rate: int
    channels: int
    codec: str
    bits: int
    bitrate: int
    duration_hint: float

    @property
    def channel_name(self):
        return {1: "Mono", 2: "Stereo"}.get(self.channels, f"{self.channels} channels")

    @property
    def format_name(self):
        if self.bits > 0:
            return f"{self.codec}  ·  {self.bits}-bit"
        if self.bitrate > 0:
            return f"{self.codec}  ·  {self.bitrate} kbps"
        return self.codec

    @property
    def sample_rate(self):
        return f"{self.rate / 1000:g} kHz"

    def label_for(self, channel):
        if self.channels == 1:
            return "Mono"
        if channel == -1:
            return "All channels"
        if self.channels == 2:
            return ("Left", "Right")[channel]
        return f"Channel {channel + 1}"


def _number(val):
    try:
        n = float(val)
        return n if math.isfinite(n) and n > 0 else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def _terminate(proc):
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def _probe(path: Path, task: Task) -> Source:
    if not path.is_file():
        raise AudioError("Choose a local audio file that still exists on disk.")
    task.emit(None, "Reading audio details…", force=True)
    args = [
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-select_streams", "a:0", "-show_entries",
        "stream=sample_rate,channels,codec_name,bit_rate,bits_per_raw_sample,bits_per_sample,duration:"
        "format=duration,format_name",
        "-of", "json", "-i", os.fspath(path),
    ]
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        deadline = monotonic() + 30
        try:
            while True:
                task.check()
                try:
                    raw, _ = proc.communicate(timeout=0.12)
                    break
                except subprocess.TimeoutExpired:
                    if monotonic() > deadline:
                        raise AudioError("Reading this file took too long. Try a local copy.")
        finally:
            _terminate(proc)
    if proc.returncode:
        raise AudioError("This file couldn’t be read. Try another audio file.")
    try:
        info = json.loads(raw)
    except ValueError as exc:
        raise AudioError("FFprobe couldn’t read the audio details.") from exc
    streams = info.get("streams")
    if not streams:
        raise AudioError("This file doesn’t contain an audio track.")
    stream = streams[0]
    fmt = info.get("format", {})
    rate = int(_number(stream.get("sample_rate")))
    channels = int(_number(stream.get("channels")))
    if not (0 < rate <= 4_000_000 and 0 < channels <= 64):
        raise AudioError("The sample rate or number of channels is unsupported.")
    duration = _number(stream.get("duration")) or _number(fmt.get("duration"))
    if duration > 365 * 24 * 3600:
        duration = 0
    name = stream.get("codec_name", "audio").upper()
    if name.startswith("PCM_"):
        name = {"wav": "WAV", "aiff": "AIFF"}.get(fmt.get("format_name"), "PCM")
    bits = int(_number(stream.get("bits_per_raw_sample")) or _number(stream.get("bits_per_sample")))
    bitrate = round(_number(stream.get("bit_rate")) / 1000)
    return Source(path, rate, channels, name, bits, bitrate, duration)


def _load_library():
    lib = ct.CDLL(os.fspath(ROOT / "_spectrum.so"))
    ptr, i, f = ct.c_void_p, ct.c_int, ct.c_double
    lib.spectrum_create.argtypes = [i, i, i, ct.c_int64]
    lib.spectrum_create.restype = ptr
    lib.spectrum_free.argtypes = [ptr]
    lib.spectrum_free.restype = None
    lib.spectrum_feed.argtypes = [ptr, ptr, i]
    lib.spectrum_feed.restype = i
    lib.spectrum_finish.argtypes = [ptr]
    lib.spectrum_finish.restype = i
    lib.spectrum_value.argtypes = [ptr, i, i, i, i, f]
    lib.spectrum_value.restype = ct.c_float
    lib.spectrum_render.argtypes = [ptr, i, i, f, i, ptr, ptr]
    lib.spectrum_render.restype = i
    return lib


_lib = _load_library()


def auto_window(src):
    # Keep enough time detail on short clips, with a ~50–100 ms window for music.
    target = src.rate * 0.1
    if src.duration_hint:
        target = min(target, src.duration_hint * src.rate / 32)
    return max((w for w in WINDOWS if w <= target), default=WINDOWS[0])


class Analysis:
    def __init__(self, source, window=0, channel=-1):
        if window and window not in WINDOWS:
            raise AudioError("Choose a supported analysis window.")
        if not -1 <= channel < source.channels:
            raise AudioError("The selected channel isn’t available in this file.")
        self.source = source
        self.window = window or auto_window(source)
        self.channel = channel
        self.frames = self.columns = 0
        hint = round(source.duration_hint * source.rate)
        self._ptr = _lib.spectrum_create(source.channels, channel, self.window, hint)
        if not self._ptr:
            raise AudioError("Couldn’t allocate memory for the spectrogram.")
        self._release = weakref.finalize(self, _lib.spectrum_free, self._ptr)

    @property
    def duration(self):
        return self.frames / self.source.rate

    @property
    def nyquist(self):
        return self.source.rate / 2

    def low_hz(self, log):
        return min(20.0, self.nyquist / 10) if log else 0.0

    def _add(self, chunk):
        count = len(chunk) // (4 * self.source.channels)
        if not _lib.spectrum_feed(self._ptr, chunk, count):
            raise AudioError("Not enough memory to analyze this file.")
        self.frames += count

    def _finish(self):
        self.columns = _lib.spectrum_finish(self._ptr)
        if self.columns < 1:
            raise AudioError("The audio track is empty or couldn’t be decoded.")

    def raster(self, width: int, height: int, log: bool, floor: int, lut) -> QImage:
        if self.columns < 1 or not (0 < width <= 32768 and 0 < height <= 32768):
            raise AudioError("No spectrogram data to draw.")
        if not (-200 <= floor < 0 and len(lut) == 1024):
            raise AudioError("Invalid color scale.")
        image = QImage(width, height, QImage.Format.Format_RGB32)
        if image.isNull():
            raise AudioError("Not enough memory for an image this large.")
        dest = ct.c_char.from_buffer(image.bits())
        if not _lib.spectrum_render(self._ptr, width, height, self.low_hz(log) / self.nyquist,
                                    floor, lut, ct.byref(dest)):
            raise AudioError("The spectrogram could not be rendered.")
        return image

    def level(self, x, y, width, height, log):
        if self.columns < 1 or not (0 <= x < width and 0 <= y < height):
            raise ValueError("Coordinates are outside the plot")
        return _lib.spectrum_value(self._ptr, x, y, width, height, self.low_hz(log) / self.nyquist)


def _decode(data: Analysis, task: Task):
    src = data.source
    # Preserve native sample rate and all channel samples. Do not average stereo
    # before analysis, which can silently erase opposite-phase material.
    args = [
        "ffmpeg", "-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file,pipe",
        "-i", os.fspath(src.path), "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-ar", str(src.rate), "-ac", str(src.channels), "-f", "f32le", "-c:a", "pcm_f32le", "pipe:1",
    ]
    block = src.channels * 4
    expected = src.duration_hint * src.rate
    task.emit(0 if expected else None, "Analyzing audio…", force=True)
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, bufsize=0
    ) as proc:
        try:
            pending = bytearray()
            last_read = monotonic()
            while True:
                task.check()
                if not select([proc.stdout], [], [], 0.12)[0]:
                    if monotonic() - last_read > 60:
                        raise AudioError("Audio decoding stalled. Try a local copy of the file.")
                    continue
                chunk = proc.stdout.read(262144)
                last_read = monotonic()
                pending.extend(chunk)
                if len(pending) >= 131072 or not chunk:
                    take = len(pending) // block * block
                    if take:
                        data._add(bytes(pending[:take]))
                        del pending[:take]
                        task.emit(min(0.99, data.frames / expected) if expected else None,
                                  "Analyzing audio…")
                if not chunk:
                    break
            if proc.wait(timeout=10) or pending:
                errors.seek(0)
                detail = errors.read(600).decode(errors="replace")
                if "Permission denied" in detail:
                    raise AudioError("Permission denied. Choose a file you can read.")
                raise AudioError("FFmpeg couldn’t decode the full track. The file may be damaged.")
        finally:
            _terminate(proc)
    task.check()
    data._finish()


def analyze(path, window=0, channel=-1, task=None):
    task = task or Task()
    try:
        source = _probe(Path(path).expanduser().absolute(), task)
        data = Analysis(source, window, channel)
        _decode(data, task)
        return data
    except FileNotFoundError as exc:
        raise AudioError("Spectra needs FFmpeg and FFprobe on your system.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioError(f"Couldn’t open the audio file. {exc}") from exc
