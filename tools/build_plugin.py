"""Build the ZIP accepted by Krita's Python Plugin Importer."""

from configparser import ConfigParser
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
MODULE = "export_spritesheet"


def build(destination):
    desktop = ROOT / (MODULE + ".desktop")
    config = ConfigParser()
    config.read(desktop, encoding="utf-8")
    version = config["Desktop Entry"]["X-KDE-PluginInfo-Version"]
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / ("krita-spritesheet-exporter-" + version + ".zip")
    members = {
        MODULE + "/": None,  # Krita 5's importer looks for an explicit directory entry.
        desktop.name: desktop,
        MODULE + ".action": ROOT / (MODULE + ".action"),
        MODULE + "/manual.html": ROOT / MODULE / "manual.html",
        MODULE + "/LICENSE": ROOT / "LICENSE",
    }
    for source in (ROOT / MODULE).glob("*.py"):
        members[MODULE + "/" + source.name] = source

    with NamedTemporaryFile(dir=destination, suffix=".tmp", delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        with ZipFile(temporary, "w") as archive:
            for name, source in sorted(members.items()):
                entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = (0o100644 << 16) if source else (0o40755 << 16) | 0x10
                archive.writestr(entry, source.read_bytes() if source else b"",
                                 compress_type=ZIP_DEFLATED)
        temporary.replace(output)
    finally:
        if temporary.exists():
            temporary.unlink()
    return output


if __name__ == "__main__":
    print(build(ROOT / "dist"))
