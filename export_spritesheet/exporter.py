"""Render Krita's timeline into a full-canvas PNG grid and a JSON sidecar."""

import json
import os
import tempfile
from collections import OrderedDict
from contextlib import suppress

from PyQt5.QtCore import QEventLoop, Qt
from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import QApplication, QProgressDialog


MAX_SHEET_BYTES = 1024 ** 3      # 1 GiB of uncompressed pixels
CACHE_BYTES = 256 * 1024 ** 2    # Rendered frames kept for preview/export


class ExportCancelled(Exception):
    pass


class FrameSource:
    """Renders frames from a temporary copy of the document.
    The preview and the exporter both use this, so they see the same pixels.
    The user's real document is never switched to another frame or layer.
    """

    def __init__(self, document):
        document.waitForDone()
        self.width = document.width()
        self.height = document.height()
        if self.width <= 0 or self.height <= 0:
            raise ValueError("The document has no drawable canvas.")
        self.fps = max(1, document.framesPerSecond())
        self.document_path = document.fileName()
        self.playback_start = document.playBackStartTime()
        self.playback_end = document.playBackEndTime()
        if self.playback_start < 0 or self.playback_end < self.playback_start:
            self.playback_start = self.playback_end = max(0, document.currentTime())
        self.capacity = max(1, CACHE_BYTES // (self.width * self.height * 4))
        self.busy = False
        self._cache = OrderedDict()
        self._clone = document.clone()
        if self._clone is None:
            raise RuntimeError("Krita could not create a temporary copy.")
        try:
            self._clone.setBatchmode(True)
            if hasattr(self._clone, "setAutosave"):
                self._clone.setAutosave(False)
            self._clone.waitForDone()
        except Exception:
            self.close()
            raise

    def has(self, frame):
        return frame in self._cache

    def frame(self, frame):
        """The full canvas with all visible layers combined."""
        if frame in self._cache:
            self._cache.move_to_end(frame)
            return self._cache[frame]
        if self.busy:
            raise RuntimeError("A frame is already being rendered.")
        self.busy = True
        try:
            clone = self._clone
            clone.setCurrentTime(frame)
            clone.waitForDone()
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
            clone.refreshProjection()
            clone.waitForDone()
            if clone.currentTime() != frame:
                raise RuntimeError("Krita could not switch to frame {}.".format(frame))
            # Always the whole canvas: no trimming and no re-centering.
            image = clone.projection(0, 0, self.width, self.height)
            if (image.isNull() or image.width() != self.width
                    or image.height() != self.height):
                raise RuntimeError("Krita could not render frame {}.".format(frame))
            image = image.convertToFormat(QImage.Format_ARGB32)
            if image.isNull():
                raise RuntimeError("Not enough memory for frame {}.".format(frame))
        finally:
            self.busy = False
        self._cache[frame] = image
        while len(self._cache) > self.capacity:
            self._cache.popitem(last=False)
        return image

    def close(self):
        self._cache.clear()
        if self._clone is not None:
            clone = self._clone
            self._clone = None
            try:
                clone.waitForDone()
            finally:
                clone.close()


def copy_into_sheet(sheet, image, x, y):
    """Copy pixels byte for byte, without blending or alpha conversion."""
    source_bits = image.constBits()
    source_bits.setsize(image.byteCount())
    pixels = memoryview(source_bits)
    target_bits = sheet.bits()
    target_bits.setsize(sheet.byteCount())
    target = memoryview(target_bits)
    row_bytes = image.width() * 4
    for line in range(image.height()):
        source_start = line * image.bytesPerLine()
        target_start = (y + line) * sheet.bytesPerLine() + x * 4
        target[target_start:target_start + row_bytes] = (
            pixels[source_start:source_start + row_bytes]
        )


def refuse_folder(path):
    if os.path.isdir(path):
        raise OSError(
            "A folder already has this name:\n{}\n"
            "Choose a different filename.".format(path))


def replace_files(pairs, temp_dir):
    """Move finished files into place, restoring old files if a move fails."""
    for _, final in pairs:
        refuse_folder(final)
    backups = []
    installed = []
    try:
        for index, (temporary, final) in enumerate(pairs):
            refuse_folder(final)
            backup = None
            if os.path.lexists(final):
                backup = os.path.join(temp_dir, "backup{}".format(index))
                os.replace(final, backup)
            backups.append((final, backup))
            if backup and os.path.isdir(backup):
                raise OSError("A folder appeared at the output path:\n" + final)
            os.replace(temporary, final)
            installed.append(final)
    except OSError as error:
        # Restore both outputs even if one destination has become inaccessible.
        failures = []
        for final, backup in reversed(backups):
            try:
                if backup:
                    os.replace(backup, final)
                elif final in installed:
                    os.remove(final)
            except OSError as restore_error:
                failures.append(str(restore_error))
        if failures:
            raise OSError(
                "Unable to restore all output files. Recovery folder: {}\n{}".format(
                    temp_dir, "\n".join(failures))
            ) from error
        raise
    for _, backup in backups:
        if backup:
            with suppress(OSError):
                os.remove(backup)


def export_spritesheet(snapshot, animations, png_path, parent=None):
    """animations is a list of (name, first_frame, last_frame), inclusive."""
    png_path = os.fspath(png_path)
    width, height = snapshot.width, snapshot.height
    if not animations or any(start < 0 or end < start for _, start, end in animations):
        raise ValueError("Choose at least one animation with a valid inclusive frame range.")
    columns = max(end - start + 1 for _, start, end in animations)
    rows = len(animations)
    sheet_width, sheet_height = columns * width, rows * height
    total = sum(end - start + 1 for _, start, end in animations)
    json_path = os.path.splitext(png_path)[0] + ".json"
    if os.path.normcase(png_path) == os.path.normcase(json_path):
        raise ValueError("Choose a PNG filename for the spritesheet.")
    source_path = getattr(snapshot, "document_path", "")
    if source_path:
        source_path = os.path.normcase(os.path.realpath(source_path))
        if any(os.path.normcase(os.path.realpath(path)) == source_path
               for path in (png_path, json_path)):
            raise ValueError("Choose an output filename different from the source document.")
    refuse_folder(png_path)
    refuse_folder(json_path)
    if sheet_width * sheet_height * 4 > MAX_SHEET_BYTES:
        raise RuntimeError("The spritesheet is too large.")
    sheet = QImage(sheet_width, sheet_height, QImage.Format_ARGB32)
    if sheet.isNull():
        raise RuntimeError("Not enough memory to create the spritesheet.")
    sheet.fill(0)  # Fully transparent, including unused cells
    progress = QProgressDialog("Preparing...", "Cancel", 0, total + 1, parent)
    progress.setWindowTitle("Export Spritesheet")
    progress.setWindowModality(Qt.ApplicationModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)

    def check_cancel():
        QApplication.processEvents()
        if progress.wasCanceled():
            raise ExportCancelled()

    try:
        progress.show()
        metadata_animations = []
        completed = 0
        for row, (name, start, end) in enumerate(animations):
            # One cell per timeline frame. Holds are deliberately not merged.
            for column, frame in enumerate(range(start, end + 1)):
                progress.setLabelText("Rendering {}: frame {}".format(name, frame))
                progress.setValue(completed)
                check_cancel()
                copy_into_sheet(sheet, snapshot.frame(frame),
                                column * width, row * height)
                completed += 1
            metadata_animations.append({
                "name": name,
                "row": row,
                "frame_count": end - start + 1,
                "source_start": start,
                "source_end": end,
            })
        progress.setLabelText("Saving files...")
        progress.setValue(total)
        check_cancel()
        metadata = {
            "version": 1,
            "image": os.path.basename(png_path),
            "fps": snapshot.fps,
            "cell_width": width,
            "cell_height": height,
            "columns": columns,
            "rows": rows,
            "sheet_width": sheet_width,
            "sheet_height": sheet_height,
            "animations": metadata_animations,
        }
        temp_dir = tempfile.mkdtemp(
            prefix=".spritesheet_", dir=os.path.dirname(os.path.abspath(png_path)))
        temp_png = os.path.join(temp_dir, "sheet.png")
        temp_json = os.path.join(temp_dir, "sheet.json")
        try:
            if not sheet.save(temp_png, "PNG"):
                raise RuntimeError("Could not write the PNG.")
            with open(temp_json, "w", encoding="utf-8") as handle:
                json.dump(metadata, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            check_cancel()
            replace_files([(temp_png, png_path), (temp_json, json_path)], temp_dir)
        finally:
            for temporary in (temp_png, temp_json):
                with suppress(OSError):
                    os.remove(temporary)
            # Removes the folder only if empty, so a stranded backup survives.
            with suppress(OSError):
                os.rmdir(temp_dir)
        return json_path
    finally:
        progress.close()
        progress.deleteLater()
