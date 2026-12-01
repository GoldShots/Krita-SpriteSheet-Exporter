import traceback

from krita import Extension, Krita
from PyQt5.QtWidgets import QMessageBox

from .dialog import SpritesheetDialog
from .exporter import FrameSource


TITLE = "Export Spritesheet"


class ExportSpritesheetExtension(Extension):
    def __init__(self, parent):
        super().__init__(parent)
        self.last_rows = {}

    def setup(self):
        pass

    def createActions(self, window):
        action = window.createAction("export_spritesheet", TITLE + "...", "tools")
        action.triggered.connect(self.run)

    def run(self):
        app = Krita.instance()
        window = app.activeWindow()
        parent = window.qwindow() if window else None
        document = app.activeDocument()
        if document is None:
            QMessageBox.information(parent, TITLE, "Open a document first.")
            return
        try:
            # Untitled documents share the empty filename, but each root has its own UUID.
            key = document.fileName() or document.rootNode().uniqueId().toString()
            source = FrameSource(document)
            try:
                dialog = SpritesheetDialog(source, self.last_rows.get(key), parent)
                try:
                    dialog.exec_()
                    self.last_rows[key] = dialog.rows()
                finally:
                    dialog.shutdown()
                    dialog.deleteLater()
            finally:
                source.close()
        except Exception as error:
            traceback.print_exc()
            QMessageBox.critical(parent, TITLE, "Spritesheet tool failed:\n{}".format(error))
