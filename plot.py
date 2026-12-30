"""Spectrogram colors, axes and lossless high-resolution image export."""
from __future__ import annotations

import ctypes as ct
from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QPointF, QSaveFile, QIODevice
from PySide6.QtGui import (
    QColor, QImage, QFont, QFontMetricsF, QPainter, QPen, QLinearGradient,
    QImageWriter, QColorSpace,
)

from audio import Analysis, AudioError, SIZES, Task

BG = "#101116"
PANEL = "#15171e"
FG = "#f4f5fb"
SUB = "#afb3c2"
MUTED = "#9096aa"
LINE = "#2a2d38"
ACCENT = "#b7a4ff"
SANS = "Adwaita Sans"
MONO = "Adwaita Mono"
COLORS = {
    "Ember": ("05050e", "100931", "271061", "511895", "8322a5", "b8298e",
              "df396b", "f95c48", "ff9a34", "ffdb64", "fffde5"),
    "Classic": ("000007", "070c45", "1022ac", "1563f4", "0ccbea", "29eb8c",
                "beef33", "ffe42c", "ff8221", "ed3028", "ffefed"),
    "Ocean": ("030716", "081939", "123063", "174987", "1165a2", "087fba",
              "0ba2c3", "2bc5b8", "6fe2aa", "bcf7bf", "fffed9"),
    "Viridis": ("150d25", "341753", "482779", "3e4989", "31688e", "26828e",
                "1f9e89", "35b779", "6ece58", "b5de2b", "fde725"),
    "Grayscale": ("000000", "ffffff"),
}
FLOORS = (-60, -80, -100, -120, -140, -160)
ALIGN = Qt.AlignmentFlag


@dataclass(frozen=True)
class View:
    palette: str = "Ember"
    floor: int = -100
    log: bool = False
    grid: bool = False


def font(px, weight=400, *, mono=False):
    f = QFont(MONO if mono else SANS)
    f.setPixelSize(round(px))
    f.setWeight(QFont.Weight(weight))
    return f


def clock_label(seconds, decimals=0):
    base = 10 ** decimals
    ticks = max(0, round(seconds * base))
    whole, fractional = divmod(ticks, base)
    minutes, secs = divmod(whole, 60)
    hours, minutes = divmod(minutes, 60)
    head = f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"
    return head + (f".{fractional:0{decimals}}" if decimals else "")


def frequency_label(hz):
    if hz >= 1000:
        return f"{hz * 0.001:.3f} kHz"
    return f"{hz:.1f} Hz"


def gradient(name, start, end):
    g = QLinearGradient(start, end)
    stops = COLORS[name]
    for i, s in enumerate(stops):
        g.setColorAt(i / (len(stops) - 1), QColor("#" + s))
    return g


@lru_cache(maxsize=None)
def palette_table(name):
    stops = [QColor("#" + s).getRgb()[:3] for s in COLORS[name]]
    result = (ct.c_uint32 * 1024)()
    for i in range(1024):
        u = i / 1023 * (len(stops) - 1)
        a = min(int(u), len(stops) - 2)
        rgb = [round(c + (d - c) * (u - a)) for c, d in zip(stops[a], stops[a + 1])]
        result[i] = 0xff000000 | (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]
    return result


def nice_step(target, *, time=False):
    if time and target >= 1:
        for d in (1, 2, 5, 10, 15, 20, 30, 60, 120, 300, 600, 900, 1200, 1800, 3600):
            if target <= d:
                return d
        target /= 3600
        return nice_step(target) * 3600
    unit = 10 ** math.floor(math.log10(target))
    for scale in (1, 2, 2.5, 5, 10):
        if unit * scale >= target:
            return unit * scale


def points_to_plot(data, log, x, y):
    """Map normalized cursor coordinates to seconds and hertz."""
    low = data.low_hz(log)
    freq = data.nyquist * ((low / data.nyquist) ** y if log else (1 - y))
    return data.duration * x, freq


def info_text(data: Analysis):
    src = data.source
    return "   ·   ".join((clock_label(data.duration, 3), src.format_name, src.sample_rate,
                          src.channel_name))


def plot_rect(width, height, *, exporting=False):
    # Design coordinates. For files these are scaled to the requested PNG size.
    extra = 16 if exporting else 0
    top = 114 if exporting else 38
    return QRectF(70 + extra, top, width - 152 - 2 * extra,
                  height - top - 40 - extra)


def _time_ticks(data, width):
    duration = data.duration
    step = nice_step(duration / max(2, width / (102 if duration >= 3600 else 82)), time=True)
    precision = min(7, max(0, -int(math.floor(math.log10(step))) + (0 if step >= 1 else 1)))
    while precision and abs(step * 10 ** (precision - 1) - round(step * 10 ** (precision - 1))) < 1e-7:
        precision -= 1
    for j in range(math.ceil(duration / step)):
        t = j * step
        yield t / duration, clock_label(t, precision)
    end_precision = max(precision, 2 if duration < 10 or abs(round(duration) - duration) >= 0.005 else 0)
    yield 1.0, clock_label(duration, end_precision)


def _freq_ticks(data, log, height):
    high = data.nyquist
    low = data.low_hz(log)
    if log:
        values = [low]
        for n in range(-2, 9):
            for m in (1, 2, 5):
                v = m * 10 ** n
                if low < v < high:
                    values.append(v)
        values.append(high)
        for f in values:
            label = f"{f/1000:g}k" if f >= 1000 else f"{f:g}"
            yield math.log(high / f) / math.log(high / low), label
    else:
        step = nice_step(high / max(2, height / 41))
        for j in range(math.ceil(high / step)):
            f = j * step
            yield 1 - f / high, f"{f / 1000:g}"
        yield 0.0, f"{high / 1000:g}"


def _spaced_ticks(values, gap):
    """Always include the exact ends, even when they aren't round numbers."""
    first, *middle, last = list(values)
    yield first
    prev = first[0]
    for t in middle:
        if abs(t[0] - prev) >= gap and abs(t[0] - last[0]) >= gap:
            yield t
            prev = t[0]
    yield last


def _title(p, data, width):
    src = data.source
    p.setPen(QColor(FG))
    p.setFont(font(23, 650))
    name = QFontMetricsF(p.font()).elidedText(src.path.name, Qt.TextElideMode.ElideMiddle, width - 64)
    p.drawText(QRectF(32, 15, width - 64, 34), ALIGN.AlignVCenter | ALIGN.AlignLeft, name)
    p.setFont(font(14, 450))
    p.setPen(QColor(SUB))
    p.drawText(QRectF(33, 49, width - 66, 22), ALIGN.AlignVCenter | ALIGN.AlignLeft, info_text(data))
    channel = src.label_for(data.channel)
    analysis = f"{channel}   ·   Hann {data.window:,}"
    p.setFont(font(13, 500))
    p.drawText(QRectF(32, 49, width - 64, 22), ALIGN.AlignVCenter | ALIGN.AlignRight, analysis)


def draw_chart(p: QPainter, rect: QRectF, data: Analysis, view: View, raster: QImage):
    """Draw a screen or export chart from the same coordinate system."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    p.drawImage(rect, raster)
    x, y, w, h = rect.getRect()
    r, b = x + w, y + h
    bar = QRectF(r + 17, y, 12, h)
    p.fillRect(bar, gradient(view.palette, bar.bottomLeft(), bar.topLeft()))
    tick_pen = QPen(QColor("#555968"), 1)
    grid_pen = QPen(QColor(221, 224, 255, 43), 1)
    p.setPen(QColor(SUB))
    p.setFont(font(12, 600))
    p.drawText(QRectF(x - 65, y - 33, 52, 19), ALIGN.AlignVCenter | ALIGN.AlignRight,
               "Hz" if view.log else "kHz")
    p.drawText(QRectF(r + 16, y - 33, 63, 19), ALIGN.AlignVCenter | ALIGN.AlignLeft, "dBFS")
    p.setFont(font(13, 450, mono=True))
    # Keep labels outside the data. Don't tint the plot unless the grid is on.
    for ratio, label in _spaced_ticks(_freq_ticks(data, view.log, h), 23 / h):
        py = round(y + h * ratio)
        if view.grid and 0 < ratio < 1:
            p.setPen(grid_pen)
            p.drawLine(QPointF(x, py), QPointF(r, py))
        p.setPen(tick_pen)
        p.drawLine(QPointF(x - 6, py), QPointF(x - 1, py))
        p.setPen(QColor(SUB))
        p.drawText(QRectF(x - 70, py - 11, 58, 22), ALIGN.AlignVCenter | ALIGN.AlignRight, label)
    min_gap = min(0.4, (94 if data.duration < 1 or data.duration >= 3600 else 77) / w)
    for ratio, label in _spaced_ticks(_time_ticks(data, w), min_gap):
        px = round(x + w * ratio)
        if view.grid and 0 < ratio < 1:
            p.setPen(grid_pen)
            p.drawLine(QPointF(px, y), QPointF(px, b))
        p.setPen(tick_pen)
        p.drawLine(QPointF(px, b), QPointF(px, b + 5))
        p.setPen(QColor(SUB))
        p.drawText(QRectF(px - 76, b + 9, 152, 22), ALIGN.AlignCenter, label)
    step = max(10, int(math.ceil(-view.floor * 26 / h / 10)) * 10)
    ticks = [(v / -view.floor, str(-v).replace("-", "−")) for v in range(0, -view.floor, step)]
    ticks.append((1, f"−{-view.floor}"))
    for ratio, label in _spaced_ticks(ticks, 22 / h):
        py = round(y + h * ratio)
        p.setPen(tick_pen)
        p.drawLine(QPointF(r + 29, py), QPointF(r + 33, py))
        p.setPen(QColor(SUB))
        p.drawText(QRectF(r + 39, py - 11, 48, 22), ALIGN.AlignVCenter | ALIGN.AlignLeft, label)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#454858"), 1))
    p.drawRect(rect)
    p.drawRect(bar)
    p.restore()


def make_image(data, view, size="4K", labels=True, task=None):
    task = task or Task()
    width, height = SIZES[size]
    table = palette_table(view.palette)
    task.emit(0.1, "Rendering spectrogram…", force=True)
    if labels:
        # Size the data raster to the final plot in pixels, never the window.
        scale = width / 1280
        rect = plot_rect(1280, 720, exporting=True)
        raster = data.raster(round(rect.width() * scale), round(rect.height() * scale),
                             view.log, view.floor, table)
        task.check()
        image = QImage(width, height, QImage.Format.Format_RGB32)
        if image.isNull():
            raise AudioError("Not enough memory for this image.")
        image.fill(QColor(BG))
        painter = QPainter(image)
        try:
            painter.scale(scale, scale)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            _title(painter, data, 1280)
            draw_chart(painter, rect, data, view, raster)
        finally:
            painter.end()
    else:
        image = data.raster(width, height, view.log, view.floor, table)
    image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    return image


def save_png(data, view, path, size="4K", labels=True, task=None):
    task = task or Task()
    path = Path(path)
    try:
        if path.resolve() == data.source.path.resolve() or (
            path.exists() and path.samefile(data.source.path)
        ):
            raise AudioError("Choose another name to keep the original audio file safe.")
    except OSError:
        pass
    if path.suffix.lower() != ".png":
        raise AudioError("Choose an output filename ending in .png.")
    image = make_image(data, view, size, labels, task)
    task.emit(0.55, "Saving PNG…", force=True)
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise AudioError(f"Couldn’t create the PNG. {output.errorString()}")
    try:
        writer = QImageWriter(output, b"png")
        writer.setCompression(60)
        if not writer.write(image):
            raise AudioError(f"Couldn’t encode the PNG. {writer.errorString()}")
        task.check()
        if not output.commit():
            raise AudioError(f"Couldn’t save the PNG. {output.errorString()}")
    except BaseException:
        output.cancelWriting()
        raise
    return path
