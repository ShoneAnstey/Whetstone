"""Navigator (overview) panel: whole-image thumbnail with a draggable viewport.

The accent rectangle shows what part of the image the canvas is currently
displaying; clicking or dragging inside the panel pans the view there.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

import theme


class NavigatorPanel(QWidget):
    pan_requested = Signal(QPointF)  # scene coords to center the view on

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(180, 140)
        self._source = QPixmap()
        self._thumb = QPixmap()
        self._scene_size = QSize(0, 0)
        self._viewport = QRectF()
        self._dragging = False

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        return QSize(220, 160)

    def set_source(self, pixmap: QPixmap) -> None:
        """Give the panel the full image; a scaled thumb is cached until it changes."""
        if pixmap.cacheKey() == self._source.cacheKey():
            return
        self._source = pixmap
        self._scene_size = pixmap.size()
        self._rescale()
        self.update()

    def set_viewport(self, scene_rect: QRectF) -> None:
        self._viewport = scene_rect
        self.update()

    def clear(self) -> None:
        self._source = QPixmap()
        self._thumb = QPixmap()
        self._viewport = QRectF()
        self.update()

    # ---- geometry ---------------------------------------------------------------

    def _rescale(self) -> None:
        if self._source.isNull():
            self._thumb = QPixmap()
            return
        available = self.size() - QSize(8, 8)
        self._thumb = self._source.scaled(
            available, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )

    def _thumb_origin(self) -> QPointF:
        return QPointF((self.width() - self._thumb.width()) / 2, (self.height() - self._thumb.height()) / 2)

    def _scale(self) -> float:
        if self._thumb.isNull() or not self._scene_size.width():
            return 0.0
        return self._thumb.width() / self._scene_size.width()

    def _widget_to_scene(self, pos: QPointF) -> QPointF:
        scale = self._scale()
        if not scale:
            return QPointF()
        origin = self._thumb_origin()
        return QPointF((pos.x() - origin.x()) / scale, (pos.y() - origin.y()) / scale)

    # ---- events -------------------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802 — Qt naming
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.BG_CANVAS))
        if self._thumb.isNull():
            painter.end()
            return
        origin = self._thumb_origin()
        painter.drawPixmap(origin, self._thumb)
        scale = self._scale()
        if scale and not self._viewport.isNull():
            rect = QRectF(
                origin.x() + self._viewport.x() * scale,
                origin.y() + self._viewport.y() * scale,
                self._viewport.width() * scale,
                self._viewport.height() * scale,
            )
            thumb_rect = QRectF(origin, self._thumb.size().toSizeF())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(theme.ACCENT), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.intersected(thumb_rect.adjusted(0.5, 0.5, -0.5, -0.5)))
        painter.end()

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._rescale()

    def mousePressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.button() == Qt.MouseButton.LeftButton and not self._thumb.isNull():
            self._dragging = True
            self.pan_requested.emit(self._widget_to_scene(event.position()))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self._dragging:
            self.pan_requested.emit(self._widget_to_scene(event.position()))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self._dragging = False
