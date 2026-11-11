"""The dark theme: color tokens, application palette, and stylesheet.

Every color the UI chrome uses lives here — widgets import tokens instead of
hardcoding hex values, so the whole look can be tuned from one file. The
canvas/annotation colors that predate the theme keep their original values.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

# Charcoal surfaces, darkest to lightest.
BG_CANVAS = "#1A1B1E"  # canvas surround behind the image
BG_WINDOW = "#232428"  # main window and dock bodies
BG_PANEL = "#2B2D31"  # toolbars, menubar, dock titles, statusbar
BG_RAISED = "#35373C"  # hover states, buttons, inputs
BG_ACTIVE = "#3F4247"  # pressed / checked fills

BORDER = "#1A1B1E"  # hard edges between chrome regions
BORDER_LIGHT = "#45484E"  # input outlines, separators

TEXT = "#E8EAED"
TEXT_DIM = "#9DA1A6"
TEXT_DISABLED = "#6B6F76"

ACCENT = "#2BB3CC"  # teal-cyan, matches the existing preview pen family
ACCENT_HOVER = "#4DD0E1"
SELECTION_BG = "#1E5A68"
DANGER = "#E5534B"

# Functional colors that predate the theme (values unchanged, now centralized).
CANVAS_LIGHT = "#EEEEEE"
CANVAS_DARK = "#2A2C30"
CHECKER_A = "#969696"
CHECKER_B = "#696969"
PEN_PREVIEW = "#26C6DA"
PEN_PROPOSAL = "#FF9800"
ANNOTATION_DEFAULT = "#FF3B30"

ICON_COLOR = "#C9CDD2"
ICON_DISABLED = "#5C6066"
ICON_ACTIVE = ACCENT


def build_palette() -> QPalette:
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG_WINDOW,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: BG_RAISED,
        QPalette.ColorRole.AlternateBase: BG_PANEL,
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: BG_WINDOW,
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.Highlight: SELECTION_BG,
        QPalette.ColorRole.HighlightedText: TEXT,
        QPalette.ColorRole.PlaceholderText: TEXT_DIM,
        QPalette.ColorRole.ToolTipBase: BG_RAISED,
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.Link: ACCENT,
        QPalette.ColorRole.BrightText: DANGER,
    }
    for role, value in roles.items():
        palette.setColor(role, QColor(value))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.HighlightedText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(TEXT_DISABLED))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, QColor(BG_WINDOW))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor(BG_WINDOW))
    return palette


QSS = f"""
QMainWindow, QDialog {{
    background: {BG_WINDOW};
}}
QMenuBar {{
    background: {BG_PANEL};
    color: {TEXT};
    border-bottom: 1px solid {BORDER};
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
}}
QMenuBar::item:selected {{
    background: {BG_RAISED};
}}
QMenu {{
    background: {BG_PANEL};
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    padding: 4px;
}}
QMenu::item {{
    padding: 5px 24px 5px 12px;
    border-radius: 3px;
}}
QMenu::item:selected {{
    background: {SELECTION_BG};
}}
QMenu::item:disabled {{
    color: {TEXT_DISABLED};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER_LIGHT};
    margin: 4px 8px;
}}
QToolBar {{
    background: {BG_PANEL};
    border: none;
    spacing: 2px;
    padding: 3px;
}}
QToolBar::separator {{
    background: {BORDER_LIGHT};
    width: 1px;
    height: 1px;
    margin: 4px 3px;
}}
QToolButton {{
    background: transparent;
    color: {TEXT};
    border: none;
    border-radius: 4px;
    padding: 4px;
}}
QToolButton:hover {{
    background: {BG_RAISED};
}}
QToolButton:pressed {{
    background: {BG_ACTIVE};
}}
QToolButton:checked {{
    background: {BG_ACTIVE};
    border-left: 2px solid {ACCENT};
    padding-left: 2px;
}}
QToolButton#tabClose {{
    padding: 2px;
    margin-left: 4px;
    border-radius: 3px;
}}
QToolButton#tabClose:hover {{
    background: {BG_ACTIVE};
}}
QTabWidget::pane {{
    border: none;
}}
QTabBar {{
    background: {BG_PANEL};
}}
QTabBar::tab {{
    background: {BG_PANEL};
    color: {TEXT_DIM};
    border: none;
    border-top: 2px solid transparent;
    padding: 6px 14px;
}}
QTabBar::tab:selected {{
    background: {BG_WINDOW};
    color: {TEXT};
    border-top: 2px solid {ACCENT};
}}
QTabBar::tab:hover:!selected {{
    background: {BG_RAISED};
    color: {TEXT};
}}
QTabBar::close-button {{
    subcontrol-position: right;
}}
QDockWidget {{
    color: {TEXT};
    titlebar-close-icon: none;
}}
QDockWidget::title {{
    background: {BG_PANEL};
    color: {TEXT_DIM};
    padding: 5px 8px;
    border-bottom: 1px solid {BORDER};
}}
QStatusBar {{
    background: {BG_PANEL};
    color: {TEXT_DIM};
    border-top: 1px solid {BORDER};
}}
QStatusBar::item {{
    border: none;
}}
QStatusBar QLabel {{
    color: {TEXT_DIM};
    padding: 0 8px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0;
}}
QScrollBar::handle {{
    background: {BG_RAISED};
    border-radius: 5px;
    min-height: 24px;
    min-width: 24px;
}}
QScrollBar::handle:hover {{
    background: {BORDER_LIGHT};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    height: 0;
    width: 0;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}
QLineEdit, QSpinBox, QComboBox {{
    background: {BG_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 3px;
    padding: 3px 6px;
    selection-background-color: {SELECTION_BG};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QListWidget, QListView {{
    background: {BG_WINDOW};
    color: {TEXT};
    border: none;
}}
QListWidget::item:selected, QListView::item:selected {{
    background: {SELECTION_BG};
    color: {TEXT};
}}
QListWidget::item:hover:!selected {{
    background: {BG_RAISED};
}}
QPushButton {{
    background: {BG_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 4px;
    padding: 5px 16px;
}}
QPushButton:hover {{
    background: {BG_ACTIVE};
}}
QPushButton:pressed {{
    background: {BG_PANEL};
}}
QPushButton:default {{
    border: 1px solid {ACCENT};
}}
QPushButton:disabled {{
    color: {TEXT_DISABLED};
    background: {BG_WINDOW};
}}
QToolTip {{
    background: {BG_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    padding: 4px 6px;
}}
QSplitter::handle {{
    background: {BORDER};
}}
"""


def apply_theme(app: QApplication) -> None:
    """Fusion style + dark palette + stylesheet, in that order."""
    app.setStyle("Fusion")
    app.setPalette(build_palette())
    app.setStyleSheet(QSS)
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):  # Qt >= 6.8: dark title bar on Windows
        hints.setColorScheme(Qt.ColorScheme.Dark)
