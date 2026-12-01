"""Run the real Qt dialog offscreen without registering a Krita extension."""

import importlib
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QEventLoop, QTimer
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtWidgets import QApplication, QMessageBox


# Production __init__.py registers with Krita, which is absent in standalone Qt.
package = ModuleType("spritesheet_preview_tests")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "export_spritesheet")]
with patch.dict(sys.modules, {package.__name__: package}):
    dialog = importlib.import_module(package.__name__ + ".dialog")


class FlashSource:
    width = height = 1
    fps = 30
    capacity = 10
    playback_start = 10
    playback_end = 15
    document_path = ""
    busy = False

    def __init__(self):
        self.rendered = []

    def has(self, frame):
        return True

    def frame(self, frame):
        self.rendered.append(frame)
        image = QImage(1, 1, QImage.Format_ARGB32)
        image.fill(QColor("white" if frame == 13 else "blue"))
        return image


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.source = FlashSource()
        self.window = dialog.SpritesheetDialog(self.source)
        self.addCleanup(self.window.close)

    def test_start_edit_moves_flash_to_third_cell(self):
        self.assertEqual(self.window.rows(), [("animation", 10, 15)])
        self.window.slider.setValue(3)
        self.assertEqual(self.window.canvas.image.pixelColor(0, 0), QColor("white"))
        self.window.table.cellWidget(0, 1).setValue(11)
        self.window.slider.setValue(2)
        self.assertEqual(self.window.position_label.text(), "3 of 5 - Timeline frame 13")
        self.assertEqual(self.window.canvas.image.pixelColor(0, 0), QColor("white"))

        self.window.slider.setValue(3)
        self.assertEqual(self.window.canvas.image.pixelColor(0, 0), QColor("blue"))

    def test_playback_keeps_all_holds_and_stops_at_last_cell(self):
        self.window.table.cellWidget(0, 1).setValue(11)
        self.window.loop_box.setChecked(False)
        self.source.rendered.clear()
        loop = QEventLoop()
        self.window.play_timer.timeout.connect(
            lambda: loop.quit() if self.window.playing_range is None else None)
        timeout = QTimer(loop)
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(3000)
        self.window.play_button.click()
        loop.exec_()
        self.assertIsNone(self.window.playing_range)
        self.assertEqual(self.source.rendered, [11, 12, 13, 14, 15])
        self.assertEqual(self.window.position_label.text(), "5 of 5 - Timeline frame 15")

    def test_asks_before_replacing_json_when_png_does_not_exist(self):
        with tempfile.TemporaryDirectory() as folder:
            png = Path(folder, "hero.png")
            sidecar = png.with_suffix(".json")
            sidecar.write_text("prior data", encoding="utf-8")
            with patch.object(dialog.QFileDialog, "getSaveFileName",
                              side_effect=[(str(png), ""), ("", "")]), \
                    patch.object(QMessageBox, "question", return_value=QMessageBox.No) as confirm:
                self.assertIsNone(self.window.choose_output_path())
            self.assertIn(str(sidecar), confirm.call_args.args[2])
            self.assertEqual(sidecar.read_text(encoding="utf-8"), "prior data")
            self.assertFalse(png.exists())
