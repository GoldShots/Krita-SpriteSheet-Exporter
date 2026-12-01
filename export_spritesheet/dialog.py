import math
import os
import traceback

from PyQt5.QtCore import QElapsedTimer, QEvent, Qt, QTimer
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QFileDialog,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressDialog,
    QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .exporter import MAX_SHEET_BYTES, ExportCancelled, export_spritesheet
from .preview import PreviewCanvas


TITLE = "Export Spritesheet"
ERROR_STYLE = "background-color: #8b2f2f; color: white;"


def normalized(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def make_button(text, slot):
    button = QPushButton(text)
    button.setAutoDefault(False)  # Enter in a text box must not press buttons
    button.clicked.connect(lambda _=False: slot())
    return button


class SpritesheetDialog(QDialog):
    def __init__(self, snapshot, initial_rows=None, parent=None):
        super().__init__(parent)
        self.snapshot = snapshot
        self.index = 0                # Position inside the selected animation
        self.updating = True          # Suppresses signals while editing rows
        self.playing_range = None
        self.next_due = 0.0
        self.preview_timer = QTimer(self)   # Waits briefly while you type
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(150)
        self.preview_timer.timeout.connect(self.show_preview)
        self.play_timer = QTimer(self)
        self.play_timer.setTimerType(Qt.PreciseTimer)
        self.play_timer.setSingleShot(True)
        self.play_timer.timeout.connect(self.tick)
        self.clock = QElapsedTimer()
        self.setWindowTitle(TITLE)
        self.setWindowFlags(
            (self.windowFlags() | Qt.WindowMaximizeButtonHint)
            & ~Qt.WindowContextHelpButtonHint)
        self.setSizeGripEnabled(True)
        self.build_ui()
        if initial_rows is None:
            initial_rows = [("animation", snapshot.playback_start, snapshot.playback_end)]
        for row in initial_rows:
            self.append_row(*row)
        self.updating = False
        if self.table.rowCount():
            self.table.setCurrentCell(0, 0)
        self.rows_changed()
        self.fit_to_screen(parent)

    # ---------- Layout ----------
    def build_ui(self):
        metrics = self.fontMetrics()
        left = QWidget()
        left_layout = QVBoxLayout(left)
        heading = QLabel("<b>Animations</b> (top to bottom = PNG row order)")
        heading.setWordWrap(True)
        left_layout.addWidget(heading)
        explanation = QLabel(
            "Start and End are Krita timeline frame numbers. "
            "Both are included. The timeline starts at frame 0.")
        explanation.setWordWrap(True)
        left_layout.addWidget(explanation)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([
            "Animation name", "Start\ntimeline frame",
            "End\ntimeline frame", "Frames\nto export"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        number_width = metrics.horizontalAdvance("timeline frame") + 24
        for column in (1, 2, 3):
            self.table.setColumnWidth(column, number_width)
        row_height = metrics.height() + 18
        self.table.verticalHeader().setDefaultSectionSize(row_height)
        self.table.setMinimumWidth(
            metrics.horizontalAdvance("x") * 24 + number_width * 3 + 40)
        self.table.setMinimumHeight(
            header.sizeHint().height() + row_height * 3 + 8)
        self.table.currentCellChanged.connect(self.current_cell_changed)
        left_layout.addWidget(self.table, 1)
        row_buttons = QHBoxLayout()
        self.add_button = make_button("Add", self.add_row)
        self.remove_button = make_button("Remove", self.remove_row)
        self.up_button = make_button("Move Up", lambda: self.move_row(-1))
        self.down_button = make_button("Move Down", lambda: self.move_row(1))
        for button in (self.add_button, self.remove_button,
                       self.up_button, self.down_button):
            row_buttons.addWidget(button)
        left_layout.addLayout(row_buttons)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.preview_title = QLabel()
        self.preview_title.setTextFormat(Qt.PlainText)
        right_layout.addWidget(self.preview_title)
        self.canvas = PreviewCanvas()
        right_layout.addWidget(self.canvas, 1)
        self.position_label = QLabel()
        self.position_label.setAlignment(Qt.AlignCenter)
        right_layout.addWidget(self.position_label)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("Preview frame within selected animation")
        self.slider.setPageStep(1)
        self.slider.valueChanged.connect(self.scrub)
        right_layout.addWidget(self.slider)
        controls = QHBoxLayout()
        self.previous_button = make_button("◀ Previous", lambda: self.step(-1))
        self.play_button = make_button("Play", self.toggle_playback)
        self.next_button = make_button("Next ▶", lambda: self.step(1))
        self.loop_box = QCheckBox("Loop")
        self.loop_box.setChecked(True)
        for widget in (self.previous_button, self.play_button,
                       self.next_button, self.loop_box):
            controls.addWidget(widget)
        right_layout.addLayout(controls)
        note = QLabel(
            "{} FPS. Preview shows the document as it was when this window "
            "opened. If onion skins appear, close this window, turn them off, "
            "and reopen the exporter.".format(
                self.snapshot.fps))
        note.setWordWrap(True)
        right_layout.addWidget(note)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([580, 600])
        scroll = QScrollArea()  # Keeps everything reachable on small screens
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(splitter)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        self.size_label = QLabel()
        self.size_label.setWordWrap(True)
        layout.addWidget(self.size_label)
        self.error_label = QLabel()
        self.error_label.setTextFormat(Qt.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #e65c5c; font-weight: bold;")
        layout.addWidget(self.error_label)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(make_button("Cancel", self.reject))
        self.export_button = make_button("Export...", self.export)
        bottom.addWidget(self.export_button)
        layout.addLayout(bottom)

    def fit_to_screen(self, parent):
        area = QApplication.desktop().availableGeometry(parent or self)
        width = min(1240, area.width() - 30)
        height = min(780, area.height() - 60)
        self.setMinimumSize(min(520, width), min(360, height))
        self.resize(width, height)
        self.move(area.x() + max(0, (area.width() - width) // 2),
                  area.y() + max(0, (area.height() - height - 40) // 2))

    # ---------- Rows ----------
    def append_row(self, name, start, end):
        row = self.table.rowCount()
        self.table.insertRow(row)
        name_edit = QLineEdit(name)
        name_edit.setAccessibleName("Animation name")
        name_edit.setPlaceholderText("Animation name")
        name_edit.textChanged.connect(lambda _: self.rows_changed())
        self.table.setCellWidget(row, 0, name_edit)
        for column, value in ((1, start), (2, end)):
            spin = QSpinBox()
            spin.setAccessibleName("Start timeline frame" if column == 1 else "End timeline frame")
            spin.setRange(0, 999999)
            spin.setValue(value)
            spin.setFocusPolicy(Qt.StrongFocus)
            spin.valueChanged.connect(lambda _: self.rows_changed())
            self.table.setCellWidget(row, column, spin)
        for column in range(3):
            self.table.cellWidget(row, column).installEventFilter(self)
        count = QTableWidgetItem()
        count.setTextAlignment(Qt.AlignCenter)
        self.table.setItem(row, 3, count)

    def eventFilter(self, widget, event):
        # Scrolling the list must not silently change a frame number.
        if (event.type() == QEvent.Wheel and isinstance(widget, QSpinBox)
                and not widget.hasFocus()):
            event.ignore()
            return True
        # Clicking into any field selects that row.
        if event.type() == QEvent.FocusIn and not self.updating:
            for row in range(self.table.rowCount()):
                for column in range(3):
                    if self.table.cellWidget(row, column) is widget:
                        self.table.setCurrentCell(row, column)
        return super().eventFilter(widget, event)

    def row_values(self, row):
        return (self.table.cellWidget(row, 0).text().strip(),
                self.table.cellWidget(row, 1).value(),
                self.table.cellWidget(row, 2).value())

    def set_row_values(self, row, values):
        self.table.cellWidget(row, 0).setText(values[0])
        self.table.cellWidget(row, 1).setValue(values[1])
        self.table.cellWidget(row, 2).setValue(values[2])

    def rows(self):
        return [self.row_values(r) for r in range(self.table.rowCount())]

    def add_row(self):
        self.stop_playback()
        ends = [end for _, _, end in self.rows()]
        start = min(999999, max(ends) + 1) if ends else 0
        self.updating = True
        self.append_row("", start, start)
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)
        self.updating = False
        self.index = 0
        self.rows_changed()
        self.table.cellWidget(self.table.currentRow(), 0).setFocus()

    def remove_row(self):
        row = self.table.currentRow()
        if row < 0:
            return
        self.stop_playback()
        self.updating = True
        self.table.removeRow(row)
        if self.table.rowCount():
            self.table.setCurrentCell(min(row, self.table.rowCount() - 1), 0)
        self.updating = False
        self.index = 0
        self.rows_changed()

    def move_row(self, direction):
        row = self.table.currentRow()
        other = row + direction
        if row < 0 or not 0 <= other < self.table.rowCount():
            return
        self.stop_playback()
        self.updating = True
        first, second = self.row_values(row), self.row_values(other)
        self.set_row_values(row, second)
        self.set_row_values(other, first)
        self.table.setCurrentCell(other, 0)
        self.updating = False
        self.rows_changed()

    def current_cell_changed(self, row, column, previous_row, previous_column):
        if self.updating or row == previous_row:
            return
        self.stop_playback()
        self.index = 0
        self.update_row_buttons()
        self.show_preview()

    def update_row_buttons(self):
        row, count = self.table.currentRow(), self.table.rowCount()
        self.remove_button.setEnabled(row >= 0)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < count - 1)

    # ---------- Validation and sheet size ----------
    def rows_changed(self):
        if self.updating:
            return
        rows = self.rows()
        errors = []
        names = {}
        for row, (name, start, end) in enumerate(rows):
            for column in range(3):
                widget = self.table.cellWidget(row, column)
                widget.setStyleSheet("")
                widget.setToolTip("")
            label = "Row {}{}".format(row + 1, " ({})".format(name) if name else "")
            if not name:
                errors.append((row, 0, label + ": enter an animation name."))
            elif name in names:
                errors.append((row, 0, "{}: this name is already used in row {}. "
                               "Choose another.".format(label, names[name] + 1)))
            else:
                names[name] = row
            if end < start:
                errors.append((row, 2, "{}: end frame {} is before start frame {}. "
                               "Fix Start or End.".format(label, end, start)))
            self.table.item(row, 3).setText(
                str(end - start + 1) if end >= start else "Invalid")
        if not rows:
            self.size_label.setText("Final PNG: add an animation.")
            errors.append((None, None, "Add at least one animation."))
        elif any(end < start for _, start, end in rows):
            self.size_label.setText("Final PNG: fix the frame ranges to see the size.")
        else:
            columns = max(end - start + 1 for _, start, end in rows)
            width = columns * self.snapshot.width
            height = len(rows) * self.snapshot.height
            self.size_label.setText(
                "<b>Final PNG: {} × {} px</b> &nbsp; {} columns × {} rows, "
                "{} × {} px per cell".format(
                    width, height, columns, len(rows),
                    self.snapshot.width, self.snapshot.height))
            if width * height * 4 > MAX_SHEET_BYTES:
                longest = max(range(len(rows)),
                              key=lambda r: rows[r][2] - rows[r][1])
                errors.append((longest, 2, "The PNG is too large. Shorten row {} "
                               "or remove rows.".format(longest + 1)))
        for row, column, message in errors:
            if row is not None:
                widget = self.table.cellWidget(row, column)
                widget.setStyleSheet(ERROR_STYLE)
                widget.setToolTip(message)
        message = errors[0][2] if errors else ""
        if len(errors) > 1:
            message += "  (+{} more)".format(len(errors) - 1)
        self.error_label.setText(message)
        self.error_label.setVisible(bool(errors))
        self.export_button.setEnabled(not errors)
        self.update_row_buttons()
        if self.playing_range is not None and self.current_range() != self.playing_range:
            self.stop_playback()
        self.preview_timer.start()

    # ---------- Preview ----------
    def current_range(self):
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount():
            return None
        _, start, end = self.row_values(row)
        return (start, end) if end >= start else None

    def set_controls_enabled(self, enabled):
        for widget in (self.previous_button, self.play_button,
                       self.next_button, self.slider):
            widget.setEnabled(enabled)

    def show_preview(self):
        self.preview_timer.stop()
        if self.snapshot.busy:
            self.preview_timer.start()
            return False
        row = self.table.currentRow()
        frame_range = self.current_range()
        name = self.row_values(row)[0] if row >= 0 else ""
        self.preview_title.setText(
            "Preview: {}".format(name or "row {}".format(row + 1))
            if row >= 0 else "Preview")
        if frame_range is None:
            self.stop_playback()
            self.set_controls_enabled(False)
            self.position_label.setText("")
            self.canvas.set_message(
                "Select an animation to preview." if row < 0 else
                "Fix row {}: End must not be before Start.".format(row + 1))
            return False
        start, end = frame_range
        count = end - start + 1
        self.index = max(0, min(self.index, count - 1))
        frame = start + self.index
        self.set_controls_enabled(True)
        self.position_label.setText(
            "{} of {} - Timeline frame {}".format(self.index + 1, count, frame))
        self.slider.blockSignals(True)
        self.slider.setRange(0, count - 1)
        self.slider.setValue(self.index)
        self.slider.blockSignals(False)
        try:
            image = self.snapshot.frame(frame)
        except Exception as error:
            traceback.print_exc()
            self.stop_playback()
            self.canvas.set_message("Preview failed: {}".format(error))
            return False
        self.canvas.set_image(image)
        return True

    def scrub(self, value):
        self.stop_playback()
        self.index = value
        self.show_preview()

    def step(self, direction):
        frame_range = self.current_range()
        if frame_range is None:
            return
        self.stop_playback()
        count = frame_range[1] - frame_range[0] + 1
        self.index = (self.index + direction) % count
        self.show_preview()

    def prepare_frames(self, start, end):
        """Render ahead so the first playback runs at the correct speed."""
        if end - start + 1 > self.snapshot.capacity:
            return True  # Too big to cache: play while rendering
        missing = [f for f in range(start, end + 1) if not self.snapshot.has(f)]
        if not missing:
            return True
        progress = QProgressDialog(
            "Preparing preview...", "Cancel", 0, len(missing), self)
        progress.setWindowModality(Qt.ApplicationModal)
        progress.setMinimumDuration(0)
        try:
            progress.show()
            for number, frame in enumerate(missing):
                progress.setValue(number)
                QApplication.processEvents()
                if progress.wasCanceled():
                    return False
                self.snapshot.frame(frame)
            return True
        except Exception as error:
            traceback.print_exc()
            QMessageBox.warning(self, TITLE, "Preview failed:\n{}".format(error))
            return False
        finally:
            progress.reset()
            progress.close()
            progress.deleteLater()

    def toggle_playback(self):
        if self.playing_range is not None:
            self.stop_playback()
            return
        frame_range = self.current_range()
        if frame_range is None or not self.prepare_frames(*frame_range):
            return
        if not self.loop_box.isChecked() and \
                self.index >= frame_range[1] - frame_range[0]:
            self.index = 0
        if not self.show_preview():
            return
        self.playing_range = frame_range
        self.play_button.setText("Pause")
        self.clock.start()
        self.next_due = 1000.0 / self.snapshot.fps
        self.play_timer.start(max(1, math.ceil(self.next_due)))

    def tick(self):
        if self.playing_range is None:
            return
        if self.snapshot.busy:
            self.play_timer.start(16)
            return
        now = self.clock.elapsed()
        if now < self.next_due:
            self.play_timer.start(max(1, math.ceil(self.next_due - now)))
            return
        start, end = self.playing_range
        count = end - start + 1
        if self.index >= count - 1 and not self.loop_box.isChecked():
            self.stop_playback()
            return
        self.index = (self.index + 1) % count
        if not self.show_preview():
            self.stop_playback()
            return
        # Never skip frames: a one-frame flash must always be shown.
        duration = 1000.0 / self.snapshot.fps
        self.next_due += duration
        now = self.clock.elapsed()
        if self.next_due <= now:
            self.next_due = now + duration
        self.play_timer.start(max(1, math.ceil(self.next_due - now)))

    def stop_playback(self):
        self.play_timer.stop()
        self.playing_range = None
        self.play_button.setText("Play")

    # ---------- Export and close ----------
    def choose_output_path(self):
        document_path = self.snapshot.document_path
        if document_path:
            suggested = os.path.splitext(document_path)[0] + "_spritesheet.png"
        else:
            suggested = os.path.join(os.path.expanduser("~"), "spritesheet.png")
        while True:
            path, _ = QFileDialog.getSaveFileName(
                self, "Save spritesheet", suggested, "PNG image (*.png)",
                options=QFileDialog.DontConfirmOverwrite)
            if not path:
                return None
            if not path.lower().endswith(".png"):
                path += ".png"
            json_path = os.path.splitext(path)[0] + ".json"
            suggested = path
            folders = [p for p in (path, json_path) if os.path.isdir(p)]
            if folders:
                QMessageBox.warning(
                    self, TITLE, "A folder already has this name:\n\n{}\n\n"
                    "Choose a different filename.".format("\n".join(folders)))
                continue
            if document_path and normalized(document_path) in (
                    normalized(path), normalized(json_path)):
                QMessageBox.warning(
                    self, TITLE, "That would overwrite your source file. "
                    "Choose a different filename.")
                continue
            existing = [p for p in (path, json_path) if os.path.lexists(p)]
            if existing and QMessageBox.question(
                    self, TITLE, "Replace these files?\n\n" + "\n".join(existing),
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No) != QMessageBox.Yes:
                continue
            return path

    def export(self):
        self.rows_changed()
        if not self.export_button.isEnabled():
            return
        self.stop_playback()
        self.preview_timer.stop()
        path = self.choose_output_path()
        if path is None:
            self.show_preview()
            return
        try:
            json_path = export_spritesheet(self.snapshot, self.rows(), path, self)
        except ExportCancelled:
            QMessageBox.information(
                self, TITLE, "Export cancelled. No output files were changed.")
        except Exception as error:
            traceback.print_exc()
            QMessageBox.critical(self, TITLE, "Export failed:\n{}".format(error))
        else:
            QMessageBox.information(
                self, TITLE, "Export complete:\n{}\n{}".format(path, json_path))
            self.accept()
            return
        self.show_preview()  # Stay open so your rows aren't lost

    def shutdown(self):
        self.play_timer.stop()
        self.preview_timer.stop()

    def done(self, result):
        self.shutdown()
        super().done(result)
