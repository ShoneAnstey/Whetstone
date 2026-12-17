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

from PIL import Image
from PySide6.QtCore import QBuffer, QSettings, QSize, Qt
from PySide6.QtGui import QAction, QActionGroup, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
    QTabBar,
    QTabWidget,
    QToolButton,
)

import ai
import export as export_mod
import icons
from ai_box import AISettingsDialog
from canvas import ImageTab
from commands import CommandBus, CommandError, wrap
from dialogs import AdjustDialog, ExportDialog, NewImageDialog, ResizeCanvasDialog, ResizeImageDialog
from document import ImageDocument
from optimizer_dialog import OptimizerDialog
from palette import CommandPalette
from panels.ai_tools import COMMANDS, AIToolsPanel
from local_ai import PHOTO_OPS
from panels.history import HistoryPanel
from panels.info import InfoPanel, human_size
from panels.materials import MaterialsPanel
from panels.navigator import NavigatorPanel
from panels.thumbstrip import ThumbStripPanel
from qt_image import pil_to_qimage, pil_to_qpixmap
from statusbar import StatusBarInfo, pixel_summary
from version import version_string

SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg")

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


def is_image_file(path: str) -> bool:
    return os.path.isfile(path) and path.lower().endswith(SUPPORTED_EXTENSIONS)


def _png_bytes_from_qimage(qimage: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    qimage.save(buffer, "PNG")
    return bytes(buffer.data())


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
        self.setAcceptDrops(True)
        self._bg_style = "dark"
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
            "adjust": self._h_pixel_op,
            "auto_fix": self._h_pixel_op,
            "auto_contrast": self._h_pixel_op,
            "white_balance": self._h_pixel_op,
            "grayscale": self._h_pixel_op,
            "invert": self._h_pixel_op,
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

        self._quitting = False
        self._build_tool_strip()
        self._build_menus()
        self._build_standard_toolbar()
        self._build_docks()
        self._build_tray()
        self.status_info = StatusBarInfo(self.statusBar())
        self.statusBar().showMessage("Open an image to get started", 5000)
        self._restore_ui_state()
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
        tab.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tab.view.customContextMenuRequested.connect(lambda point, t=tab: self._image_context_menu(t, point))
        tab.view.region_picked.connect(self._region_picked)
        tab.view.line_picked.connect(self._line_picked)
        tab.view.point_picked.connect(self._point_picked)
        tab.view.path_picked.connect(self._path_picked)
        tab.view.tool_finished.connect(lambda: self._tool_actions["pan"].setChecked(True))
        tab.view.cursor_moved.connect(self._cursor_moved)
        tab.view.view_changed.connect(lambda t=tab: self._view_state_changed(t))
        for scrollbar in (tab.view.horizontalScrollBar(), tab.view.verticalScrollBar()):
            scrollbar.valueChanged.connect(lambda _=0, t=tab: self._view_state_changed(t))
        self.tabs.addTab(tab, "Untitled")
        self._add_tab_close_button(tab)
        self.tabs.setCurrentWidget(tab)
        return tab

    def _make_image_context_menu(self, tab: ImageTab) -> QMenu:
        menu = QMenu(self)
        editable = tab.doc is not None
        for title, callback, enabled in (
            ("Copy Image", lambda: self._run({"op": "copy_image"}), editable),
            ("Copy File Path", lambda: self._run({"op": "copy_path"}), bool(tab.path)),
            ("Save As…", self._save_as_dialog, editable),
            ("Optimize Image…", self._optimize_dialog, editable),
        ):
            action = menu.addAction(title)
            action.setEnabled(enabled)
            action.triggered.connect(callback)
        return menu

    def _image_context_menu(self, tab: ImageTab, point) -> None:
        self.tabs.setCurrentWidget(tab)
        menu = self._make_image_context_menu(tab)
        menu.exec(tab.view.viewport().mapToGlobal(point))
        menu.deleteLater()

    def _add_tab_close_button(self, tab: ImageTab) -> None:
        """Swap the platform style's stock close box for a themed, quiet ×."""
        button = QToolButton()
        button.setObjectName("tabClose")
        button.setIcon(icons.icon("close"))
        button.setIconSize(QSize(12, 12))
        button.setCursor(Qt.CursorShape.ArrowCursor)
        button.setToolTip("Close tab (Ctrl+W)")
        # Tabs are movable, so look the index up at click time.
        button.clicked.connect(lambda: self._close_tab(self.tabs.indexOf(tab)))
        self.tabs.tabBar().setTabButton(self.tabs.indexOf(tab), QTabBar.ButtonPosition.RightSide, button)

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
        self._sync_panels()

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
        self._sync_panels()

    # ---- UI construction -------------------------------------------------------

    def _action(
        self, menu, text: str, shortcut: str | None, slot, checkable: bool = False, icon: str | None = None
    ) -> QAction:
        act = QAction(text, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        if icon:
            act.setIcon(icons.icon(icon))
        act.setCheckable(checkable)
        act.triggered.connect(slot)
        menu.addAction(act)
        label = f"{menu.title().replace('&', '')} › {text.replace('&', '').replace('…', '')}"
        self._all_actions.append((label, act))
        return act

    def _build_menus(self) -> None:
        cmd = lambda c: lambda: self._run(c)  # noqa: E731 — tiny command-builder lambdas

        std: dict[str, QAction] = {}  # actions mirrored on the standard toolbar
        self._std_actions = std

        file_menu = self.menuBar().addMenu("&File")
        std["new"] = self._action(file_menu, "&New…", "Ctrl+N", self._new_image_dialog, icon="new")
        std["open"] = self._action(file_menu, "&Open…", "Ctrl+O", self._pick_files, icon="open")
        self._action(file_menu, "&Close tab", "Ctrl+W", self._close_current_tab)
        file_menu.addSeparator()
        std["save"] = self._action(file_menu, "&Save edited copy", "Ctrl+S", cmd({"op": "save"}), icon="save")
        self._action(file_menu, "Save &As…", "Ctrl+Shift+S", self._save_as_dialog, icon="save-as")
        self._action(file_menu, "&Export…", "Ctrl+E", self._export_dialog, icon="export")
        self._action(file_menu, "Optimize image…", "Ctrl+Shift+E", self._optimize_dialog)
        assets = file_menu.addMenu("&Web assets")
        for label, preset in PRESETS:
            self._action(assets, label, None, self._preset_runner(preset))
        self._action(file_menu, "Overwrite original", None, self._overwrite_with_confirm)
        file_menu.addSeparator()
        self._action(file_menu, "&Rename…", "F2", self._rename_dialog)
        self._action(file_menu, "&Move to folder…", None, self._move_dialog)
        self._action(file_menu, "&Delete (to trash)", "Del", cmd({"op": "delete_file"}), icon="trash")
        self._action(file_menu, "Open containing &folder", None, cmd({"op": "open_containing_folder"}), icon="folder")
        file_menu.addSeparator()
        self.tray_action = self._action(file_menu, "Keep running in &tray", None, self._toggle_tray, checkable=True)
        self._action(file_menu, "&Quit", "Ctrl+Q", self._request_quit)

        edit_menu = self.menuBar().addMenu("&Edit")
        std["undo"] = self._action(edit_menu, "&Undo", "Ctrl+Z", cmd({"op": "undo"}), icon="undo")
        std["redo"] = self._action(edit_menu, "&Redo", "Ctrl+Shift+Z", cmd({"op": "redo"}), icon="redo")
        edit_menu.addSeparator()
        std["copy"] = self._action(edit_menu, "&Copy image", "Ctrl+C", cmd({"op": "copy_image"}), icon="copy")
        self._action(edit_menu, "Copy file &path", "Ctrl+Shift+C", cmd({"op": "copy_path"}))
        std["paste"] = self._action(
            edit_menu, "Paste as &new image", "Ctrl+V", cmd({"op": "paste", "mode": "new_image"}), icon="paste"
        )
        self._action(edit_menu, "Paste onto image", "Ctrl+Shift+V", self._paste_onto)
        edit_menu.addSeparator()
        std["rotate-cw"] = self._action(
            edit_menu, "Rotate &clockwise", "R", cmd({"op": "rotate", "degrees": 90}), icon="rotate-cw"
        )
        std["rotate-ccw"] = self._action(
            edit_menu, "Rotate counter-clock&wise", "Shift+R", cmd({"op": "rotate", "degrees": -90}), icon="rotate-ccw"
        )
        self._action(edit_menu, "Rotate &180°", None, cmd({"op": "rotate", "degrees": 180}))
        self._action(edit_menu, "Flip &horizontal", "H", cmd({"op": "flip", "direction": "horizontal"}), icon="flip-h")
        self._action(edit_menu, "Flip &vertical", "V", cmd({"op": "flip", "direction": "vertical"}), icon="flip-v")
        edit_menu.addSeparator()
        self._action(edit_menu, "Resize &image…", "Ctrl+R", self._resize_image_dialog, icon="resize")
        self._action(edit_menu, "Resize canva&s…", None, self._resize_canvas_dialog)

        adjust_menu = self.menuBar().addMenu("&Adjust")
        std["auto_fix"] = self._action(
            adjust_menu, "One-step &photo fix", "Ctrl+L", cmd({"op": "auto_fix"}), icon="wand"
        )
        self._action(adjust_menu, "Auto &contrast", None, cmd({"op": "auto_contrast"}), icon="contrast")
        self._action(adjust_menu, "&White balance", None, cmd({"op": "white_balance"}), icon="white-balance")
        adjust_menu.addSeparator()
        self._action(adjust_menu, "&Adjust colors…", "Ctrl+U", self._adjust_dialog, icon="sliders")
        adjust_menu.addSeparator()
        self._action(adjust_menu, "&Grayscale", None, cmd({"op": "grayscale"}), icon="grayscale")
        self._action(adjust_menu, "&Invert colors", None, cmd({"op": "invert"}), icon="invert")

        view_menu = self.menuBar().addMenu("&View")
        std["zoom-in"] = self._action(
            view_menu, "Zoom &in", "Ctrl++", cmd({"op": "zoom", "mode": "in"}), icon="zoom-in"
        )
        std["zoom-out"] = self._action(
            view_menu, "Zoom &out", "Ctrl+-", cmd({"op": "zoom", "mode": "out"}), icon="zoom-out"
        )
        std["zoom-fit"] = self._action(
            view_menu, "&Fit to window", "Ctrl+0", cmd({"op": "zoom", "mode": "fit"}), icon="zoom-fit"
        )
        std["zoom-actual"] = self._action(
            view_menu, "&Actual size", "Ctrl+1", cmd({"op": "zoom", "mode": "actual"}), icon="zoom-actual"
        )
        self._action(view_menu, "F&ullscreen", "F11", cmd({"op": "fullscreen"}), icon="fullscreen")
        view_menu.addSeparator()
        background = view_menu.addMenu("&Background")
        for style in ("light", "dark", "checkerboard"):
            self._action(background, style.capitalize(), None, cmd({"op": "set_background", "style": style}))
        self.compare_action = self._action(
            view_menu, "C&ompare with original", "O", self._toggle_compare, checkable=True, icon="compare"
        )
        self._panels_menu = view_menu.addMenu("&Panels")
        view_menu.addSeparator()
        self._action(view_menu, "&Next image", "Right", cmd({"op": "navigate", "direction": "next"}))
        self._action(view_menu, "&Previous image", "Left", cmd({"op": "navigate", "direction": "previous"}))
        self._action(view_menu, "Next &tab", "Ctrl+Tab", lambda: self._cycle_tab(1))
        self._action(view_menu, "Previous ta&b", "Ctrl+Shift+Tab", lambda: self._cycle_tab(-1))
        view_menu.addSeparator()
        self._action(view_menu, "Command &palette…", "Ctrl+K", self._show_palette)

        ai_menu = self.menuBar().addMenu("A&I")
        std["ai"] = self._action(
            ai_menu, "AI &command…", "Ctrl+Space", lambda: self._show_ai_panel(COMMANDS), icon="sparkle"
        )
        self._action(ai_menu, "Image AI panel", "Ctrl+Shift+Space", self._show_ai_panel)
        self._action(ai_menu, "Set &up AI…", None, lambda: self.ai_tools.open_setup())
        self._action(ai_menu, "AI &settings…", None, lambda: AISettingsDialog(self).exec())

    def _build_standard_toolbar(self) -> None:
        """PSP-style icon toolbar under the menubar, mirroring common menu actions."""
        bar = self.addToolBar("Standard")
        bar.setObjectName("standard")
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        bar.setMovable(False)
        bar.setIconSize(QSize(20, 20))
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        groups = (
            ("new", "open", "save"),
            ("undo", "redo"),
            ("copy", "paste"),
            ("rotate-ccw", "rotate-cw"),
            ("zoom-out", "zoom-in", "zoom-fit", "zoom-actual"),
            ("auto_fix", "ai"),
        )
        for index, group in enumerate(groups):
            if index:
                bar.addSeparator()
            for name in group:
                action = self._std_actions[name]
                action.setToolTip(self._tooltip_with_shortcut(action))
                bar.addAction(action)

    @staticmethod
    def _tooltip_with_shortcut(action: QAction) -> str:
        text = action.text().replace("&", "").replace("…", "")
        shortcut = action.shortcut().toString()
        return f"{text} ({shortcut})" if shortcut else text

    def _build_tool_strip(self) -> None:
        bar = self.addToolBar("Tools")
        bar.setObjectName("toolstrip")
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, bar)
        bar.setMovable(False)
        bar.setIconSize(QSize(22, 22))
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._tool_group = QActionGroup(self)
        self._tool_group.setExclusive(True)
        self._tool_actions: dict[str, QAction] = {}

        def tool(text: str, key: str | None, name: str | None, icon: str) -> QAction:
            act = QAction(icons.icon(icon), text, self)
            act.setCheckable(True)
            if key:
                act.setShortcut(QKeySequence(key))
                act.setToolTip(f"{text} ({key})")
            else:
                act.setToolTip(text)
            act.triggered.connect(lambda: self._select_tool(name))
            self._tool_group.addAction(act)
            bar.addAction(act)
            self._tool_actions[name or "pan"] = act
            self._all_actions.append((f"Tool › {text}", act))
            return act

        tool("Pan", "Esc", None, "pan").setChecked(True)
        tool("Crop", "C", "crop", "crop")
        bar.addSeparator()
        tool("Rect", "1", "rect", "rect")
        tool("Arrow", "2", "arrow", "arrow")
        tool("Text", "3", "text", "text")
        tool("Highlight", "4", "highlight", "highlight")
        tool("Draw", "5", "freehand", "draw")
        bar.addSeparator()
        tool("Blur", "6", "blur", "blur")
        tool("Redact", "7", "redact", "redact")
        tool("Pixelate", "8", "pixelate", "pixelate")

    # ---- docks -------------------------------------------------------------------

    def _add_dock(
        self, object_name: str, title: str, widget, area: Qt.DockWidgetArea, shortcut: str | None = None
    ) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(object_name)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        act = dock.toggleViewAction()
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        self._panels_menu.addAction(act)
        self._all_actions.append((f"View › {title} panel", act))
        dock.visibilityChanged.connect(self._dock_shown)
        return dock

    def _build_docks(self) -> None:
        right = Qt.DockWidgetArea.RightDockWidgetArea
        self.materials_panel = MaterialsPanel()
        self._materials_dock = self._add_dock("materials", "Materials", self.materials_panel, right, "F7")
        self.history_panel = HistoryPanel()
        self.history_panel.revert_requested.connect(self._history_revert)
        self._history_dock = self._add_dock("history", "History", self.history_panel, right, "F6")
        self.info_panel = InfoPanel()
        self._info_dock = self._add_dock("info", "Info", self.info_panel, right, "I")
        self.navigator_panel = NavigatorPanel()
        self.navigator_panel.pan_requested.connect(self._navigator_pan)
        self._navigator_dock = self._add_dock("navigator", "Navigator", self.navigator_panel, right, "F8")
        self.thumb_panel = ThumbStripPanel()
        self.thumb_panel.activated.connect(self._thumb_activated)
        self._thumb_dock = self._add_dock(
            "thumbstrip", "Thumbnails", self.thumb_panel, Qt.DockWidgetArea.BottomDockWidgetArea, "F9"
        )
        self.ai_tools = AIToolsPanel(
            self._ai_snapshot, self.bus.validate, self._ai_context, lambda: AISettingsDialog(self).exec()
        )
        self.ai_tools.plan_requested.connect(self._apply_local_ai_plan)
        self.ai_tools.image_requested.connect(self._open_ai_result)
        self.ai_tools.command_requested.connect(self._apply_ai_command)
        self.ai_tools.proposal_changed.connect(self._show_ai_proposal)
        self._ai_dock = self._add_dock("image_ai", "Image AI", self.ai_tools, right)
        self.tabifyDockWidget(self._materials_dock, self._ai_dock)
        self._ai_dock.hide()
        # First-run layout: Materials/History/Info tabbed on the right,
        # Navigator below them, thumbnails along the bottom, Info hidden.
        self.tabifyDockWidget(self._materials_dock, self._history_dock)
        self.tabifyDockWidget(self._history_dock, self._info_dock)
        self._info_dock.hide()
        self._materials_dock.raise_()

    def _dock_shown(self, visible: bool) -> None:
        if visible:
            self._sync_panels()

    # ---- system tray ---------------------------------------------------------------

    def _build_tray(self) -> None:
        """Optional close-to-tray: paired with the single-instance socket, a
        hidden resident window makes every subsequent open effectively instant."""
        self._tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_action.setEnabled(False)
            return
        icon = self.windowIcon()
        if icon.isNull():
            icon = icons.icon("image")
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip("Whetstone")
        menu = QMenu(self)
        menu.addAction("Show Whetstone", self._show_from_tray)
        menu.addSeparator()
        menu.addAction("Quit", self._request_quit)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._tray_activated)
        self.tray_action.setChecked(QSettings().value("ui/close_to_tray", False, type=bool))
        self._apply_tray_mode()

    def _tray_enabled(self) -> bool:
        return self._tray is not None and self.tray_action.isChecked()

    def _toggle_tray(self) -> None:
        QSettings().setValue("ui/close_to_tray", self.tray_action.isChecked())
        self._apply_tray_mode()

    def _apply_tray_mode(self) -> None:
        enabled = self._tray_enabled()
        if self._tray is not None:
            self._tray.setVisible(enabled)
        # With the window hidden in the tray, closing it must not end the app.
        QApplication.setQuitOnLastWindowClosed(not enabled)

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _request_quit(self) -> None:
        """Really exit, even in tray mode (File > Quit and the tray menu)."""
        self._quitting = True
        try:
            if self.close():  # False when the unsaved-edits prompt is cancelled
                QApplication.quit()
        finally:
            self._quitting = False

    def _restore_ui_state(self) -> None:
        settings = QSettings()
        geometry = settings.value("ui/geometry")
        if geometry is None or not self.restoreGeometry(geometry):
            self.resize(1200, 800)
        state = settings.value("ui/state")
        if state is not None:
            self.restoreState(state, 1)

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

    def _region_picked(self, tool: str, rect: dict) -> None:
        materials = self.materials_panel
        commands = {
            "crop": {"op": "crop", "rect": rect},
            "rect": {
                "op": "annotate",
                "shape": {
                    "kind": "rect",
                    "rect": rect,
                    "stroke_color": materials.hex(),
                    "stroke_width": materials.line_width(),
                },
            },
            "highlight": {
                "op": "annotate",
                "shape": {"kind": "highlight", "rect": rect, "color": materials.hex(0x66)},
            },
            "blur": {"op": "blur_region", "rect": rect, "radius": 12},
            "redact": {"op": "redact_region", "rect": rect, "style": "solid"},
            "pixelate": {"op": "redact_region", "rect": rect, "style": "pixelate"},
        }
        self._run(commands[tool])
        if tool in ("rect", "highlight"):
            materials.remember(materials.hex())

    def _line_picked(self, tool: str, line: dict) -> None:
        materials = self.materials_panel
        self._run(
            {
                "op": "annotate",
                "shape": {
                    "kind": "arrow",
                    "start": line["start"],
                    "end": line["end"],
                    "color": materials.hex(),
                    "width": materials.line_width(),
                },
            }
        )
        materials.remember(materials.hex())

    def _point_picked(self, tool: str, point: dict) -> None:
        materials = self.materials_panel
        text, ok = QInputDialog.getText(self, "Add text", "Text:")
        if ok and text.strip():
            self._run(
                {
                    "op": "annotate",
                    "shape": {
                        "kind": "text",
                        "position": point,
                        "text": text,
                        "font_size": materials.font_size(),
                        "color": materials.hex(),
                    },
                }
            )
            materials.remember(materials.hex())

    def _path_picked(self, tool: str, points: list) -> None:
        materials = self.materials_panel
        self._run(
            {
                "op": "annotate",
                "shape": {
                    "kind": "freehand",
                    "points": points,
                    "color": materials.hex(),
                    "width": materials.line_width(),
                },
            }
        )
        materials.remember(materials.hex())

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
        self.statusBar().showMessage(f"Exported {os.path.basename(path)} ({human_size(os.path.getsize(path))})", 7000)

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
        QApplication.clipboard().setImage(pil_to_qimage(doc.image))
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
        self._sync_panels()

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
        self._sync_panels()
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
        if not tab.folder_images or tab.path not in tab.folder_images:
            return
        index = tab.folder_images.index(tab.path)
        target = {
            "next": (index + 1) % len(tab.folder_images),
            "previous": (index - 1) % len(tab.folder_images),
            "first": 0,
            "last": len(tab.folder_images) - 1,
        }[command["direction"]]
        self._navigate_to_path(tab, tab.folder_images[target])

    def _navigate_to_path(self, tab: ImageTab, path: str) -> None:
        """Replace the tab's image (folder navigation — not an edit)."""
        if path == tab.path or not self._confirm_discard(tab):
            self._sync_panels()  # snap the thumbnail highlight back
            return
        self._open_into(tab, path)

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
        shown = doc.original if tab.compare else doc.image
        tab.view.set_pixmap(pil_to_qpixmap(shown), refit=False)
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

    def _optimize_dialog(self) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            self.statusBar().showMessage("no editable image open", 5000)
            return
        dialog = OptimizerDialog(self, tab.doc.image, tab.path)
        dialog.exec()
        dialog.deleteLater()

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

    def _adjust_dialog(self) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            self.statusBar().showMessage("no editable image open", 5000)
            return
        command = AdjustDialog(self).command()
        if command:
            self._run(command)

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

    def _show_ai_panel(self, task: int | None = None) -> None:
        if isinstance(task, int) and not isinstance(task, bool):
            self.ai_tools.set_task(task)
        self._ai_dock.show()
        self._ai_dock.raise_()
        self.resizeDocks([self._ai_dock], [430], Qt.Orientation.Horizontal)
        self.ai_tools.prompt.setFocus()

    def _ai_snapshot(self):
        try:
            doc = self._require_doc()
        except CommandError as error:
            raise ai.AIError(str(error)) from error
        return doc.image.copy(), (doc, doc.image, len(doc.ops))

    def _apply_local_ai_plan(self, document, token) -> None:
        try:
            doc = self._require_doc()
            if token is None or doc is not token[0] or doc.image is not token[1] or len(doc.ops) != token[2]:
                raise CommandError("The active image changed. Request a fresh proposal before applying.")
            self.bus.validate(document)
            if len(document["commands"]) > 20 or any(c["op"] not in PHOTO_OPS for c in document["commands"]):
                raise CommandError("Unsupported photo proposal.")
            self.bus.execute(document)
            self.ai_tools.status.setText("Photo fixes applied. Ctrl+Z undoes each edit.")
        except (CommandError, OSError, ValueError) as error:
            self.ai_tools.status.setText(str(error))

    def _open_ai_result(self, image) -> None:
        tab = self._add_tab()
        self._set_content(tab, "", ImageDocument.from_image(image.copy()))

    def _show_ai_proposal(self, document) -> None:
        """Outline the regions an edit proposal would touch, or clear the outline."""
        tab = self._current()
        if tab is None:
            return
        if document:
            tab.view.show_proposal_rects(ai.proposal_rects(document))
        else:
            tab.view.clear_proposal()

    def _apply_ai_command(self, document, token) -> None:
        """Run an edit proposal from the AI panel, after the same checks as before."""
        panel = self.ai_tools
        if token is not None:
            try:
                doc = self._require_doc()
            except CommandError:
                doc = None
            if doc is not token[0] or doc.image is not token[1] or len(doc.ops) != token[2]:
                panel.status.setText("The active image changed. Ask again for a fresh proposal.")
                return
        commands = document.get("commands", [])
        risky = sorted({c["op"] for c in commands if c["op"] in ai.RISKY_OPS})
        if risky:
            answer = QMessageBox.warning(
                self,
                "AI plan touches files",
                "This plan includes file operations: " + ", ".join(risky) + "\nProceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                panel.status.setText("Not applied.")
                return
        try:
            self.bus.execute(document)
        except CommandError as error:
            panel.status.setText(str(error))
            return
        except OSError as error:
            panel.status.setText(f"File error: {error}")
            return
        message = f"Applied {len(commands)} step(s). Ctrl+Z undoes them."
        panel.status.setText(message)
        self.statusBar().showMessage(message, 6000)

    # ---- panel sync ----------------------------------------------------------------

    def _sync_panels(self) -> None:
        """Bring every visible panel in line with the active tab."""
        tab = self._current()
        self.status_info.set_document(tab)
        self.status_info.set_zoom(tab.view.zoom_factor() if tab is not None else 0.0)
        if self._info_dock.isVisible():
            self.info_panel.update_for(tab)
        if self._history_dock.isVisible():
            self.history_panel.update_for(tab.doc if tab is not None else None, ai.describe_command)
        if self._thumb_dock.isVisible():
            if tab is not None and tab.folder_images:
                self.thumb_panel.set_folder(tab.folder_images, tab.path)
            else:
                self.thumb_panel.set_folder([], "")
        self._update_navigator()

    def _update_navigator(self) -> None:
        if not self._navigator_dock.isVisible():
            return
        tab = self._current()
        if tab is None or tab.view.pixmap().isNull():
            self.navigator_panel.clear()
            return
        view = tab.view
        self.navigator_panel.set_source(view.pixmap())
        self.navigator_panel.set_viewport(view.mapToScene(view.viewport().rect()).boundingRect())

    def _view_state_changed(self, tab: ImageTab) -> None:
        if tab is not self._current():
            return
        self.status_info.set_zoom(tab.view.zoom_factor())
        self._update_navigator()

    def _cursor_moved(self, x: int, y: int) -> None:
        tab = self._current()
        if tab is None or self.sender() is not tab.view:
            return
        self.status_info.set_cursor(x, y)
        text = None
        doc = tab.doc
        if doc is not None:
            # Sample what is on screen: compare mode displays the original.
            image = doc.original if tab.compare else doc.image
            if 0 <= x < image.width and 0 <= y < image.height:
                text = pixel_summary(image, x, y)
        self.status_info.set_pixel(text)

    def _navigator_pan(self, point) -> None:
        tab = self._current()
        if tab is not None:
            tab.view.centerOn(point)

    def _history_revert(self, target: int) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            return
        current = len(tab.doc.ops)
        if target < current:
            self._run({"op": "undo", "steps": current - target})
        elif target > current:
            self._run({"op": "redo", "steps": target - current})

    def _thumb_activated(self, path: str) -> None:
        tab = self._current()
        if tab is None:
            self._run({"op": "open", "path": path})
            return
        self._navigate_to_path(tab, path)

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
            pixmap = pil_to_qpixmap(doc.image)
        tab.view.set_pixmap(pixmap)
        self._scan_folder(tab)
        if tab is self._current():
            self.compare_action.setChecked(False)
        self._update_chrome()
        self._sync_panels()

    def _refresh(self, refit: bool = True) -> None:
        tab = self._current()
        if tab is None or tab.doc is None:
            return
        tab.compare = False
        self.compare_action.setChecked(False)
        tab.view.set_pixmap(pil_to_qpixmap(tab.doc.image), refit=refit)
        self._update_chrome()
        self._sync_panels()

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

    # ---- drag & drop ---------------------------------------------------------------

    def dragEnterEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if any(url.isLocalFile() and is_image_file(url.toLocalFile()) for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 — Qt naming
        for url in event.mimeData().urls():
            if url.isLocalFile() and is_image_file(url.toLocalFile()):
                self._run({"op": "open", "path": url.toLocalFile()})

    def closeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if self._tray_enabled() and not self._quitting:
            settings = QSettings()
            settings.setValue("ui/geometry", self.saveGeometry())
            settings.setValue("ui/state", self.saveState(1))
            event.ignore()
            self.hide()  # open tabs and unsaved edits stay alive in the tray
            return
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
        settings = QSettings()
        settings.setValue("ui/geometry", self.saveGeometry())
        settings.setValue("ui/state", self.saveState(1))
        event.accept()
