"""The canvas: a zoomable, pannable image view with drag-out tools.

``ImageView`` hosts one pixmap in a QGraphicsScene and turns mouse gestures
into picked regions/lines/points/paths — the MainWindow converts those into
schema commands. ``ImageTab`` bundles a view with its per-tab document state.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QVBoxLayout,
    QWidget,
)

import theme
from document import ImageDocument

# Tools that drag out a rectangle, and the op each one feeds.
RECT_TOOLS = ("crop", "rect", "highlight", "blur", "redact", "pixelate")


def _checkerboard_brush() -> QBrush:
    tile = QPixmap(32, 32)
    tile.fill(QColor(theme.CHECKER_A))
    painter = QPainter(tile)
    painter.fillRect(0, 0, 16, 16, QColor(theme.CHECKER_B))
    painter.fillRect(16, 16, 16, 16, QColor(theme.CHECKER_B))
    painter.end()
    return QBrush(tile)


class ImageView(QGraphicsView):
    """Zoomable, pannable view with drag-out tools for crop/annotate/redact."""

    region_picked = Signal(str, dict)  # tool, rect {x,y,width,height}
    line_picked = Signal(str, dict)  # tool, {start: point, end: point}
    point_picked = Signal(str, dict)  # tool, point {x,y}
    path_picked = Signal(str, list)  # tool, [point, ...]
    tool_finished = Signal()  # one-shot tool done or Esc — toolbar resets
    cursor_moved = Signal(int, int)  # image coords; (-1, -1) means left the image
    view_changed = Signal()  # zoom / fit / new pixmap / resize

    def __init__(self) -> None:
        super().__init__()
        self._scene = QGraphicsScene(self)
        self._item = QGraphicsPixmapItem()
        self._item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._scene.addItem(self._item)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(theme.CANVAS_DARK))
        self.viewport().setMouseTracking(True)
        self._fit_pending = True
        self._tool: str | None = None
        self._drag_start: QPointF | None = None
        self._preview = None
        self._path_points: list[QPointF] = []
        self._preview_pen = QPen(QColor(theme.PEN_PREVIEW), 0, Qt.PenStyle.DashLine)
        self._proposal_items: list = []

    # ---- AI proposal overlay ---------------------------------------------------

    def show_proposal_rects(self, rects: list[dict]) -> None:
        """Dashed orange outlines showing where an AI plan would act."""
        self.clear_proposal()
        pen = QPen(QColor(theme.PEN_PROPOSAL), 0, Qt.PenStyle.DashLine)
        for rect in rects:
            item = QGraphicsRectItem(rect["x"], rect["y"], rect["width"], rect["height"])
            item.setPen(pen)
            self._scene.addItem(item)
            self._proposal_items.append(item)

    def clear_proposal(self) -> None:
        for item in self._proposal_items:
            self._scene.removeItem(item)
        self._proposal_items = []

    # ---- pixmap / zoom --------------------------------------------------------

    def set_pixmap(self, pixmap: QPixmap, refit: bool = True) -> None:
        self._item.setPixmap(pixmap)
        self._scene.setSceneRect(self._item.boundingRect())
        if refit:
            self.fit()
        self.view_changed.emit()

    def pixmap(self) -> QPixmap:
        return self._item.pixmap()

    def fit(self) -> None:
        if not self._item.pixmap().isNull():
            self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        self._fit_pending = True
        self.view_changed.emit()

    def actual_size(self) -> None:
        self.resetTransform()
        self._fit_pending = False
        self.view_changed.emit()

    def zoom(self, factor: float) -> None:
        self.scale(factor, factor)
        self._fit_pending = False
        self.view_changed.emit()

    def zoom_factor(self) -> float:
        return self.transform().m11()

    def set_background_style(self, style: str) -> None:
        if style == "light":
            self.setBackgroundBrush(QColor(theme.CANVAS_LIGHT))
        elif style == "dark":
            self.setBackgroundBrush(QColor(theme.CANVAS_DARK))
        else:
            self.setBackgroundBrush(_checkerboard_brush())

    # ---- tools ----------------------------------------------------------------

    def set_tool(self, tool: str | None) -> None:
        self._cancel_drag()
        self._tool = tool
        if tool:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().unsetCursor()

    def _cancel_drag(self) -> None:
        if self._preview is not None:
            self._scene.removeItem(self._preview)
            self._preview = None
        self._drag_start = None
        self._path_points = []

    def _clamped(self, scene_point: QPointF) -> QPointF:
        rect = self._scene.sceneRect()
        return QPointF(
            min(max(scene_point.x(), 0.0), rect.width()),
            min(max(scene_point.y(), 0.0), rect.height()),
        )

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.key() == Qt.Key.Key_Escape and self._tool:
            self.set_tool(None)
            self.tool_finished.emit()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if not self._tool or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        point = self._clamped(self.mapToScene(event.position().toPoint()))
        if self._tool == "text":
            self.point_picked.emit("text", {"x": int(point.x()), "y": int(point.y())})
            return
        self._drag_start = point
        if self._tool in RECT_TOOLS:
            self._preview = QGraphicsRectItem()
            self._preview.setPen(self._preview_pen)
        elif self._tool == "arrow":
            self._preview = QGraphicsLineItem()
            self._preview.setPen(self._preview_pen)
        elif self._tool == "freehand":
            self._path_points = [point]
            self._preview = QGraphicsPathItem()
            self._preview.setPen(self._preview_pen)
        if self._preview is not None:
            self._scene.addItem(self._preview)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self._emit_cursor(event)
        if self._drag_start is None or self._preview is None:
            super().mouseMoveEvent(event)
            return
        point = self._clamped(self.mapToScene(event.position().toPoint()))
        if self._tool in RECT_TOOLS:
            x = min(self._drag_start.x(), point.x())
            y = min(self._drag_start.y(), point.y())
            self._preview.setRect(x, y, abs(point.x() - self._drag_start.x()), abs(point.y() - self._drag_start.y()))
        elif self._tool == "arrow":
            self._preview.setLine(self._drag_start.x(), self._drag_start.y(), point.x(), point.y())
        elif self._tool == "freehand":
            last = self._path_points[-1]
            if (point - last).manhattanLength() >= 2:
                self._path_points.append(point)
                path = QPainterPath(self._path_points[0])
                for p in self._path_points[1:]:
                    path.lineTo(p)
                self._preview.setPath(path)

    def _emit_cursor(self, event) -> None:
        if self._item.pixmap().isNull():
            return
        point = self.mapToScene(event.position().toPoint())
        rect = self._scene.sceneRect()
        if rect.contains(point):
            self.cursor_moved.emit(int(point.x()), int(point.y()))
        else:
            self.cursor_moved.emit(-1, -1)

    def leaveEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self.cursor_moved.emit(-1, -1)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self._drag_start is None:
            super().mouseReleaseEvent(event)
            return
        tool = self._tool or ""
        start = self._drag_start
        end = self._clamped(self.mapToScene(event.position().toPoint()))
        points = list(self._path_points)
        self._cancel_drag()
        if tool in RECT_TOOLS:
            x, y = int(min(start.x(), end.x())), int(min(start.y(), end.y()))
            w, h = int(abs(end.x() - start.x())), int(abs(end.y() - start.y()))
            if w >= 2 and h >= 2:
                self.region_picked.emit(tool, {"x": x, "y": y, "width": w, "height": h})
            if tool == "crop":
                self.set_tool(None)
                self.tool_finished.emit()
        elif tool == "arrow":
            if (end - start).manhattanLength() >= 4:
                self.line_picked.emit(
                    tool,
                    {
                        "start": {"x": int(start.x()), "y": int(start.y())},
                        "end": {"x": int(end.x()), "y": int(end.y())},
                    },
                )
        elif tool == "freehand":
            if len(points) >= 2:
                self.path_picked.emit(tool, [{"x": int(p.x()), "y": int(p.y())} for p in points])

    def wheelEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.25 if event.angleDelta().y() > 0 else 0.8)
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        # Keep fit-to-window behavior on resize until the user zooms manually.
        if self._fit_pending:
            self.fit()
        else:
            self.view_changed.emit()


class ImageTab(QWidget):
    """One open image: its view plus the per-tab document state."""

    def __init__(self) -> None:
        super().__init__()
        self.view = ImageView()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.doc: ImageDocument | None = None
        self.path = ""
        self.folder_images: list[str] = []
        self.compare = False

    @property
    def empty(self) -> bool:
        return self.doc is None and not self.path

    @property
    def dirty(self) -> bool:
        return self.doc is not None and self.doc.dirty

    def label(self) -> str:
        star = "*" if self.dirty else ""
        name = os.path.basename(self.path) if self.path else "Untitled"
        return f"{star}{name}"
