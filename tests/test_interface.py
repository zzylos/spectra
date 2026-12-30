"""Exercise the real Qt widgets, worker thread, file drop and lossless exports."""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt, QMimeData, QUrl, QPointF, QSettings, QTimer
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImageReader
from PySide6.QtWidgets import QApplication, QFileDialog
from PySide6.QtTest import QTest

from test_audio import wave_file, sine
from spectra import create_application, MainWindow
from audio import AudioError, Cancelled, Task, SIZES, analyze
from plot import View, make_image, save_png, clock_label, palette_table, points_to_plot


def setUpModule():
    global app, settings
    settings = tempfile.TemporaryDirectory()
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, settings.name)
    app = QApplication.instance() or create_application()
    app.setQuitOnLastWindowClosed(False)


def tearDownModule():
    app.processEvents()
    settings.cleanup()


def wait_for(test, timeout=12):
    deadline = time.monotonic() + timeout
    while not test():
        app.processEvents()
        if time.monotonic() >= deadline:
            raise AssertionError("Timed out waiting for a Qt event")
        time.sleep(.005)
    app.processEvents()


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.source = wave_file(cls.root / "test.wav", sine(48000, 6000, 12000))
        cls.data = analyze(cls.source, 1024)

    def test_export_dimensions_and_content(self):
        for name, (width, height) in SIZES.items():
            with self.subTest(size=name):
                target = self.root / (name + ".png")
                save_png(self.data, View(), target, name, labels=name != "8K")
                reader = QImageReader(str(target))
                self.assertTrue(reader.canRead())
                self.assertEqual(reader.size().toTuple(), (width, height))
                image = reader.read()
                self.assertFalse(image.isNull())
                if name == "8K":
                    self.assertGreater(image.pixelColor(width // 2, height * 3 // 4).red(), 200)
                    self.assertLess(image.pixelColor(width // 2, height // 3).red(), 30)
                else:
                    self.assertEqual(image.pixelColor(0, 0).name(), "#101116")
                    self.assertNotEqual(image.pixelColor(width // 2, height // 2).name(), "#101116")
                del image

    def test_view_and_label_settings(self):
        data = self.data
        view = View(palette="Grayscale", floor=-80, log=True, grid=False)
        plot = make_image(data, view, "1080p", labels=False)
        actual = data.raster(1920, 1080, True, -80, palette_table("Grayscale"))
        self.assertEqual(bytes(plot.constBits()), bytes(actual.constBits()))
        self.assertEqual(points_to_plot(data, False, 1, 0), (data.duration, data.nyquist))
        self.assertEqual(points_to_plot(data, True, 0, 1), (0, 20))
        self.assertEqual(clock_label(3670.625, 3), "1:01:10.625")

    def test_source_safety_and_cancelled_save(self):
        original = self.source.read_bytes()
        with self.assertRaises(AudioError):
            save_png(self.data, View(), self.source)
        alias = self.root / "audio.png"
        alias.hardlink_to(self.source)
        with self.assertRaises(AudioError):
            save_png(self.data, View(), alias)
        self.assertEqual(self.source.read_bytes(), original)
        out = self.root / "already-here.png"
        out.write_bytes(b"old file")
        task = Task(lambda v, label: task.stop.set() if v > 0.5 else None)
        with self.assertRaises(Cancelled):
            save_png(self.data, View(), out, "1080p", task=task)
        self.assertEqual(out.read_bytes(), b"old file")
        with self.assertRaises(AudioError):
            save_png(self.data, View(), self.root / "no-directory" / "test.png", "1080p")


class WindowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = wave_file(self.root / "音 demo.wav", sine(48000, 1000, 24000))
        self.window = MainWindow()
        self.window.resize(1160, 740)
        self.window.show()
        app.processEvents()

    def tearDown(self):
        self.window.close()
        wait_for(lambda: self.window.job is None)
        self.window.deleteLater()
        app.processEvents()

    def drop(self, path):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        args = (Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        enter = QDragEnterEvent(QPointF(110, 110), *args)
        QApplication.sendEvent(self.window, enter)
        self.assertTrue(enter.isAccepted())
        self.assertTrue(self.window.overlay.isVisible())
        drop = QDropEvent(QPointF(110, 110), *args)
        QApplication.sendEvent(self.window, drop)
        self.assertTrue(drop.isAccepted())
        self.assertFalse(self.window.overlay.isVisible())

    def ready(self):
        wait_for(lambda: self.window.job is None)
        self.assertIsNotNone(self.window.viewer.data)
        self.assertTrue(self.window.viewer.isVisible())

    def test_drop_inspect_menu_and_save_dialog(self):
        w = self.window
        self.assertTrue(w.home.isVisible())
        self.drop(self.path)
        self.ready()
        self.assertEqual(w.viewer.data.source.path, self.path)
        chart = w.viewer.chart
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.plot().center().toPoint())
        self.assertTrue(chart.pinned)
        self.assertIn("kHz", w.viewer.readout.text)
        self.assertIn("dBFS", w.viewer.readout.text)
        QTest.keyClick(w, Qt.Key.Key_Escape)
        self.assertFalse(chart.pinned)
        QTest.keyClick(w, Qt.Key.Key_G)
        self.assertTrue(w.viewer.view.grid)
        w.viewer.palette_pick.click()
        menu = app.activePopupWidget()
        self.assertIsNotNone(menu)
        menu.actions()[1].trigger()
        menu.close()
        self.assertEqual(w.viewer.view.palette, "Classic")
        w.size_button.click()
        menu = app.activePopupWidget()
        menu.actions()[2].trigger()
        menu.close()
        self.assertEqual(w.resolution, "8K")
        w._set_labels(True)
        w.export_dir = str(self.root)
        dialogs = []

        def accept_save():
            modal = app.activeModalWidget()
            if isinstance(modal, QFileDialog):
                dialogs.append(modal.selectedFiles()[0])
                modal.accept()
            elif modal:
                modal.reject()

        QTimer.singleShot(80, accept_save)
        QTimer.singleShot(4000, lambda: app.activeModalWidget() and app.activeModalWidget().reject())
        w.export_button.click()
        self.ready()
        target = self.root / "音 demo-spectrogram.png"
        self.assertEqual(dialogs, [str(target)])
        self.assertEqual(QImageReader(str(target)).size().toTuple(), (7680, 4320))
        self.assertTrue(w.notice.isVisible())
        self.assertEqual(w.notice.path, target)
        # The offscreen backend has no window manager to reactivate the parent.
        w.activateWindow()
        app.processEvents()
        QTest.keyClick(w, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(w.home.isVisible())
        self.assertIsNone(w.viewer.data)

    def test_failure_preserves_current_plot(self):
        w = self.window
        w.load(self.path)
        self.ready()
        prev = w.viewer.data
        broken = self.root / "empty.flac"
        broken.touch()
        self.drop(broken)
        self.ready()
        self.assertIs(prev, w.viewer.data)
        self.assertTrue(w.notice.isVisible())
        self.assertIsNone(w.notice.path)

    def test_cancel_replace_and_close(self):
        w = self.window
        w.load(self.path)
        w.busy.cancel.click()
        wait_for(lambda: w.job is None)
        self.assertTrue(w.home.isVisible())
        next_track = wave_file(self.root / "new.wav", [0.0] * 100)
        self.drop(self.path)
        self.drop(next_track)
        self.ready()
        self.assertEqual(w.viewer.data.source.path, next_track)
        w.change_analysis(512, -1)
        self.ready()
        self.assertEqual(w.viewer.data.window, 512)
        w.load(self.path)
        w.close()
        wait_for(lambda: not w.isVisible())
        self.assertIsNone(w.job)
