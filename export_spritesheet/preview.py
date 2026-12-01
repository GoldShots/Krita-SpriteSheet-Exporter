import math

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QPainter, QPixmap
from PyQt5.QtWidgets import QSizePolicy, QWidget


class PreviewCanvas(QWidget):
    """Shows one full canvas cell over a checkerboard with sharp pixels."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = None
        self.message = ""
        self.setMinimumSize(240, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        tile = QPixmap(16, 16)
        tile.fill(QColor(205, 205, 205))
        painter = QPainter(tile)
        painter.fillRect(0, 0, 8, 8, QColor(150, 150, 150))
        painter.fillRect(8, 8, 8, 8, QColor(150, 150, 150))
        painter.end()
        self.checker = QBrush(tile)

    def set_image(self, image):
        self.image = image
        self.message = ""
        self.update()

    def set_message(self, message):
        self.image = None
        self.message = message
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(45, 45, 45))
        if self.image is None:
            painter.setPen(Qt.white)
            painter.drawText(self.rect().adjusted(12, 12, -12, -12),
                             Qt.AlignCenter | Qt.TextWordWrap, self.message)
            return
        # Work in physical screen pixels so Windows scaling doesn't make
        # some art pixels wider than others.
        ratio = self.devicePixelRatioF()
        footer = self.fontMetrics().height() + 6
        width, height = self.image.width(), self.image.height()
        room_w = max(1.0, self.width() * ratio - 16)
        room_h = max(1.0, (self.height() - footer) * ratio - 16)
        fit = min(room_w / width, room_h / height)
        scale = math.floor(fit) if fit >= 1 else fit
        x = math.floor((self.width() * ratio - width * scale) / 2) / ratio
        y = math.floor(((self.height() - footer) * ratio - height * scale) / 2) / ratio
        target = QRectF(x, y, width * scale / ratio, height * scale / ratio)
        painter.setBrushOrigin(target.topLeft())
        painter.fillRect(target, self.checker)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
        painter.drawImage(target, self.image)
        # The outline marks the canvas/cell edge and sits outside the art.
        painter.setPen(QColor(90, 170, 255))
        painter.drawRect(target.adjusted(-1, -1, 1, 1))
        note = "Zoom {:.0f}%".format(scale * 100)
        if scale < 1:
            note += " (reduced: enlarge the window to see more detail)"
        painter.setPen(Qt.white)
        painter.drawText(
            self.rect().adjusted(6, 0, -6, -3),
            Qt.AlignLeft | Qt.AlignBottom, note)
