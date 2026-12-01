import configparser
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

from tools.build_plugin import build


class PluginArchiveTests(unittest.TestCase):
    def test_archive_can_be_discovered_by_krita(self):
        with tempfile.TemporaryDirectory() as temp:
            path = build(temp)
            with ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
                metadata = configparser.ConfigParser()
                metadata.read_string(archive.read("export_spritesheet.desktop").decode())
                entry = metadata["Desktop Entry"]
                module = entry["X-KDE-Library"]
                self.assertEqual(entry["ServiceTypes"], "Krita/PythonPlugin")
                self.assertIn(entry["X-KDE-PluginInfo-Version"], path.name)
                self.assertTrue(archive.getinfo(module + "/").is_dir())
                self.assertIn(module + "/" + entry["X-Krita-Manual"], archive.namelist())
                for name in ("__init__.py", "extension.py", "dialog.py", "exporter.py", "preview.py"):
                    source = archive.read(module + "/" + name)
                    compile(source, name, "exec")
                actions = ET.fromstring(archive.read(module + ".action"))
                self.assertIsNotNone(actions.find(".//Action[@name='export_spritesheet']"))
                self.assertNotIn("__pycache__", " ".join(archive.namelist()))
            self.assertEqual(path.read_bytes(), build(Path(temp) / "repeat").read_bytes())
