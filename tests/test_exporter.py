"""Offscreen tests for the PNG, its metadata, cancellation and safe replacement."""

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtWidgets import QApplication


# Import only the renderer. Registering the plugin itself requires a Krita host.
module_path = Path(__file__).resolve().parents[1] / "export_spritesheet" / "exporter.py"
spec = importlib.util.spec_from_file_location("spritesheet_exporter_under_test", module_path)
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.png = self.directory / "character.png"
        self.json = self.directory / "character.json"
        self.document = Mock()
        self.document.width.return_value = 4
        self.document.height.return_value = 3
        self.document.framesPerSecond.return_value = 12
        self.document.fileName.return_value = str(self.directory / "source.kra")
        self.document.currentTime.return_value = 13
        self.document.playBackStartTime.return_value = 10
        self.document.playBackEndTime.return_value = 15
        self.clone = self.document.clone.return_value
        self.clone.currentTime.side_effect = lambda: self.clone.setCurrentTime.call_args.args[0]
        self.clone.projection.side_effect = self.render
        self.frames = exporter.FrameSource(self.document)
        self.addCleanup(self.frames.close)

    def render(self, x, y, width, height):
        self.assertEqual((x, y, width, height), (0, 0, 4, 3))
        image = QImage(width, height, QImage.Format_ARGB32)
        image.fill(0)
        image.setPixelColor(2, 2, QColor(9, 37, 225, 127))
        image.setPixelColor(1, 0, QColor(25, 65, 105, 0))
        if self.clone.currentTime() == 13:
            image.setPixelColor(0, 1, QColor("white"))
        return image

    def test_full_canvas_holds_alignment_and_transparent_padding(self):
        rows = [("attack", 10, 15), ("walk", 6, 9), ("attaque éclair", 11, 15)]
        self.assertEqual((self.frames.playback_start, self.frames.playback_end), (10, 15))
        json_path = exporter.export_spritesheet(self.frames, rows, self.png)
        meta = json.loads(Path(json_path).read_text(encoding="utf-8"))
        self.assertEqual(meta["image"], "character.png")
        self.assertEqual([meta[k] for k in ("version", "fps", "cell_width", "cell_height")],
                         [1, 12, 4, 3])
        self.assertEqual([meta[k] for k in ("columns", "rows", "sheet_width", "sheet_height")],
                         [6, 3, 24, 9])
        self.assertEqual(meta["animations"], [
            {"name": name, "row": row, "frame_count": last - first + 1,
             "source_start": first, "source_end": last}
            for row, (name, first, last) in enumerate(rows)
        ])
        sheet = QImage(str(self.png))
        self.assertEqual((sheet.width(), sheet.height()), (24, 9))
        for row, (_, start, end) in enumerate(rows):
            for column in range(6):
                x, y = column * 4, row * 3
                if start + column > end:
                    self.assertTrue(all(sheet.pixelColor(x + dx, y + dy).alpha() == 0
                                        for dy in range(3) for dx in range(4)))
                    continue
                self.assertEqual(sheet.pixelColor(x + 2, y + 2).getRgb(), (9, 37, 225, 127))
                self.assertEqual(sheet.pixelColor(x + 1, y).getRgb(), (25, 65, 105, 0))
                self.assertEqual(sheet.pixelColor(x, y + 1).alpha(),
                                 255 if start + column == 13 else 0)
        self.document.setCurrentTime.assert_not_called()
        self.assertEqual(self.clone.projection.call_count, 10)  # Reuse overlapping frames.

    def test_existing_outputs_survive_late_cancellation(self):
        self.png.write_bytes(b"old png")
        self.json.write_bytes(b"old json")
        progress = Mock()
        # Cancel after the temporary PNG and JSON have both been written.
        progress.wasCanceled.side_effect = lambda: any(self.directory.glob(".spritesheet_*/sheet.json"))
        with patch.object(exporter, "QProgressDialog", return_value=progress):
            with self.assertRaises(exporter.ExportCancelled):
                exporter.export_spritesheet(self.frames, [("attack", 13, 13)], self.png)
        self.assertEqual(self.png.read_bytes(), b"old png")
        self.assertEqual(self.json.read_bytes(), b"old json")
        self.assertEqual(set(self.directory.iterdir()), {self.png, self.json})

    def test_second_rename_failure_restores_previous_pair(self):
        self.png.write_bytes(b"old png")
        self.json.write_bytes(b"old json")
        replace = os.replace

        def fail_new_json(source, destination):
            if Path(source).name == "sheet.json":
                raise OSError("sidecar write failed")
            replace(source, destination)

        with patch.object(exporter.os, "replace", side_effect=fail_new_json):
            with self.assertRaisesRegex(OSError, "sidecar write failed"):
                exporter.export_spritesheet(self.frames, [("attack", 10, 15)], self.png)
        self.assertEqual(self.png.read_bytes(), b"old png")
        self.assertEqual(self.json.read_bytes(), b"old json")
        self.assertEqual(set(self.directory.iterdir()), {self.png, self.json})

    def test_refuses_to_overwrite_source_document_or_existing_directory(self):
        self.png.write_bytes(b"original sprite")
        self.frames.document_path = str(self.png)
        with self.assertRaises(ValueError):
            exporter.export_spritesheet(self.frames, [("still", 0, 0)], self.png)
        self.assertEqual(self.png.read_bytes(), b"original sprite")
        self.frames.document_path = ""
        self.json.mkdir()
        with self.assertRaises(OSError):
            exporter.export_spritesheet(self.frames, [("still", 0, 0)], self.png)
        self.assertTrue(self.json.is_dir())
        self.assertEqual(self.png.read_bytes(), b"original sprite")

    def test_failed_clone_initialization_closes_clone(self):
        broken = Mock()
        broken.setBatchmode.side_effect = RuntimeError("clone setup failed")
        self.document.clone.return_value = broken
        with self.assertRaisesRegex(RuntimeError, "clone setup failed"):
            exporter.FrameSource(self.document)
        broken.close.assert_called_once()
        self.document.close.assert_not_called()
