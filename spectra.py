#!/usr/bin/python3
"""Spectra — whole-track spectrogram viewer for KDE and other Qt desktops."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import traceback

from PySide6.QtCore import (
    Qt, QSettings, QStandardPaths, QThread, QTimer, QUrl, Signal, QRectF,
)
from PySide6.QtGui import (
    QPalette, QColor, QIcon, QPainter, QPen, QDesktopServices, QShortcut, QKeySequence,
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QFrame,
    QProgressBar, QFileDialog, QLabel, QDialog,
)

from audio import AUDIO_PATTERNS, ROOT, AudioError, Cancelled, SIZES, Task, analyze
from controls import Brand, Button, ElidedLabel, Welcome, label, icon, options
from plot import FG, SUB, ACCENT, BG, ALIGN, View, font, save_png
from viewer import Viewer, divider

STYLE = """
QToolTip { color: #faf9ff; background: #242631; border: 1px solid #494c5c; padding: 5px; }
QMenu { color: #f3f2f8; background: #20212a; border: 1px solid #414452; padding: 5px; }
QMenu::item { padding: 8px 20px 8px 10px; border-radius: 5px; }
QMenu::item:selected { background: #3b344f; color: #eee8ff; }
QMenu::item:checked { color: #d3bfff; }
QMenu::separator { height: 1px; background: #41424e; margin: 5px 8px; }
QProgressBar { border: 0; background: #2d2d3a; border-radius: 3px; }
QProgressBar::chunk { background: #baa3ff; border-radius: 3px; }
QFrame#notice { border-radius: 12px; border: 1px solid #444454; background-color: #252632; }
"""


def create_application():
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Spectra")
    app.setApplicationDisplayName("Spectra")
    app.setOrganizationName("Spectra")
    app.setDesktopFileName("spectra")
    app.setWindowIcon(QIcon(str(ROOT / "spectra.svg")))
    app.setFont(font(14))
    palette = QPalette()
    for key, color in {
        "Window": BG, "WindowText": FG, "Base": "#171820", "AlternateBase": "#22232e",
        "Text": FG, "Button": "#23242d", "ButtonText": FG,
        "Highlight": ACCENT, "HighlightedText": "#251939", "Light": "#494959",
        "PlaceholderText": SUB, "ToolTipText": FG, "ToolTipBase": "#252632",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, key), QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    return app


class Job(QThread):
    progress = Signal(object, str)

    def __init__(self, operation, *, exporting, window=0):
        super().__init__()
        self.task = Task(self.progress.emit)
        self.operation = operation
        self.exporting = exporting
        self.window = window
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.operation(self.task)
        except Cancelled:
            pass
        except (OSError, AudioError) as exc:
            self.error = str(exc)
        except Exception:
            traceback.print_exc()
            self.error = "The operation could not be completed. Try another file."


def note(parent, glyph, text):
    image = QLabel()
    image.setPixmap(icon(glyph, "#9497aa", 16))
    parent.addWidget(image)
    parent.addSpacing(7)
    parent.addWidget(label(text, 13, 400, "#999eaf"))


class Home(QWidget):
    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(24, 6, 24, 0)
        column.setSpacing(0)
        self.welcome = Welcome()
        column.addWidget(self.welcome, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(3, 15, 3, 17)
        footer.setSpacing(0)
        note(footer, "lock", "Processed locally")
        footer.addStretch(1)
        note(footer, "image", "PNG export up to 8K")
        column.addLayout(footer)


class Busy(QWidget):
    def __init__(self):
        super().__init__()
        col = QVBoxLayout(self)
        col.setSpacing(13)
        col.setContentsMargins(42, 12, 42, 70)
        col.addStretch(1)
        self.title = label("", 23, 600)
        col.addWidget(self.title, 0, ALIGN.AlignHCenter)
        self.file = ElidedLabel(15, 400, centered=True)
        col.addWidget(self.file)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(346, 6)
        col.addWidget(self.bar, 0, ALIGN.AlignHCenter)
        col.addSpacing(12)
        self.cancel = Button("Cancel", tooltip="Cancel  (Esc)")
        col.addWidget(self.cancel, 0, ALIGN.AlignHCenter)
        col.addStretch(1)

    def progress(self, fraction, message):
        if not self.cancel.isEnabled():
            return
        self.bar.setRange(0, 0 if fraction is None else 1000)
        if fraction is not None:
            self.bar.setValue(round(fraction * 1000))
        self.title.setText(message)


class DropOverlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor(15, 13, 24, 240))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(ACCENT), 2, Qt.PenStyle.DashLine))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(20, 20, -20, -20), 17, 17)
            p.setFont(font(29, 650))
            p.setPen(QColor(FG))
            p.drawText(self.rect(), ALIGN.AlignCenter, "Drop to open audio")


class Notice(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("notice")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 9, 8, 9)
        row.setSpacing(10)
        self.symbol = QLabel()
        self.message = label("", 14, 500)
        self.reveal = Button("Show in folder", style="ghost", height=32)
        self.reveal.clicked.connect(self.reveal_folder)
        self.dismiss = Button(glyph="close", style="ghost", height=32, tooltip="Dismiss")
        self.dismiss.clicked.connect(self.hide)
        for item in (self.symbol, self.message, self.reveal, self.dismiss):
            row.addWidget(item)
        self.path = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def reveal_folder(self):
        if self.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.parent)))
        self.hide()

    def display(self, text, path=None):
        success = path is not None
        self.path = path
        self.timer.stop()
        self.symbol.setPixmap(icon("check" if success else "error",
                                   "#70e5ac" if success else "#ff9786", 20))
        self.reveal.setVisible(success)
        self.content = text
        self.place()
        self.show()
        self.raise_()
        self.timer.start(6000 if success else 9000)

    def place(self):
        parent = self.parentWidget()
        reserve = (294 if self.path else 151)
        width = max(200, parent.width() - reserve)
        short = self.message.fontMetrics().elidedText(self.content, Qt.TextElideMode.ElideMiddle, width)
        self.message.setText(short)
        self.message.setToolTip(self.content)
        self.adjustSize()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 74)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.job = None
        self.next_file = None
        self.closing = False
        self.settings = QSettings()
        self.resolution = self.settings.value("export/resolution", "4K")
        if self.resolution not in SIZES:
            self.resolution = "4K"
        self.labels = self.settings.value("export/labels", True, type=bool)
        self.open_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)
        self.export_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        self.setWindowTitle("Spectra")
        self.setAcceptDrops(True)
        self.setMinimumSize(760, 480)
        screen = self.screen().availableGeometry()
        self.resize(min(1160, screen.width() - 60), min(740, screen.height() - 80))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setContentsMargins(26, 17, 24, 17)
        header.setSpacing(0)
        header.addWidget(Brand())
        self.separator = divider(True)
        header.addWidget(self.separator)
        header.addSpacing(16)
        self.tagline = label("Audio spectrogram", 14, 450, SUB)
        header.addWidget(self.tagline)
        header.addStretch(1)
        self.open_button = Button("Open audio", "open", height=38, tooltip="Open audio  (Ctrl+O)")
        self.open_button.clicked.connect(self.choose_file)
        header.addWidget(self.open_button)
        header.addSpacing(10)
        self.export_button = Button("Export PNG", "save", style="primary-left", height=38)
        self.export_button.clicked.connect(self.choose_export)
        header.addWidget(self.export_button)
        self.size_button = Button("", style="primary-right", arrow=True, height=38, tooltip="PNG options")
        self.size_button.clicked.connect(self.export_menu)
        header.addWidget(self.size_button)
        header.addSpacing(10)
        self.help_button = Button("Shortcuts", "keyboard", style="ghost", height=38,
                                  tooltip="Keyboard shortcuts  (?)")
        self.help_button.clicked.connect(self.shortcuts_dialog)
        header.addWidget(self.help_button)
        layout.addLayout(header)
        self.border = divider()
        layout.addWidget(self.border)
        self.stack = QStackedWidget()
        self.home = Home()
        self.home.welcome.openRequested.connect(self.choose_file)
        self.viewer = Viewer()
        self.viewer.reanalyze.connect(self.change_analysis)
        self.viewer.clear_file.connect(self.clear_file)
        self.viewer.toggle_fullscreen.connect(self.fullscreen)
        self.busy = Busy()
        self.busy.cancel.clicked.connect(self.cancel)
        for page in (self.home, self.viewer, self.busy):
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)
        self.notice = Notice(self)
        self.overlay = DropOverlay(self)
        self._refresh()
        self._export_labels()
        for key, callback in [
            ("Ctrl+O", self.choose_file), ("Ctrl+S", self.choose_export),
            ("Ctrl+W", self.clear_file), ("Ctrl+Q", self.close),
            ("F11", self.fullscreen), ("Escape", self.escape),
            ("G", self.toggle_grid), ("?", self.shortcuts_dialog), ("F1", self.shortcuts_dialog),
        ]:
            QShortcut(QKeySequence(key), self, activated=callback)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFocus()

    def _refresh(self):
        loaded = self.viewer.data is not None
        ready = loaded and self.job is None
        self.stack.setCurrentWidget(self.busy if self.job else self.viewer if loaded else self.home)
        self.border.setVisible(loaded or self.job is not None)
        self.open_button.setVisible(ready)
        self.export_button.setVisible(ready)
        self.size_button.setVisible(ready)
        self.help_button.change_text("" if loaded else "Shortcuts")
        self.setWindowTitle(self.viewer.data.source.path.name if loaded else "Spectra")
        self._header_size()

    def _header_size(self):
        detailed = self.viewer.data is None or self.width() >= 842
        self.tagline.setVisible(detailed)
        self.separator.setVisible(detailed)

    def _export_labels(self):
        self.size_button.change_text(self.resolution)
        width, height = SIZES[self.resolution]
        detail = "with labels" if self.labels else "plot only"
        self.export_button.setToolTip(f"Save PNG at {width} × {height}, {detail}  (Ctrl+S)")

    def _set_size(self, value):
        self.resolution = value
        self._export_labels()

    def _set_labels(self, enabled):
        self.labels = enabled
        self._export_labels()

    def export_menu(self):
        items = [(f"{name}     {w} × {h}", name) for name, (w, h) in SIZES.items()]
        options(self.size_button, items, self.resolution, self._set_size, right=True,
                extra=("Include title, axes and scale", self.labels, self._set_labels))

    def choose_file(self):
        if self.job:
            return
        selected, _ = QFileDialog.getOpenFileName(
            self, "Open audio", self.open_dir, f"Audio files ({AUDIO_PATTERNS});;All files (*)"
        )
        if selected:
            self.load(selected)

    def choose_export(self):
        data = self.viewer.data
        if self.job or not data:
            return
        dialog = QFileDialog(self, "Export spectrogram", self.export_dir, "PNG image (*.png)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setDefaultSuffix("png")
        proposed = data.source.path.stem
        while len(os.fsencode(proposed)) > 222:
            proposed = proposed[:-1]
        dialog.selectFile(proposed + "-spectrogram.png")
        if dialog.exec():
            self.export(Path(dialog.selectedFiles()[0]))
        dialog.deleteLater()

    def export(self, path):
        data, view = self.viewer.data, self.viewer.view
        if self.job or not data:
            return
        size, labels = self.resolution, self.labels
        self._start(Job(lambda t: save_png(data, view, path, size, labels, t), exporting=True),
                    Path(path).name)

    def load(self, path, window=0, channel=-1):
        path = Path(path).expanduser().absolute()
        if self.job:
            self.next_file = path
            if not self.job.exporting:
                self.job.task.stop.set()
            return
        self._start(Job(lambda t: analyze(path, window, channel, t), exporting=False, window=window),
                    path.name)

    def change_analysis(self, window, channel):
        data = self.viewer.data
        if data and not self.job and (window != self.viewer.window_size or channel != data.channel):
            self.load(data.source.path, window, channel)

    def _start(self, job, name):
        self.notice.hide()
        self.job = job
        self.busy.file.setText(name)
        self.busy.cancel.setEnabled(True)
        self.busy.progress(None, "Preparing image…" if job.exporting else "Reading audio…")
        job.progress.connect(self.busy.progress)
        job.finished.connect(self._finish)
        self._refresh()
        job.start()

    def _finish(self):
        job, self.job = self.job, None
        job.wait()
        job.deleteLater()
        if self.closing:
            self.close()
            return
        if job.result is not None and job.exporting:
            self.export_dir = str(job.result.parent)
            self.settings.setValue("export/resolution", self.resolution)
            self.settings.setValue("export/labels", self.labels)
        elif job.result is not None and not job.task.stop.is_set():
            self.viewer.set_data(job.result, job.window)
            self.open_dir = str(job.result.source.path.parent)
        self._refresh()
        self.setFocus()
        if job.error and not job.task.stop.is_set():
            self.notice.display(job.error)
        elif job.exporting and job.result is not None:
            self.notice.display(f"Saved {job.result.name}", job.result)
        if self.next_file:
            next_path, self.next_file = self.next_file, None
            self.load(next_path)

    def cancel(self):
        if self.job:
            self.next_file = None
            self.job.task.stop.set()
            self.busy.cancel.setEnabled(False)
            self.busy.title.setText("Cancelling…")

    def clear_file(self):
        if self.job:
            self.cancel()
        elif self.viewer.data:
            self.notice.hide()
            self.viewer.set_data(None)
            self._refresh()
            self.setFocus()

    def toggle_grid(self):
        if self.viewer.data and not self.job:
            self.viewer.grid.click()

    def fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.viewer.expand.glyph = "expand"
        else:
            self.showFullScreen()
            self.viewer.expand.glyph = "back"
        self.viewer.expand.update()

    def escape(self):
        if self.job:
            self.cancel()
        elif self.notice.isVisible():
            self.notice.hide()
        elif self.viewer.chart.pinned:
            self.viewer.chart.clear_position()
        elif self.isFullScreen():
            self.fullscreen()

    def shortcuts_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Keyboard shortcuts")
        col = QVBoxLayout(dlg)
        col.setContentsMargins(26, 20, 26, 20)
        col.setSpacing(14)
        heading = QHBoxLayout()
        heading.addWidget(label("Keyboard shortcuts", 20, 650))
        heading.addStretch(1)
        dismiss = Button(glyph="close", style="ghost", height=32, tooltip="Close")
        dismiss.clicked.connect(dlg.accept)
        heading.addWidget(dismiss)
        col.addLayout(heading)
        col.addWidget(divider())
        for caption, key in [
            ("Open audio", "Ctrl + O"), ("Export PNG", "Ctrl + S"),
            ("Close file", "Ctrl + W"), ("Toggle grid", "G"),
            ("Full screen", "F11"), ("Pin or release a reading", "Click plot"),
            ("Cancel or dismiss", "Esc"), ("Show shortcuts", "F1"),
            ("Quit Spectra", "Ctrl + Q"),
        ]:
            row = QHBoxLayout()
            row.addWidget(label(caption, 14, 450, FG))
            row.addStretch(1)
            row.addWidget(label(key, 13, 500, ACCENT, mono=True))
            col.addLayout(row)
        dlg.setFixedWidth(380)
        dlg.exec()
        dlg.deleteLater()

    @staticmethod
    def _local_file(event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile():
                    return url.toLocalFile()
        return None

    def dragEnterEvent(self, event):
        if self._local_file(event):
            self.overlay.setGeometry(self.rect())
            self.overlay.raise_()
            self.overlay.show()
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dragMoveEvent(self, event):
        if self._local_file(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dragLeaveEvent(self, event):
        self.overlay.hide()
        event.accept()

    def dropEvent(self, event):
        self.overlay.hide()
        path = self._local_file(event)
        if path:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.load(path)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._header_size()
        if self.notice.isVisible():
            self.notice.place()
        if self.overlay.isVisible():
            self.overlay.setGeometry(self.rect())

    def closeEvent(self, event):
        if self.job:
            self.closing = True
            self.cancel()
            event.ignore()
        else:
            event.accept()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Spectra — full-length audio spectrogram viewer")
    parser.add_argument("file", nargs="?", type=Path, help="audio file to open")
    parser.add_argument("--export", metavar="FILE.png", type=Path, help="save a PNG without opening a window")
    parser.add_argument("--size", choices=SIZES, default="4K", help="PNG resolution (default 4K)")
    parser.add_argument("--plot-only", action="store_true", help="omit labels from the PNG")
    args = parser.parse_args(argv)
    if args.export:
        if not args.file:
            parser.error("--export needs an audio file")
        if args.export.exists():
            parser.error("the output file already exists")
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = create_application()
    if args.export:
        try:
            result = save_png(analyze(args.file), View(), args.export, args.size, not args.plot_only)
            print(result)
            return 0
        except (AudioError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    window = MainWindow()
    window.show()
    if args.file:
        QTimer.singleShot(0, lambda: window.load(args.file))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
