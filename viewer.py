"""Whetstone main window.

Every edit goes through the CommandBus as a schema-valid command — menu
actions and shortcuts only *build* commands; registered handlers apply them to
the ImageDocument and refresh the view. This keeps the UI, the future command
palette, and the AI command box on the identical code path.

Editing works for raster formats Pillow can open; SVG/GIF still display
(via Qt) but edits are disabled.
"""

from __future__ import annotations

import io
import os

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QMainWindow,
    QMessageBox,
)

from commands import CommandBus, CommandError, wrap
from document import ImageDocument
from version import version_string

SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg")


def is_image_file(path: str) -> bool:
    return os.path.isfile(path) and path.lower().endswith(SUPPORTED_EXTENSIONS)


class ImageView(QGraphicsView):
    """Zoomable, pannable view of a single pixmap, with a rubber-band crop mode."""

    crop_picked = Signal(int, int, int, int)  # x, y, width, height in image pixels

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
        self.setBackgroundBrush(Qt.GlobalColor.darkGray)
        self._fit_pending = True
        self._cropping = False
        self._band: tuple[QPointF, QPointF] | None = None
        self.rubberBandChanged.connect(self._band_changed)

    def set_pixmap(self, pixmap: QPixmap, refit: bool = True) -> None:
        self._item.setPixmap(pixmap)
        self._scene.setSceneRect(self._item.boundingRect())
        if refit:
            self.fit()

    def fit(self) -> None:
        if not self._item.pixmap().isNull():
            self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        self._fit_pending = True

    def actual_size(self) -> None:
        self.resetTransform()
        self._fit_pending = False

    def zoom(self, factor: float) -> None:
        self.scale(factor, factor)
        self._fit_pending = False

    def set_crop_mode(self, enabled: bool) -> None:
        self._cropping = enabled
        self._band = None
        if enabled:
            self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().unsetCursor()

    def _band_changed(self, viewport_rect, from_scene: QPointF, to_scene: QPointF) -> None:
        # Qt emits a null viewport rect when the rubber band disappears (mouse
        # release) — keep the last non-null selection so release can use it.
        if self._cropping and not viewport_rect.isNull():
            self._band = (from_scene, to_scene)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().mouseReleaseEvent(event)
        if not (self._cropping and self._band):
            return
        start, end = self._band
        x = max(0, int(min(start.x(), end.x())))
        y = max(0, int(min(start.y(), end.y())))
        right = min(int(self._scene.sceneRect().width()), int(max(start.x(), end.x())))
        bottom = min(int(self._scene.sceneRect().height()), int(max(start.y(), end.y())))
        self.set_crop_mode(False)
        if right - x >= 1 and bottom - y >= 1:
            self.crop_picked.emit(x, y, right - x, bottom - y)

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


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.view = ImageView()
        self.setCentralWidget(self.view)
        self.resize(1100, 750)
        self._path = ""
        self._doc: ImageDocument | None = None
        self._folder_images: list[str] = []

        self.bus = CommandBus()
        for op, handler in {
            "open": self._h_open,
            "save": self._h_save,
            "crop": self._h_pixel_op,
            "rotate": self._h_pixel_op,
            "flip": self._h_pixel_op,
            "resize_image": self._h_pixel_op,
            "resize_canvas": self._h_pixel_op,
            "undo": self._h_undo,
            "redo": self._h_redo,
            "navigate": self._h_navigate,
            "zoom": self._h_zoom,
            "fullscreen": self._h_fullscreen,
        }.items():
            self.bus.register(op, handler)

        self._build_menus()
        self.view.crop_picked.connect(
            lambda x, y, w, h: self._run({"op": "crop", "rect": {"x": x, "y": y, "width": w, "height": h}})
        )
        QShortcut(
            QKeySequence(Qt.Key.Key_Right), self, activated=lambda: self._run({"op": "navigate", "direction": "next"})
        )
        QShortcut(
            QKeySequence(Qt.Key.Key_Left),
            self,
            activated=lambda: self._run({"op": "navigate", "direction": "previous"}),
        )
        self.statusBar().showMessage("Open an image to get started", 5000)
        self._title()

    def _build_menus(self) -> None:
        def action(menu, text: str, shortcut: str | None, slot) -> QAction:
            act = QAction(text, self)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(slot)
            menu.addAction(act)
            return act

        cmd = lambda c: lambda: self._run(c)  # noqa: E731 — tiny command-builder lambdas

        file_menu = self.menuBar().addMenu("&File")
        action(file_menu, "&Open…", "Ctrl+O", self._pick_file)
        action(file_menu, "&Save edited copy", "Ctrl+S", cmd({"op": "save"}))
        file_menu.addSeparator()
        action(file_menu, "&Quit", "Ctrl+Q", self.close)

        edit_menu = self.menuBar().addMenu("&Edit")
        action(edit_menu, "&Undo", "Ctrl+Z", cmd({"op": "undo"}))
        action(edit_menu, "&Redo", "Ctrl+Shift+Z", cmd({"op": "redo"}))
        edit_menu.addSeparator()
        action(edit_menu, "&Crop (drag to select)", "C", lambda: self.view.set_crop_mode(True))
        edit_menu.addSeparator()
        action(edit_menu, "Rotate &clockwise", "R", cmd({"op": "rotate", "degrees": 90}))
        action(edit_menu, "Rotate counter-clock&wise", "Shift+R", cmd({"op": "rotate", "degrees": -90}))
        action(edit_menu, "Rotate &180°", None, cmd({"op": "rotate", "degrees": 180}))
        action(edit_menu, "Flip &horizontal", "H", cmd({"op": "flip", "direction": "horizontal"}))
        action(edit_menu, "Flip &vertical", "V", cmd({"op": "flip", "direction": "vertical"}))

        view_menu = self.menuBar().addMenu("&View")
        action(view_menu, "Zoom &in", "Ctrl++", cmd({"op": "zoom", "mode": "in"}))
        action(view_menu, "Zoom &out", "Ctrl+-", cmd({"op": "zoom", "mode": "out"}))
        action(view_menu, "&Fit to window", "Ctrl+0", cmd({"op": "zoom", "mode": "fit"}))
        action(view_menu, "&Actual size", "Ctrl+1", cmd({"op": "zoom", "mode": "actual"}))
        action(view_menu, "F&ullscreen", "F11", cmd({"op": "fullscreen"}))

    # ---- command plumbing ----------------------------------------------------

    def _run(self, *commands: dict) -> None:
        """Validate and execute commands, surfacing failures in the status bar."""
        try:
            self.bus.execute(wrap(*commands))
        except CommandError as error:
            self.statusBar().showMessage(str(error), 6000)

    def _require_doc(self) -> ImageDocument:
        if self._doc is None:
            raise CommandError("no editable image open (SVG/GIF are view-only for now)")
        return self._doc

    def _h_open(self, command: dict) -> None:
        self.open_image(command["path"])

    def _h_save(self, command: dict) -> None:
        path = self._require_doc().save()
        self.statusBar().showMessage(f"Saved {os.path.basename(path)}", 5000)

    def _h_pixel_op(self, command: dict) -> None:
        doc = self._require_doc()
        doc.apply(command)
        self._refresh(refit=command["op"] != "flip")

    def _h_undo(self, command: dict) -> None:
        self._require_doc().undo(command.get("steps", 1))
        self._refresh()

    def _h_redo(self, command: dict) -> None:
        self._require_doc().redo(command.get("steps", 1))
        self._refresh()

    def _h_navigate(self, command: dict) -> None:
        if not self._folder_images or self._path not in self._folder_images or not self._confirm_discard():
            return
        index = self._folder_images.index(self._path)
        target = {
            "next": (index + 1) % len(self._folder_images),
            "previous": (index - 1) % len(self._folder_images),
            "first": 0,
            "last": len(self._folder_images) - 1,
        }[command["direction"]]
        self.open_image(self._folder_images[target])

    def _h_zoom(self, command: dict) -> None:
        level = command.get("level")
        if level is not None:
            self.view.actual_size()
            self.view.zoom(level)
            return
        {
            "in": lambda: self.view.zoom(1.25),
            "out": lambda: self.view.zoom(0.8),
            "fit": self.view.fit,
            "actual": self.view.actual_size,
        }[command["mode"]]()

    def _h_fullscreen(self, command: dict) -> None:
        enabled = command.get("enabled", not self.isFullScreen())
        self.showFullScreen() if enabled else self.showNormal()

    # ---- document/view glue ---------------------------------------------------

    def open_image(self, path: str) -> bool:
        path = os.path.abspath(path)
        try:
            self._doc = ImageDocument(path)
        except Exception:
            self._doc = None  # Pillow can't edit it; Qt may still display it
        if self._doc is not None:
            pixmap = _pixmap_from_pil(self._doc.image)
        else:
            pixmap = QPixmap(path)
            if pixmap.isNull():
                self.statusBar().showMessage(f"Cannot open {os.path.basename(path)}", 6000)
                return False
        self._path = path
        self.view.set_pixmap(pixmap)
        self._scan_folder()
        self._title(pixmap)
        return True

    def _refresh(self, refit: bool = True) -> None:
        if self._doc is None:
            return
        pixmap = _pixmap_from_pil(self._doc.image)
        self.view.set_pixmap(pixmap, refit=refit)
        self._title(pixmap)

    def _pick_file(self) -> None:
        if not self._confirm_discard():
            return
        patterns = " ".join(f"*{ext}" for ext in SUPPORTED_EXTENSIONS)
        path, _ = QFileDialog.getOpenFileName(self, "Open image", os.path.dirname(self._path), f"Images ({patterns})")
        if path:
            self._run({"op": "open", "path": path})

    def _confirm_discard(self) -> bool:
        if self._doc is None or not self._doc.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved edits",
            "This image has unsaved edits. Discard them?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard

    def _scan_folder(self) -> None:
        folder = os.path.dirname(self._path)
        try:
            names = sorted(os.listdir(folder), key=str.lower)
        except OSError:
            names = []
        self._folder_images = [os.path.join(folder, n) for n in names if is_image_file(os.path.join(folder, n))]

    def _title(self, pixmap: QPixmap | None = None) -> None:
        if not self._path:
            self.setWindowTitle(f"Whetstone {version_string()}")
            return
        edited = "*" if self._doc is not None and self._doc.dirty else ""
        position = ""
        if self._path in self._folder_images:
            position = f"  [{self._folder_images.index(self._path) + 1}/{len(self._folder_images)}]"
        dims = f"  —  {pixmap.width()}x{pixmap.height()}" if pixmap else ""
        self.setWindowTitle(f"{edited}{os.path.basename(self._path)}{dims}{position}  —  Whetstone {version_string()}")


def _pixmap_from_pil(image) -> QPixmap:
    """Pillow image to QPixmap via an in-memory PNG (robust across modes)."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    pixmap = QPixmap()
    pixmap.loadFromData(buffer.getvalue(), "PNG")
    return pixmap
