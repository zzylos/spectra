"""Small Qt controls and the empty-state illustration for Spectra."""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import Qt, QSize, QRectF, QPointF, Signal
from PySide6.QtGui import (
    QColor, QPainter, QPen, QIcon, QPixmap, QFontMetrics, QLinearGradient,
    QRadialGradient, QPainterPath, QBrush, QImage,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton, QWidget, QVBoxLayout, QLabel, QSizePolicy, QMenu,
)

from plot import font, gradient, ACCENT, FG, SUB, LINE, BG, ALIGN

INK = "#211832"
GLYPHS = {
    "open": '<path d="M3 18V6a2 2 0 0 1 2-2h4l3 3h7a2 2 0 0 1 2 2v1M3 18l2.5-7H22l-2.4 7.2c-.3 1-1 1.8-2.3 1.8H5a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M12 3v12m-4.5-4.5L12 15l4.5-4.5M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4"/>',
    "keyboard": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8"/>',
    "down": '<path d="M6 9l6 6 6-6" stroke-width="2.3"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "wave": '<path d="M2 12h3l3-8 4 16 3-13 3 5h4"/>',
    "channel": '<path d="M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4"/>',
    "axes": '<path d="M4 4v16h16M8 15l4-5 3 2 5-7"/>',
    "range": '<path d="M4 5h16M4 19h16M12 8v8m-3-5 3-3 3 3m-6 2 3 3 3-3"/>',
    "grid": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18m6-18v18M3 9h18M3 15h18"/>',
    "scan": '<circle cx="12" cy="12" r="7"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5M12 12h.1"/>',
    "pin": '<path d="M15 3l6 6-3 1-4 4-1 5-8-8 5-1 4-4 1-3zM9 15l-6 6"/>',
    "check": '<path d="M4 12l5 5L20 6" stroke-width="2.5"/>',
    "error": '<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 3h.1" stroke-width="2.3"/>',
    "lock": '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M4 18l5-5 3 3 4-5 5 6"/><circle cx="9" cy="8.5" r="1.5"/>',
    "expand": '<path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6"/>',
    "back": '<path d="M4 9h6V3m4 0v6h6m0 6h-6v6m-4 0v-6H4"/>',
}


@lru_cache(maxsize=128)
def _renderer(name, color):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.75">'
           f'{GLYPHS[name]}</svg>')
    return QSvgRenderer(svg.encode())


def draw_icon(p, name, color, x, y, size=18):
    _renderer(name, color).render(p, QRectF(x, y, size, size))


def icon(name, color=SUB, size=18):
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    with QPainter(pm) as p:
        draw_icon(p, name, color, 0, 0, size)
    return pm


def palette_icon(name):
    pm = QPixmap(40, 40)
    pm.fill(Qt.GlobalColor.transparent)
    with QPainter(pm) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient(name, QPointF(0, 32), QPointF(40, 8)))
        p.drawRoundedRect(QRectF(0, 6, 40, 28), 6, 6)
    return QIcon(pm)


def label(text, px, weight=400, color=FG, mono=False):
    l = QLabel(text)
    l.setTextFormat(Qt.TextFormat.PlainText)
    l.setFont(font(px, weight, mono=mono))
    l.setStyleSheet(f"color: {color}; background: transparent;")
    return l


class ElidedLabel(QLabel):
    """A plain-text filename that never forces the window beyond the screen."""
    def __init__(self, px=21, weight=600, centered=False):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(font(px, weight))
        self.setFixedHeight(px + 12)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.centered = centered

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setPen(QColor(FG))
            shown = p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, self.width())
            align = ALIGN.AlignHCenter if self.centered else ALIGN.AlignLeft
            p.drawText(self.rect(), ALIGN.AlignVCenter | align, shown)


class Brand(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(148, 40)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            for i, (color, top, bottom) in enumerate((
                ("#9186ff", 20, 24), ("#a668fc", 14, 29), ("#cf66ee", 8, 25),
                ("#f96aae", 14, 32), ("#ff8081", 10, 25), ("#ffa36a", 15, 22),
                ("#ffd27d", 17, 19),
            )):
                p.setPen(QPen(QColor(color), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(2 + i * 5, top), QPointF(2 + i * 5, bottom))
            p.setFont(font(23, 650))
            p.setPen(QColor(FG))
            p.drawText(QRectF(44, 0, 97, 40), ALIGN.AlignLeft | ALIGN.AlignVCenter, "Spectra")


class Button(QAbstractButton):
    def __init__(self, text="", glyph="", *, style="normal", arrow=False, height=36,
                 swatch="", hint="", tooltip="", minimum=0):
        super().__init__()
        self.glyph = glyph
        self.kind = style
        self.arrow = arrow
        self.swatch = swatch
        self.hint = hint
        self.minimum = minimum
        self.setText(text)
        self.setFont(font(15 if height >= 44 else 14, 600 if style.startswith("primary") else 500))
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if tooltip:
            self.setToolTip(tooltip)
            self.setAccessibleName(text or tooltip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self):
        if not self.text():
            return QSize(self.height(), self.height())
        m = QFontMetrics(self.font())
        padding = 32 if self.height() >= 44 else 24
        if self.kind == "ghost":
            padding = 16
        width = padding + m.horizontalAdvance(self.text())
        if self.glyph:
            width += 26
        if self.swatch:
            width += 36
        if self.arrow:
            width += 21
        if self.hint:
            width += 65
        return QSize(max(width, self.minimum), self.height())

    def change_text(self, text):
        self.setText(text)
        self.updateGeometry()
        self.update()

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        primary = self.kind.startswith("primary")
        active = self.isChecked()
        pressed, hot = self.isDown(), self.underMouse() or self.hasFocus()
        fg = "#e6e6ef"
        fill, edge = "#1e2029", "#343642"
        if self.kind == "ghost":
            fill = edge = "#00000000"
            fg = SUB
            if hot:
                fill = "#22242f"
                fg = FG
        elif primary:
            fill = "#ab93ef" if pressed else ("#ccbaff" if hot else ACCENT)
            fg = INK
            edge = fill
        elif active:
            fill, edge, fg = "#39304e", "#74629a", "#d4bfff"
        elif pressed:
            fill, edge = "#353645", "#595c6d"
        elif hot:
            fill, edge = "#292b37", "#474b5c"
        if self.hasFocus() and self.window().isActiveWindow():
            edge = "#e0d1ff" if primary else ACCENT
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(0.5)
            p.setBrush(QColor(fill))
            p.setPen(QPen(QColor(edge), 1))
            radius = 10 if self.height() >= 44 else 8
            rect = QRectF(0.5, 0.5, w - 1, h - 1)
            if self.kind == "primary-left":
                rect.setRight(w + 12)
            elif self.kind == "primary-right":
                rect.setLeft(-12)
            p.drawRoundedRect(rect, radius, radius)
            if self.kind == "primary-right":
                p.setPen(QPen(QColor("#644f9b"), 1))
                p.drawLine(QPointF(0.5, 8), QPointF(0.5, h - 8))
            if not self.text():
                draw_icon(p, self.glyph, fg, (w - 18) / 2, (h - 18) / 2)
                return
            x = 16 if h >= 44 else (8 if self.kind == "ghost" else 12)
            if self.glyph:
                draw_icon(p, self.glyph, fg, x, (h - 18) / 2)
                x += 26
            if self.swatch:
                p.setBrush(gradient(self.swatch, QPointF(x, 0), QPointF(x + 28, 0)))
                p.setPen(QPen(QColor("#5b566a"), 0.8))
                p.drawRoundedRect(QRectF(x, h / 2 - 6, 28, 12), 3, 3)
                x += 36
            p.setPen(QColor(fg))
            p.drawText(QRectF(x, 0, w - x, h), ALIGN.AlignVCenter | ALIGN.AlignLeft, self.text())
            if self.arrow:
                draw_icon(p, "down", fg if primary else SUB, w - 25, (h - 14) / 2, 14)
            if self.hint:
                p.setFont(font(11, 600))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#200b3d22"))
                badge = QRectF(w - 61, h / 2 - 11, 46, 22)
                p.drawRoundedRect(badge, 5, 5)
                p.setPen(QColor("#48376a"))
                p.drawText(badge, ALIGN.AlignCenter, self.hint)


def options(button, items, current, callback, *, right=False, palette=False, extra=None):
    """Use a real Qt menu so keyboard navigation, escape and placement work."""
    menu = QMenu(button)
    menu.setFont(font(14, 500))
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    menu.setMinimumWidth(max(button.width(), 160))
    for text, key in items:
        action = menu.addAction(text)
        if palette:
            action.setIcon(palette_icon(key))
        if key == current:
            action.setCheckable(True)
            action.setChecked(True)
        action.triggered.connect(lambda checked=False, value=key: callback(value))
    if extra:
        menu.addSeparator()
        title, checked, toggle = extra
        action = menu.addAction(title)
        action.setCheckable(True)
        action.setChecked(checked)
        action.triggered.connect(toggle)
    at = button.rect().bottomLeft()
    at.setY(at.y() + 6)
    if right:
        at.setX(button.width() - menu.sizeHint().width())
    menu.popup(button.mapToGlobal(at))


def _bell(x, center, spread):
    return math.exp(-((x - center) / spread) ** 2)


def _landscape(p, rect):
    """A small waterfall spectrum drawn as overlapping, finely spaced ridges."""
    p.save()
    p.translate(rect.left(), rect.top())
    p.scale(rect.width() / 680, rect.height() / 206)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i in range(51):
        z = i / 50
        base = 123 + 62 * z
        ridge = QPainterPath()
        for j in range(431):
            u = j / 430
            x = 26 + 44 * z + (578 + 6 * z) * u
            # Each ridge travels through four independently moving peaks.
            v = u + 0.055 * z
            energy = (
                0.53 * _bell(v, 0.27 + 0.045 * math.sin(5 * z), 0.072 + 0.03 * z)
                + 1.04 * _bell(v, 0.495 - 0.115 * z, 0.072 + 0.06 * z)
                + 0.38 * _bell(v, 0.595 + 0.055 * math.sin(4 * z), 0.20)
                + 0.68 * _bell(v, 0.786 - 0.128 * z, 0.066 + 0.03 * z)
            )
            detail = (0.76 + 0.075 * math.sin(v * 45 + 9 * z)
                      + 0.08 * math.sin(v * 121 - 7 * z) * (1 - z)
                      + 0.06 * math.cos(v * 215 + 11 * z) * (1 - z)
                      + 0.042 * math.sin(v * 487 + 12 * z) * (1 - z))
            envelope = math.sin(math.pi * u) ** 0.8
            wave = (energy * detail * 101 + 4 * math.sin(24 * u + 12 * z) + 5) * (1 - z ** 1.5)
            y = base - envelope * wave
            if j == 0:
                ridge.moveTo(x, y)
            else:
                ridge.lineTo(x, y)
        fill = QPainterPath(ridge)
        fill.lineTo(x, base + 0.6)
        fill.lineTo(26 + 44 * z, base + 0.6)
        fill.closeSubpath()
        shade = QLinearGradient(26 + 44 * z, 0, x, 0)
        for pos, alpha in ((0, 0), (.18, 200), (.82, 200), (1, 0)):
            shade.setColorAt(pos, QColor(18, 18, 28, round(alpha * (1 - z ** 5))))
        p.fillPath(fill, shade)
        line = QLinearGradient(26 + 44 * z, 0, x, 0)
        strength = (1 - z ** 2.7) * (0.8 + 0.2 * math.cos(10 * z))
        for pos, color, alpha in (
            (0, "#7377ff", 0), (.12, "#786aff", 130), (.25, "#9763ff", 230),
            (.39, "#d476ff", 255), (.5, "#ff6aba", 255), (.63, "#ff687e", 240),
            (.76, "#ff9b51", 245), (.87, "#ffcb77", 156), (1, "#ffac6e", 0),
        ):
            c = QColor(color)
            c.setAlpha(round(alpha * strength))
            line.setColorAt(pos, c)
        p.setPen(QPen(QBrush(line), 1.15))
        p.drawPath(ridge)
    p.restore()


class Welcome(QWidget):
    openRequested = Signal()

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._background = None
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(22, 8, 22, 16)
        self.column.setSpacing(0)
        self.column.addStretch(5)
        self.artwork = QWidget()
        self.artwork.setFixedHeight(218)
        self.column.addWidget(self.artwork)
        self.head = label("Drop an audio file here", 32, 650)
        self.column.addWidget(self.head, 0, ALIGN.AlignHCenter)
        self.column.addSpacing(10)
        self.formats = label("WAV, FLAC, MP3, M4A, OGG, Opus and more", 15, 400, SUB)
        self.column.addWidget(self.formats, 0, ALIGN.AlignHCenter)
        self.column.addSpacing(25)
        self.browse = Button("Open audio", "open", style="primary", height=46, hint="Ctrl O")
        self.browse.clicked.connect(self.openRequested)
        self.column.addWidget(self.browse, 0, ALIGN.AlignHCenter)
        self.column.addStretch(8)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.artwork.setFixedHeight(min(229, max(106, round(self.height() * .39))))
        self._background = None

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.openRequested.emit()

    def _paint_backdrop(self, p):
        w, h = self.width(), self.height()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(1, 1, w - 2, h - 2)
        p.setBrush(QColor("#13141b"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(frame, 18, 18)
        pos = self.artwork.geometry()
        height = min(pos.height() - 6, w * .28)
        width = height * 3.3
        middle = pos.bottom() - height * .47
        p.save()
        p.setClipRect(frame.adjusted(8, 1, -8, -1))
        p.translate(w / 2, middle)
        p.scale(1, .64)
        for color, origin in [("#7a43ef", -.17), ("#dc477b", .14)]:
            g = QRadialGradient(origin * width, 0, width * .44)
            c = QColor(color)
            c.setAlpha(32)
            g.setColorAt(0, c)
            c.setAlpha(0)
            g.setColorAt(1, c)
            p.fillRect(QRectF(-w / 2, -h, w, h * 2), g)
        p.restore()
        # Faded measurement dots sit behind, never over, the title and controls.
        p.setPen(Qt.PenStyle.NoPen)
        for j in range(-11, 9):
            for i in range(-29, 30):
                y = middle + j * 17
                distance = (17 * i / (width * .73)) ** 2 + (17 * j / (height * .79)) ** 2
                if distance >= 1 or y < 16 or y > pos.bottom() - 22:
                    continue
                p.setBrush(QColor(192, 185, 234, int(41 * (1 - distance))))
                p.drawEllipse(QPointF(w / 2 + i * 17, y), 0.92, 0.92)
        _landscape(p, QRectF((w - width) / 2, pos.bottom() - height - 3, width, height))
        pen = QPen(QColor("#414251"), 1.25)
        pen.setDashPattern([5, 5])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(frame, 18, 18)

    def paintEvent(self, event):
        key = (self.artwork.geometry(), self.size(), self.devicePixelRatioF())
        if self._background is None or self._background[0] != key:
            dpr = self.devicePixelRatioF()
            image = QImage(self.size() * dpr, QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(dpr)
            image.fill(QColor(BG))
            with QPainter(image) as p:
                self._paint_backdrop(p)
            self._background = key, image
        with QPainter(self) as p:
            p.drawImage(0, 0, self._background[1])
