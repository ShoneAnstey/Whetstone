"""Whetstone main window.

Every edit goes through the CommandBus as a schema-valid command — menu
actions, toolbar tools, the command palette, and shortcuts only *build*
commands; registered handlers apply them to the ImageDocument and refresh
the view. This keeps the UI and the future AI command box on the identical
code path.

Images open in tabs: Open / paste-as-new / New image each get a tab, while
arrow-key folder navigation replaces the image in the current tab. Editing
works for raster formats Pillow can open; SVG (and other Qt-only formats)
still display but are view-only.
"""

from __future__ import annotations

import base64
import io
import os
import shutil
from datetime import datetime

from PIL import ExifTags, Image
from PySide6.QtCore import QBuffer, QPointF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import ai
import export as export_mod
from ai_box import AICommandDialog, AISettingsDialog
from commands import CommandBus, CommandError, wrap
from dialogs import ExportDialog, NewImageDialog, ResizeCanvasDialog, ResizeImageDialog
from document import ImageDocument
from palette import CommandPalette
from version import version_string

SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg")

# Tools that drag out a rectangle, and the op each one feeds.
RECT_TOOLS = ("crop", "rect", "highlight", "blur", "redact", "pixelate")

TOOL_HINTS = {
    "crop": "Crop: drag a region — Esc cancels",
    "rect": "Rectangle: drag to draw an outline",
    "arrow": "Arrow: drag from tail to head",
    "text": "Text: click where the text should go",
    "highlight": "Highlight: drag a region",
    "freehand": "Draw: hold the button and drag",
    "blur": "Blur: drag a region to blur",
    "redact": "Redact: drag a region to black out",
    "pixelate": "Pixelate: drag a region to pixelate",
}

PRESETS = [
    ("Favicon set (16/32/48 + .ico)", "favicon"),
    ("Apple touch icon (180)", "apple-touch-180"),
    ("App icon (512)", "app-icon-512"),
    ("OG image (1200x630)", "og-1200x630"),
    ("Square profile (512)", "square-profile-512"),
    ("Thumbnail (320)", "thumbnail-320"),
]

EXIF_FIELDS = (
    "Make",
    "Model",
    "DateTime",
    "DateTimeOriginal",
    "ExposureTime",
    "FNumber",
    "ISOSpeedRatings",
    "FocalLength",
)


def is_image_file(path: str) -> bool:
    return os.path.isfile(path) and path.lower().endswith(SUPPORTED_EXTENSIONS)


def _human_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _pixmap_from_pil(image: Image.Image) -> QPixmap:
    """Pillow image to QPixmap via an in-memory PNG (robust across modes)."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    pixmap = QPixmap()
    pixmap.loadFromData(buffer.getvalue(), "PNG")
    return pixmap


def _png_bytes_from_qimage(qimage: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    qimage.save(buffer, "PNG")
    return bytes(buffer.data())


def _pil_png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _checkerboard_brush() -> QBrush:
    tile = QPixmap(32, 32)
    tile.fill(QColor(150, 150, 150))
    painter = QPainter(tile)
    painter.fillRect(0, 0, 16, 16, QColor(105, 105, 105))
    painter.fillRect(16, 16, 16, 16, QColor(105, 105, 105))
    painter.end()
    return QBrush(tile)


class ImageView(QGraphicsView):
    """Zoomable, pannable view with drag-out tools for crop/annotate/redact."""

    region_picked = Signal(str, dict)  # tool, rect {x,y,width,height}
    line_picked = Signal(str, dict)  # tool, {start: point, end: point}
    point_picked = Signal(str, dict)  # tool, point {x,y}
    path_picked = Signal(str, list)  # tool, [point, ...]
    tool_finished = Signal()  # one-shot tool done or Esc — toolbar resets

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
        self.setBackgroundBrush(QColor(42, 44, 48))
        self._fit_pending = True
        self._tool: str | None = None
        self._drag_start: QPointF | None = None
        self._preview = None
        self._path_points: list[QPointF] = []
        self._preview_pen = QPen(QColor("#26C6DA"), 0, Qt.PenStyle.DashLine)
        self._proposal_items: list = []

    # ---- AI proposal overlay ---------------------------------------------------

    def show_proposal_rects(self, rects: list[dict]) -> None:
        """Dashed orange outlines showing where an AI plan would act."""
        self.clear_proposal()
        pen = QPen(QColor("#FF9800"), 0, Qt.PenStyle.DashLine)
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

    def pixmap(self) -> QPixmap:
        return self._item.pixmap()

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

    def set_background_style(self, style: str) -> None:
        if style == "light":
            self.setBackgroundBrush(QColor(238, 238, 238))
        elif style == "dark":
            self.setBackgroundBrush(QColor(42, 44, 48))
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


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(self.tabs)
        self.resize(1200, 800)
        self.setAcceptDrops(True)
        self._bg_style = "dark"
        self._color = QColor("#FF3B30")
        self._all_actions: list[tuple[str, QAction]] = []

        self.bus = CommandBus()
        for op, handler in {
            "open": self._h_open,
            "new_image": self._h_new_image,
            "save": self._h_save,
            "save_as": self._h_save_as,
            "overwrite_original": self._h_overwrite_original,
            "export": self._h_export,
            "export_preset": self._h_export_preset,
            "crop": self._h_pixel_op,
            "rotate": self._h_pixel_op,
            "flip": self._h_pixel_op,
            "resize_image": self._h_pixel_op,
            "resize_canvas": self._h_pixel_op,
            "annotate": self._h_pixel_op,
            "blur_region": self._h_pixel_op,
            "redact_region": self._h_pixel_op,
            "paste": self._h_paste,
            "copy_image": self._h_copy_image,
            "copy_path": self._h_copy_path,
            "rename_file": self._h_rename_file,
            "move_file": self._h_move_file,
            "delete_file": self._h_delete_file,
            "open_containing_folder": self._h_open_folder,
            "undo": self._h_undo,
            "redo": self._h_redo,
            "navigate": self._h_navigate,
            "zoom": self._h_zoom,
            "fullscreen": self._h_fullscreen,
            "set_background": self._h_set_background,
            "compare": self._h_compare,
        }.items():
            self.bus.register(op, handler)

        self._build_tool_strip()
        self._build_style_bar()
        self._build_menus()
        self._build_info_dock()
        self.statusBar().showMessage("Open an image to get started", 5000)
        self._update_chrome()

    # ---- tab plumbing ----------------------------------------------------------

    def _current(self) -> ImageTab | None:
        return self.tabs.currentWidget()

    def _require_tab(self) -> ImageTab:
        tab = self._current()
        if tab is None:
            raise CommandError("no image open")
        return tab

    def _require_doc(self) -> ImageDocument:
        tab = self._require_tab()
        if tab.doc is None:
            raise CommandError("no editable image open (SVG is view-only)")
        return tab.doc

    def _require_path(self) -> str:
        tab = self._require_tab()
        if not tab.path:
            raise CommandError("no file on disk for this image yet — use Save As first")
        return tab.path

    def _add_tab(self) -> ImageTab:
        tab = ImageTab()
        tab.view.set_background_style(self._bg_style)
        tab.view.region_picked.connect(self._region_picked)
        tab.view.line_picked.connect(self._line_picked)
        tab.view.point_picked.connect(self._point_picked)
        tab.view.path_picked.connect(self._path_picked)
        tab.view.tool_finished.connect(lambda: self._tool_actions["pan"].setChecked(True))
        self.tabs.addTab(tab, "Untitled")
        self.tabs.setCurrentWidget(tab)
        return tab

    def _tab_for_opening(self) -> ImageTab:
        """Reuse the current tab if it is empty; otherwise open a new one."""
        tab = self._current()
        if tab is not None and tab.empty:
            return tab
        return self._add_tab()

    def _close_tab(self, index: int) -> None:
        tab = self.tabs.widget(index)
        if tab is None or not self._confirm_discard(tab):
            return
        self.tabs.removeTab(index)
        tab.deleteLater()
        self._update_chrome()
        self._update_info()

    def _close_current_tab(self) -> None:
        if self.tabs.count():
            self._close_tab(self.tabs.currentIndex())

    def _cycle_tab(self, step: int) -> None:
        count = self.tabs.count()
        if count > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % count)

    def _tab_changed(self, index: int) -> None:
        tab = self._current()
        self._tool_actions["pan"].setChecked(True)
        if tab is not None:
            tab.view.set_tool(None)
            self.compare_action.setChecked(tab.compare)
        self.statusBar().clearMessage()
        self._update_chrome()
        self._update_info()

    # ---- UI construction -------------------------------------------------------

    def _action(self, menu, text: str, shortcut: str | None, slot, checkable: bool = False) -> QAction:
        act = QAction(text, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.setCheckable(checkable)
        act.triggered.connect(slot)
        menu.addAction(act)
        label = f"{menu.title().replace('&', '')} › {text.replace('&', '').replace('…', '')}"
        self._all_actions.append((label, act))
        return act

    def _build_menus(self) -> None:
        cmd = lambda c: lambda: self._run(c)  # noqa: E731 — tiny command-builder lambdas

        file_menu = self.menuBar().addMenu("&File")
        self._action(file_menu, "&New…", "Ctrl+N", self._new_image_dialog)
        self._action(file_menu, "&Open…", "Ctrl+O", self._pick_files)
        self._action(file_menu, "&Close tab", "Ctrl+W", self._close_current_tab)
        file_menu.addSeparator()
        self._action(file_menu, "&Save edited copy", "Ctrl+S", cmd({"op": "save"}))
        self._action(file_menu, "Save &As…", "Ctrl+Shift+S", self._save_as_dialog)
        self._action(file_menu, "&Export…", "Ctrl+E", self._export_dialog)
        assets = file_menu.addMenu("&Web assets")
        for label, preset in PRESETS:
            self._action(assets, label, None, self._preset_runner(preset))
        self._action(file_menu, "Overwrite original", None, self._overwrite_with_confirm)
        file_menu.addSeparator()
        self._action(file_menu, "&Rename…", "F2", self._rename_dialog)
        self._action(file_menu, "&Move to folder…", None, self._move_dialog)
        self._action(file_menu, "&Delete (to trash)", "Del", cmd({"op": "delete_file"}))
        self._action(file_menu, "Open containing &folder", None, cmd({"op": "open_containing_folder"}))
        file_menu.addSeparator()
        self._action(file_menu, "&Quit", "Ctrl+Q", self.close)

        edit_menu = self.menuBar().addMenu("&Edit")
        self._action(edit_menu, "&Undo", "Ctrl+Z", cmd({"op": "undo"}))
        self._action(edit_menu, "&Redo", "Ctrl+Shift+Z", cmd({"op": "redo"}))
        edit_menu.addSeparator()
        self._action(edit_menu, "&Copy image", "Ctrl+C", cmd({"op": "copy_image"}))
        self._action(edit_menu, "Copy file &path", "Ctrl+Shift+C", cmd({"op": "copy_path"}))
        self._action(edit_menu, "Paste as &new image", "Ctrl+V", cmd({"op": "paste", "mode": "new_image"}))
        self._action(edit_menu, "Paste onto image", "Ctrl+Shift+V", self._paste_onto)
        edit_menu.addSeparator()
        self._action(edit_menu, "Rotate &clockwise", "R", cmd({"op": "rotate", "degrees": 90}))
        self._action(edit_menu, "Rotate counter-clock&wise", "Shift+R", cmd({"op": "rotate", "degrees": -90}))
        self._action(edit_menu, "Rotate &180°", None, cmd({"op": "rotate", "degrees": 180}))
        self._action(edit_menu, "Flip &horizontal", "H", cmd({"op": "flip", "direction": "horizontal"}))
        self._action(edit_menu, "Flip &vertical", "V", cmd({"op": "flip", "direction": "vertical"}))
        edit_menu.addSeparator()
        self._action(edit_menu, "Resize &image…", "Ctrl+R", self._resize_image_dialog)
        self._action(edit_menu, "Resize canva&s…", None, self._resize_canvas_dialog)

        view_menu = self.menuBar().addMenu("&View")
        self._action(view_menu, "Zoom &in", "Ctrl++", cmd({"op": "zoom", "mode": "in"}))
        self._action(view_menu, "Zoom &out", "Ctrl+-", cmd({"op": "zoom", "mode": "out"}))
        self._action(view_menu, "&Fit to window", "Ctrl+0", cmd({"op": "zoom", "mode": "fit"}))
        self._action(view_menu, "&Actual size", "Ctrl+1", cmd({"op": "zoom", "mode": "actual"}))
        self._action(view_menu, "F&ullscreen", "F11", cmd({"op": "fullscreen"}))
        view_menu.addSeparator()
        background = view_menu.addMenu("&Background")
        for style in ("light", "dark", "checkerboard"):
            self._action(background, style.capitalize(), None, cmd({"op": "set_background", "style": style}))
        self.compare_action = self._action(
            view_menu, "C&ompare with original", "O", self._toggle_compare, checkable=True
        )
        self.info_action = self._action(view_menu, "&Info panel", "I", self._toggle_info, checkable=True)
        view_menu.addSeparator()
        self._action(view_menu, "&Next image", "Right", cmd({"op": "navigate", "direction": "next"}))
        self._action(view_menu, "&Previous image", "Left", cmd({"op": "navigate", "direction": "previous"}))
        self._action(view_menu, "Next &tab", "Ctrl+Tab", lambda: self._cycle_tab(1))
        self._action(view_menu, "Previous ta&b", "Ctrl+Shift+Tab", lambda: self._cycle_tab(-1))
        view_menu.addSeparator()
        self._action(view_menu, "Command &palette…", "Ctrl+K", self._show_palette)

        ai_menu = self.menuBar().addMenu("A&I")
        self._action(ai_menu, "AI &command…", "Ctrl+Space", self._show_ai_box)
        self._action(ai_menu, "AI &settings…", None, lambda: AISettingsDialog(self).exec())

    def _build_tool_strip(self) -> None:
        bar = self.addToolBar("Tools")
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, bar)
        bar.setMovable(False)
        self._tool_group = QActionGroup(self)
        self._tool_group.setExclusive(True)
        self._tool_actions: dict[str, QAction] = {}

        def tool(text: str, key: str | None, name: str | None) -> QAction:
            act = QAction(text, self)
            act.setCheckable(True)
            if key:
                act.setShortcut(QKeySequence(key))
            act.triggered.connect(lambda: self._select_tool(name))
            self._tool_group.addAction(act)
            bar.addAction(act)
            self._tool_actions[name or "pan"] = act
            self._all_actions.append((f"Tool › {text}", act))
            return act

        tool("Pan", "Esc", None).setChecked(True)
        tool("Crop", "C", "crop")
        bar.addSeparator()
        tool("Rect", "1", "rect")
        tool("Arrow", "2", "arrow")
        tool("Text", "3", "text")
        tool("Highlight", "4", "highlight")
        tool("Draw", "5", "freehand")
        bar.addSeparator()
        tool("Blur", "6", "blur")
        tool("Redact", "7", "redact")
        tool("Pixelate", "8", "pixelate")

    def _build_style_bar(self) -> None:
        bar = self.addToolBar("Style")
        bar.setMovable(False)

        self._color_button = QToolButton()
        self._color_button.setText("Color")
        self._color_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._color_button.setToolTip("Color used by the annotation tools")
        self._color_button.clicked.connect(self._pick_color)
        self._update_color_button()
        bar.addWidget(self._color_button)

        bar.addWidget(QLabel("  Line width "))
        self._width_spin = QSpinBox(minimum=1, maximum=24, value=4)
        self._width_spin.setSuffix(" px")
        self._width_spin.setToolTip("Stroke width for rectangles, arrows, and drawing")
        bar.addWidget(self._width_spin)

        bar.addWidget(QLabel("  Text size "))
        self._font_spin = QSpinBox(minimum=8, maximum=96, value=24)
        self._font_spin.setSuffix(" pt")
        self._font_spin.setToolTip("Font size for the Text tool")
        bar.addWidget(self._font_spin)

    def _build_info_dock(self) -> None:
        self._info_dock = QDockWidget("Info", self)
        self._info_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        widget = QWidget()
        self._info_form = QFormLayout(widget)
        self._info_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._info_dock.setWidget(widget)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._info_dock)
        self._info_dock.hide()
        self._info_dock.visibilityChanged.connect(lambda visible: self.info_action.setChecked(visible))

    # ---- toolbar plumbing -------------------------------------------------------

    def _select_tool(self, name: str | None) -> None:
        tab = self._current()
        if tab is None:
            self._tool_actions["pan"].setChecked(True)
            return
        tab.view.set_tool(name)
        if name:
            self.statusBar().showMessage(TOOL_HINTS[name])
        else:
            self.statusBar().clearMessage()

    def _pick_color(self) -> None:
        color = QColorDialog.getColor(self._color, self, "Annotation color")
        if color.isValid():
            self._color = color
            self._update_color_button()

    def _update_color_button(self) -> None:
        swatch = QPixmap(18, 18)
        swatch.fill(self._color)
        self._color_button.setIcon(swatch)

    def _hex(self, alpha: int | None = None) -> str:
        base = f"#{self._color.red():02X}{self._color.green():02X}{self._color.blue():02X}"
        return f"{base}{alpha:02X}" if alpha is not None else base

    def _region_picked(self, tool: str, rect: dict) -> None:
        commands = {
            "crop": {"op": "crop", "rect": rect},
            "rect": {
                "op": "annotate",
                "shape": {
                    "kind": "rect",
                    "rect": rect,
                    "stroke_color": self._hex(),
                    "stroke_width": self._width_spin.value(),
                },
            },
            "highlight": {"op": "annotate", "shape": {"kind": "highlight", "rect": rect, "color": self._hex(0x66)}},
            "blur": {"op": "blur_region", "rect": rect, "radius": 12},
            "redact": {"op": "redact_region", "rect": rect, "style": "solid"},
            "pixelate": {"op": "redact_region", "rect": rect, "style": "pixelate"},
        }
        self._run(commands[tool])

    def _line_picked(self, tool: str, line: dict) -> None:
        self._run(
            {
                "op": "annotate",
                "shape": {
                    "kind": "arrow",
                    "start": line["start"],
                    "end": line["end"],
                    "color": self._hex(),
                    "width": self._width_spin.value(),
                },
            }
        )

    def _point_picked(self, tool: str, point: dict) -> None:
        text, ok = QInputDialog.getText(self, "Add text", "Text:")
        if ok and text.strip():
            self._run(
                {
                    "op": "annotate",
                    "shape": {
                        "kind": "text",
                        "position": point,
                        "text": text,
                        "font_size": self._font_spin.value(),
                        "color": self._hex(),
                    },
                }
            )

    def _path_picked(self, tool: str, points: list) -> None:
        self._run(
            {
                "op": "annotate",
                "shape": {
                    "kind": "freehand",
                    "points": points,
                    "color": self._hex(),
                    "width": self._width_spin.value(),
                },
            }
        )

    # ---- command plumbing -------------------------------------------------------

    def _run(self, *commands: dict) -> None:
        """Validate and execute commands, surfacing failures in the status bar."""
        try:
            self.bus.execute(wrap(*commands))
        except CommandError as error:
            self.statusBar().showMessage(str(error), 6000)
        except OSError as error:
            self.statusBar().showMessage(f"File error: {error}", 6000)

    # ---- handlers: document ops -------------------------------------------------

    def _h_open(self, command: dict) -> None:
        self.open_image(command["path"])

    def _h_new_image(self, command: dict) -> None:
        background = command.get("background", "#FFFFFF")
        size = (command["width"], command["height"])
        if background == "transparent":
            image = Image.new("RGBA", size, (0, 0, 0, 0))
        else:
            raw = background.lstrip("#")
            image = Image.new("RGB", size, tuple(int(raw[i : i + 2], 16) for i in (0, 2, 4)))
        tab = self._tab_for_opening()
        self._set_content(tab, "", ImageDocument.from_image(image))

    def _h_save(self, command: dict) -> None:
        path = self._require_doc().save()
        self.statusBar().showMessage(f"Saved {os.path.basename(path)}", 5000)
        self._update_chrome()

    def _h_save_as(self, command: dict) -> None:
        doc = self._require_doc()
        path = command["path"]
        format = command.get("format") or export_mod.format_for_path(path)
        export_mod.export_image(doc.image, path, format, quality=command.get("quality"))
        doc.mark_saved()
        self.statusBar().showMessage(f"Saved {os.path.basename(path)}", 5000)
        self._update_chrome()

    def _h_overwrite_original(self, command: dict) -> None:
        path = self._require_doc().overwrite_original()
        self.statusBar().showMessage(f"Overwrote {os.path.basename(path)}", 5000)
        self._refresh(refit=False)

    def _h_export(self, command: dict) -> None:
        doc = self._require_doc()
        path = export_mod.export_image(
            doc.image, command["path"], command["format"], quality=command.get("quality"), max_kb=command.get("max_kb")
        )
        self.statusBar().showMessage(f"Exported {os.path.basename(path)} ({_human_size(os.path.getsize(path))})", 7000)

    def _h_export_preset(self, command: dict) -> None:
        doc = self._require_doc()
        paths = export_mod.export_preset(doc.image, command["preset"], command["output_dir"])
        self.statusBar().showMessage(f"Wrote {len(paths)} file(s) to {command['output_dir']}", 7000)

    def _h_pixel_op(self, command: dict) -> None:
        doc = self._require_doc()
        doc.apply(command)
        refit = command["op"] in ("crop", "rotate", "resize_image", "resize_canvas")
        self._refresh(refit=refit)

    def _h_undo(self, command: dict) -> None:
        self._require_doc().undo(command.get("steps", 1))
        self._refresh()

    def _h_redo(self, command: dict) -> None:
        self._require_doc().redo(command.get("steps", 1))
        self._refresh()

    # ---- handlers: clipboard ------------------------------------------------------

    def _h_copy_image(self, command: dict) -> None:
        doc = self._require_doc()
        qimage = QImage()
        qimage.loadFromData(_pil_png_bytes(doc.image), "PNG")
        QApplication.clipboard().setImage(qimage)
        self.statusBar().showMessage("Image copied to clipboard", 4000)

    def _h_copy_path(self, command: dict) -> None:
        QApplication.clipboard().setText(self._require_path())
        self.statusBar().showMessage("Path copied to clipboard", 4000)

    def _h_paste(self, command: dict) -> None:
        if command.get("mode", "new_image") == "new_image":
            qimage = QApplication.clipboard().image()
            if qimage.isNull():
                raise CommandError("clipboard has no image")
            image = Image.open(io.BytesIO(_png_bytes_from_qimage(qimage)))
            image.load()
            tab = self._tab_for_opening()
            self._set_content(tab, "", ImageDocument.from_image(image))
            return
        doc = self._require_doc()
        doc.apply(command)
        self._refresh(refit=False)

    def _paste_onto(self) -> None:
        """Build a paste command with the clipboard pixels embedded for replay."""
        tab = self._current()
        if tab is None or tab.doc is None:
            self._run({"op": "paste", "mode": "new_image"})
            return
        qimage = QApplication.clipboard().image()
        if qimage.isNull():
            self.statusBar().showMessage("clipboard has no image", 5000)
            return
        data = base64.b64encode(_png_bytes_from_qimage(qimage)).decode()
        self._run({"op": "paste", "mode": "onto_current", "data": data})

    # ---- handlers: file ops ---------------------------------------------------------

    def _h_rename_file(self, command: dict) -> None:
        tab = self._require_tab()
        path = self._require_path()
        new_path = os.path.join(os.path.dirname(path), command["new_name"])
        if os.path.exists(new_path):
            raise CommandError(f"{command['new_name']} already exists")
        os.rename(path, new_path)
        tab.path = new_path
        if tab.doc is not None:
            tab.doc.path = new_path
        self._scan_folder(tab)
        self._update_chrome()
        self._update_info()

    def _h_move_file(self, command: dict) -> None:
        tab = self._require_tab()
        path = self._require_path()
        destination = command["destination_dir"]
        if not os.path.isdir(destination):
            raise CommandError(f"{destination} is not a folder")
        new_path = shutil.move(path, destination)
        tab.path = new_path
        if tab.doc is not None:
            tab.doc.path = new_path
        self._scan_folder(tab)
        self._update_chrome()
        self._update_info()
        self.statusBar().showMessage(f"Moved to {destination}", 5000)

    def _h_delete_file(self, command: dict) -> None:
        from PySide6.QtCore import QFile

        tab = self._require_tab()
        path = self._require_path()
        if command.get("permanent"):
            answer = QMessageBox.warning(
                self,
                "Delete permanently",
                f"Permanently delete {os.path.basename(path)}? This cannot be undone.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            os.remove(path)
        elif not QFile.moveToTrash(path):
            raise CommandError("could not move the file to trash")
        self.statusBar().showMessage(f"Deleted {os.path.basename(path)}", 5000)
        survivors = [p for p in tab.folder_images if p != path]
        index = tab.folder_images.index(path) if path in tab.folder_images else 0
        tab.doc = None
        tab.path = ""
        if survivors:
            self._open_into(tab, survivors[min(index, len(survivors) - 1)])
        else:
            self._close_tab(self.tabs.indexOf(tab))

    def _h_open_folder(self, command: dict) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self._require_path())))

    # ---- handlers: view state ----------------------------------------------------

    def _h_navigate(self, command: dict) -> None:
        tab = self._require_tab()
        if not tab.folder_images or tab.path not in tab.folder_images or not self._confirm_discard(tab):
            return
        index = tab.folder_images.index(tab.path)
        target = {
            "next": (index + 1) % len(tab.folder_images),
            "previous": (index - 1) % len(tab.folder_images),
            "first": 0,
            "last": len(tab.folder_images) - 1,
        }[command["direction"]]
        self._open_into(tab, tab.folder_images[target])

    def _h_zoom(self, command: dict) -> None:
        view = self._require_tab().view
        level = command.get("level")
        if level is not None:
            view.actual_size()
            view.zoom(level)
            return
        {
            "in": lambda: view.zoom(1.25),
            "out": lambda: view.zoom(0.8),
            "fit": view.fit,
            "actual": view.actual_size,
        }[command["mode"]]()

    def _h_fullscreen(self, command: dict) -> None:
        enabled = command.get("enabled", not self.isFullScreen())
        self.showFullScreen() if enabled else self.showNormal()

    def _h_set_background(self, command: dict) -> None:
        self._bg_style = command["style"]
        for index in range(self.tabs.count()):
            self.tabs.widget(index).view.set_background_style(self._bg_style)

    def _h_compare(self, command: dict) -> None:
        tab = self._require_tab()
        doc = self._require_doc()
        tab.compare = command.get("enabled", not tab.compare)
        self.compare_action.setChecked(tab.compare)
        shown = doc._original if tab.compare else doc.image
        tab.view.set_pixmap(_pixmap_from_pil(shown), refit=False)
        self.statusBar().showMessage("Showing original" if tab.compare else "Showing edited", 3000)

    def _toggle_compare(self) -> None:
        self._run({"op": "compare", "enabled": self.compare_action.isChecked()})

    # ---- dialogs ------------------------------------------------------------------

    def _new_image_dialog(self) -> None:
        command = NewImageDialog(self).command()
        if command:
            self._run(command)

    def _pick_files(self) -> None:
        tab = self._current()
        start = os.path.dirname(tab.path) if tab is not None and tab.path else ""
        patterns = " ".join(f"*{ext}" for ext in SUPPORTED_EXTENSIONS)
        paths, _ = QFileDialog.getOpenFileNames(self, "Open images", start, f"Images ({patterns})")
        for path in paths:
            self._run({"op": "open", "path": path})

    def _save_as_dialog(self) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            self.statusBar().showMessage("no editable image open", 5000)
            return
        suggestion = tab.doc.edited_path if tab.path else os.path.expanduser("~/untitled.png")
        path, _ = QFileDialog.getSaveFileName(self, "Save As", suggestion, "Images (*.png *.jpg *.webp)")
        if not path:
            return
        if tab.doc.untitled:
            tab.doc.path = path  # adopt the location: future saves go next to it
            tab.path = path
            self._scan_folder(tab)
        self._run({"op": "save_as", "path": path})

    def _export_dialog(self) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            self.statusBar().showMessage("no editable image open", 5000)
            return
        stem = os.path.splitext(tab.path)[0] if tab.path else os.path.expanduser("~/untitled")
        command = ExportDialog(self, f"{stem}.webp").command()
        if command:
            self._run(command)

    def _preset_runner(self, preset: str):
        def run() -> None:
            tab = self._current()
            if tab is None or tab.doc is None:
                self.statusBar().showMessage("no editable image open", 5000)
                return
            start = os.path.dirname(tab.path) if tab.path else ""
            output_dir = QFileDialog.getExistingDirectory(self, "Write assets to folder", start)
            if output_dir:
                self._run({"op": "export_preset", "preset": preset, "output_dir": output_dir})

        return run

    def _overwrite_with_confirm(self) -> None:
        tab = self._current()
        if tab is None or tab.doc is None or not tab.path:
            self.statusBar().showMessage("no original file to overwrite", 5000)
            return
        answer = QMessageBox.warning(
            self,
            "Overwrite original",
            f"Replace {os.path.basename(tab.path)} with the edited image?\nThe original pixels will be lost.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run({"op": "overwrite_original"})

    def _rename_dialog(self) -> None:
        tab = self._current()
        if tab is None or not tab.path:
            self.statusBar().showMessage("no file on disk to rename", 5000)
            return
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=os.path.basename(tab.path))
        if ok and name and name != os.path.basename(tab.path):
            self._run({"op": "rename_file", "new_name": name})

    def _move_dialog(self) -> None:
        tab = self._current()
        if tab is None or not tab.path:
            self.statusBar().showMessage("no file on disk to move", 5000)
            return
        destination = QFileDialog.getExistingDirectory(self, "Move to folder", os.path.dirname(tab.path))
        if destination:
            self._run({"op": "move_file", "destination_dir": destination})

    def _resize_image_dialog(self) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            self.statusBar().showMessage("no editable image open", 5000)
            return
        command = ResizeImageDialog(self, tab.doc.image.width, tab.doc.image.height).command()
        if command:
            self._run(command)

    def _resize_canvas_dialog(self) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            self.statusBar().showMessage("no editable image open", 5000)
            return
        command = ResizeCanvasDialog(self, tab.doc.image.width, tab.doc.image.height).command()
        if command:
            self._run(command)

    def _show_palette(self) -> None:
        palette = CommandPalette(self, self._all_actions)
        palette.move(self.mapToGlobal(self.rect().center()) - palette.rect().center())
        palette.exec()

    # ---- AI command box ----------------------------------------------------------

    def _ai_context(self) -> dict:
        tab = self._current()
        if tab is None or tab.doc is None:
            return {}
        context = {
            "name": os.path.basename(tab.path) if tab.path else "untitled",
            "width": tab.doc.image.width,
            "height": tab.doc.image.height,
            "format": tab.doc.image.mode,
        }
        if tab.path:
            context["folder"] = os.path.dirname(tab.path)
            try:
                context["file_size"] = os.path.getsize(tab.path)
            except OSError:
                pass
        return context

    def _show_ai_box(self) -> None:
        dialog = AICommandDialog(self, self._ai_context(), self.bus.validate)
        tab = self._current()
        if tab is not None:
            dialog.proposal_ready.connect(lambda doc: tab.view.show_proposal_rects(ai.proposal_rects(doc)))
        accepted = dialog.exec() == AICommandDialog.DialogCode.Accepted
        if tab is not None:
            tab.view.clear_proposal()
        if not accepted or not dialog.document:
            return
        commands = dialog.document.get("commands", [])
        risky = sorted({c["op"] for c in commands if c["op"] in ai.RISKY_OPS})
        if risky:
            answer = QMessageBox.warning(
                self,
                "AI plan touches files",
                "This plan includes file operations: " + ", ".join(risky) + "\nProceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            self.bus.execute(dialog.document)
            self.statusBar().showMessage(f"Applied {len(commands)} AI command(s) — Ctrl+Z to undo", 6000)
        except CommandError as error:
            self.statusBar().showMessage(str(error), 6000)
        except OSError as error:
            self.statusBar().showMessage(f"File error: {error}", 6000)

    def _toggle_info(self) -> None:
        self._info_dock.setVisible(self.info_action.isChecked())
        if self._info_dock.isVisible():
            self._update_info()

    # ---- document/view glue ---------------------------------------------------------

    def open_image(self, path: str) -> bool:
        """Open in a new tab (or the current one if it is empty)."""
        return self._open_into(self._tab_for_opening(), path)

    def _open_into(self, tab: ImageTab, path: str) -> bool:
        path = os.path.abspath(path)
        try:
            doc: ImageDocument | None = ImageDocument(path)
        except Exception:
            doc = None  # Pillow can't edit it; Qt may still display it
        if doc is None:
            pixmap = QPixmap(path)
            if pixmap.isNull():
                self.statusBar().showMessage(f"Cannot open {os.path.basename(path)}", 6000)
                return False
        else:
            pixmap = None
        self._set_content(tab, path, doc, pixmap)
        return True

    def _set_content(self, tab: ImageTab, path: str, doc: ImageDocument | None, pixmap: QPixmap | None = None) -> None:
        tab.doc = doc
        tab.path = os.path.abspath(path) if path else ""
        tab.compare = False
        if doc is not None:
            pixmap = _pixmap_from_pil(doc.image)
        tab.view.set_pixmap(pixmap)
        self._scan_folder(tab)
        if tab is self._current():
            self.compare_action.setChecked(False)
        self._update_chrome()
        self._update_info()

    def _refresh(self, refit: bool = True) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            return
        tab.compare = False
        self.compare_action.setChecked(False)
        tab.view.set_pixmap(_pixmap_from_pil(tab.doc.image), refit=refit)
        self._update_chrome()
        self._update_info()

    def _confirm_discard(self, tab: ImageTab) -> bool:
        if not tab.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved edits",
            f"{tab.label().lstrip('*')} has unsaved edits. Discard them?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard

    def _scan_folder(self, tab: ImageTab) -> None:
        if not tab.path:
            tab.folder_images = []
            return
        folder = os.path.dirname(tab.path)
        try:
            names = sorted(os.listdir(folder), key=str.lower)
        except OSError:
            names = []
        tab.folder_images = [os.path.join(folder, n) for n in names if is_image_file(os.path.join(folder, n))]

    def _update_chrome(self) -> None:
        suffix = f"Whetstone {version_string()}"
        tab = self._current()
        if tab is None:
            self.setWindowTitle(suffix)
            return
        self.tabs.setTabText(self.tabs.indexOf(tab), tab.label())
        position = ""
        if tab.path in tab.folder_images:
            position = f"  [{tab.folder_images.index(tab.path) + 1}/{len(tab.folder_images)}]"
        pixmap = tab.view.pixmap()
        dims = f"  —  {pixmap.width()}x{pixmap.height()}" if not pixmap.isNull() else ""
        self.setWindowTitle(f"{tab.label()}{dims}{position}  —  {suffix}")

    def _update_info(self) -> None:
        if not self._info_dock.isVisible():
            return
        while self._info_form.rowCount():
            self._info_form.removeRow(0)
        tab = self._current()
        if tab is None:
            return

        def row(label: str, value: str) -> None:
            value_label = QLabel(value)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._info_form.addRow(f"{label}:", value_label)

        if tab.path:
            row("Name", os.path.basename(tab.path))
            row("Folder", os.path.dirname(tab.path))
            try:
                stat = os.stat(tab.path)
                row("Size", _human_size(stat.st_size))
                row("Modified", datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"))
            except OSError:
                pass
        if tab.doc is not None:
            row("Dimensions", f"{tab.doc.image.width} x {tab.doc.image.height}")
            row("Mode", tab.doc.image.mode)
            row("Edits", str(len(tab.doc.ops)))
            exif = tab.doc._original.getexif()
            merged = dict(exif)
            try:
                merged.update(exif.get_ifd(0x8769))
            except KeyError:
                pass
            for tag_id, value in merged.items():
                name = ExifTags.TAGS.get(tag_id, "")
                if name in EXIF_FIELDS:
                    row(name, str(value)[:60])

    # ---- drag & drop ---------------------------------------------------------------

    def dragEnterEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if any(url.isLocalFile() and is_image_file(url.toLocalFile()) for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 — Qt naming
        for url in event.mimeData().urls():
            if url.isLocalFile() and is_image_file(url.toLocalFile()):
                self._run({"op": "open", "path": url.toLocalFile()})

    def closeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        dirty = [self.tabs.widget(i).label().lstrip("*") for i in range(self.tabs.count()) if self.tabs.widget(i).dirty]
        if dirty:
            answer = QMessageBox.question(
                self,
                "Unsaved edits",
                f"{len(dirty)} image(s) have unsaved edits. Discard them?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Discard:
                event.ignore()
                return
        event.accept()
