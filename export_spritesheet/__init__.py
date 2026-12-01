"""Register the exporter when Krita loads this plugin."""

from krita import Krita

from .extension import ExportSpritesheetExtension

app = Krita.instance()
app.addExtension(ExportSpritesheetExtension(app))
