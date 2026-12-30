"""Interactive frequency/time plot and analysis controls."""
from dataclasses import replace

from PySide6.QtCore import Qt, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QFrame

from audio import WINDOWS, Analysis
from controls import Button, ElidedLabel, label, draw_icon, options
from plot import (
    View, COLORS, FLOORS, SUB, LINE, font, clock_label, frequency_label, draw_chart,
    palette_table, info_text, plot_rect, points_to_plot,
)


def divider(vertical=False):
    line = QFrame()
    line.setStyleSheet(f"background-color: {LINE};")
    if vertical:
        line.setFixedSize(1, 23)
    else:
        line.setFixedHeight(1)
    return line


class Chart(QWidget):
    readout = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setAccessibleName("Spectrogram")
        self.setMinimumHeight(205)
        self.data = None
        self.view = View()
        self.position = None
        self.pinned = False
        self.cache = None
        self.cache_key = None

    def set_data(self, data):
        self.data = data
        self.cache = self.cache_key = None
        self.clear_position()

    def clear_position(self):
        self.pinned = False
        self.position = None
        self.readout.emit("", False)
        self.update()

    def plot(self):
        return plot_rect(self.width(), self.height())

    def _size(self):
        dpr = self.devicePixelRatioF()
        r = self.plot()
        return max(1, round(r.width() * dpr)), max(1, round(r.height() * dpr))

    def _measure(self):
        u, v = self.position
        w, h = self._size()
        x, y = min(w - 1, int(u * w)), min(h - 1, int(v * h))
        db = self.data.level(x, y, w, h, self.view.log)
        sec, hz = points_to_plot(self.data, self.view.log, u, v)
        with_sign = f"{db:.1f}".replace("-", "−") if db > -199.99 else "−∞"
        level = f"{with_sign} dBFS"
        self.readout.emit(f"{clock_label(sec, 3)}   {frequency_label(hz)}   {level}", self.pinned)

    def paintEvent(self, event):
        if self.data is None:
            return
        w, h = self._size()
        v = self.view
        key = (w, h, v.log, v.floor, v.palette)
        if self.cache_key != key:
            self.cache = self.data.raster(w, h, v.log, v.floor, palette_table(v.palette))
            self.cache_key = key
            if self.position:
                self._measure()
        r = self.plot()
        with QPainter(self) as p:
            draw_chart(p, r, self.data, v, self.cache)
            if self.position:
                x = r.left() + self.position[0] * r.width()
                y = r.top() + self.position[1] * r.height()
                p.setClipRect(r)
                for color, width in [(QColor(0, 0, 0, 140), 3), (QColor(255, 255, 255, 215), 1)]:
                    p.setPen(QPen(color, width))
                    p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                    p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setBrush(QColor("#ffc274") if self.pinned else QColor("#ffffff"))
                p.setPen(QPen(QColor("#15151d"), 1.5))
                p.drawEllipse(QPointF(x, y), 4.2, 4.2)

    def _move_to(self, pos):
        r = self.plot()
        self.position = ((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())
        self._measure()
        self.update()

    def mouseMoveEvent(self, event):
        if self.data and self.plot().contains(event.position()):
            self.setCursor(Qt.CursorShape.CrossCursor)
            if not self.pinned:
                self._move_to(event.position())
        else:
            self.leaveEvent(event)

    def mousePressEvent(self, event):
        if self.data and event.button() == Qt.MouseButton.LeftButton and self.plot().contains(event.position()):
            self.pinned = not self.pinned
            self._move_to(event.position())
        else:
            self.clear_position()

    def leaveEvent(self, event):
        self.unsetCursor()
        if not self.pinned:
            self.clear_position()


class Readout(QWidget):
    def __init__(self):
        super().__init__()
        self.setToolTip("Click the plot to pin or release a reading.")
        self.set_value("", False)

    def set_value(self, text, pinned):
        self.text, self.pinned = text, pinned
        self.setAccessibleName(text or "Hover to inspect")
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            value = self.text or "Hover to inspect"
            if self.width() < 300:
                value = value.replace("   ", "  ")
            for px in range(13, 9, -1):
                p.setFont(font(px, 400, mono=bool(self.text)))
                left = self.width() - p.fontMetrics().horizontalAdvance(value)
                if left >= 1:
                    break
            color = "#ffc274" if self.pinned else SUB
            if left >= 26:
                draw_icon(p, "pin" if self.pinned else "scan", color,
                          left - 24, self.height() / 2 - 8, 16)
            p.setPen(QColor(color))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, value)


class Viewer(QWidget):
    reanalyze = Signal(int, int)
    clear_file = Signal()
    toggle_fullscreen = Signal()

    def __init__(self):
        super().__init__()
        self.data = None
        self.window_size = 0
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        heading = QHBoxLayout()
        heading.setContentsMargins(26, 17, 24, 7)
        heading.setSpacing(9)
        file_info = QVBoxLayout()
        file_info.setSpacing(2)
        self.filename = ElidedLabel(21, 650)
        self.details = label("", 14, 400, SUB)
        file_info.addWidget(self.filename)
        file_info.addWidget(self.details)
        heading.addLayout(file_info, 1)
        self.channels = Button("All channels", "channel", arrow=True, tooltip="Audio channel")
        self.channels.clicked.connect(self.channel_menu)
        heading.addWidget(self.channels)
        self.window_pick = Button("Auto", "wave", arrow=True, tooltip="Hann window length in samples")
        self.window_pick.clicked.connect(self.window_menu)
        heading.addWidget(self.window_pick)
        self.close_button = Button(glyph="close", style="ghost", tooltip="Close file  (Ctrl+W)")
        self.close_button.clicked.connect(self.clear_file)
        heading.addWidget(self.close_button)
        col.addLayout(heading)
        self.chart = Chart()
        frame = QHBoxLayout()
        frame.setContentsMargins(12, 0, 12, 9)
        frame.addWidget(self.chart)
        col.addLayout(frame, 1)
        col.addWidget(divider())
        bar = QHBoxLayout()
        bar.setContentsMargins(24, 14, 24, 14)
        bar.setSpacing(8)
        self.palette_pick = Button("Ember", arrow=True, swatch="Ember", tooltip="Color palette")
        self.palette_pick.clicked.connect(self.palette_menu)
        self.scale = Button("Linear", "axes", arrow=True, tooltip="Frequency scale")
        self.scale.clicked.connect(self.scale_menu)
        self.floor = Button("−100 dB", "range", arrow=True, tooltip="Minimum displayed level")
        self.floor.clicked.connect(self.floor_menu)
        self.grid = Button(glyph="grid", tooltip="Toggle grid  (G)")
        self.grid.setCheckable(True)
        self.grid.clicked.connect(lambda active: self.change_view(grid=active))
        for button in (self.palette_pick, self.scale, self.floor, self.grid):
            bar.addWidget(button)
        self.readout = Readout()
        self.chart.readout.connect(self.readout.set_value)
        bar.addWidget(self.readout, 1)
        bar.addSpacing(6)
        bar.addWidget(divider(True))
        bar.addSpacing(3)
        self.expand = Button(glyph="expand", style="ghost", tooltip="Full screen  (F11)")
        self.expand.clicked.connect(self.toggle_fullscreen)
        bar.addWidget(self.expand)
        col.addLayout(bar)

    @property
    def view(self):
        return self.chart.view

    def set_data(self, data: Analysis | None, window=0):
        self.data = data
        self.window_size = window
        self.chart.set_data(data)
        if data is None:
            return
        src = data.source
        self.filename.setText(src.path.name)
        self.filename.setToolTip(str(src.path))
        self.details.setText(info_text(data))
        self.channels.setVisible(src.channels > 1)
        self.channels.change_text(src.label_for(data.channel))
        window_text = f"{window:,}" if window else "Auto"
        self.window_pick.change_text(f"Hann {window_text}")
        self.window_pick.setToolTip(f"Hann window of {data.window:,} samples · "
                                    f"{data.window * 1000 / src.rate:.1f} ms")

    def change_view(self, **kwargs):
        v = replace(self.view, **kwargs)
        if v.log != self.view.log:
            self.chart.clear_position()
        self.chart.view = v
        self.palette_pick.swatch = v.palette
        self.palette_pick.change_text(v.palette)
        self.scale.change_text("Log" if v.log else "Linear")
        self.floor.change_text(f"−{-v.floor} dB")
        self.grid.setChecked(v.grid)
        self.chart.update()

    def channel_menu(self):
        src = self.data.source
        items = [(src.label_for(ch), ch) for ch in range(-1, src.channels)]
        options(self.channels, items, self.data.channel,
                lambda ch: self.reanalyze.emit(self.window_size, ch), right=True)

    def window_menu(self):
        items = [("Automatic", 0)] + [(f"{n:,} samples", n) for n in WINDOWS]
        options(self.window_pick, items, self.window_size,
                lambda w: self.reanalyze.emit(w, self.data.channel), right=True)

    def palette_menu(self):
        options(self.palette_pick, [(n, n) for n in COLORS], self.view.palette,
                lambda name: self.change_view(palette=name), palette=True)

    def scale_menu(self):
        options(self.scale, [("Linear", False), ("Logarithmic", True)], self.view.log,
                lambda log: self.change_view(log=log))

    def floor_menu(self):
        options(self.floor, [(f"−{-f} dBFS", f) for f in FLOORS], self.view.floor,
                lambda floor: self.change_view(floor=floor))
