"""Materials panel: annotation color, swatches, stroke width, and text size.

Replaces the old top "style bar". The command builders in MainWindow read the
current values from here — the JSON commands they produce are unchanged.
"""

from __future__ import annotations

from PySide6.QtCore import QSettings, QSize
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import icons
import theme

PRESET_COLORS = (
    "#FF3B30",
    "#FF9800",
    "#FFEB3B",
    "#4CAF50",
    "#26C6DA",
    "#2196F3",
    "#9C27B0",
    "#E91E63",
    "#FFFFFF",
    "#C9CDD2",
    "#808080",
    "#404040",
    "#000000",
    "#8D6E63",
    "#00E676",
    "#FF5252",
)

_RECENT_KEY = "materials/recent"
_RECENT_MAX = 8


class MaterialsPanel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._color = QColor(theme.ANNOTATION_DEFAULT)
        self._settings = QSettings()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        current_row = QHBoxLayout()
        self._color_button = QToolButton()
        self._color_button.setToolTip("Color used by the annotation tools — click to change")
        self._color_button.setFixedSize(40, 40)
        self._color_button.clicked.connect(self._pick_color)
        current_row.addWidget(self._color_button)
        self._color_label = QLabel("")
        current_row.addWidget(self._color_label)
        current_row.addStretch(1)
        layout.addLayout(current_row)

        grid = QGridLayout()
        grid.setSpacing(2)
        for index, value in enumerate(PRESET_COLORS):
            grid.addWidget(self._swatch_button(value), index // 8, index % 8)
        layout.addLayout(grid)

        layout.addWidget(QLabel("Recent"))
        self._recent_row = QHBoxLayout()
        self._recent_row.setSpacing(2)
        self._recent_row.addStretch(1)
        layout.addLayout(self._recent_row)

        form = QFormLayout()
        self._width_spin = QSpinBox(minimum=1, maximum=24, value=4)
        self._width_spin.setSuffix(" px")
        self._width_spin.setToolTip("Stroke width for rectangles, arrows, and drawing")
        form.addRow("Line width", self._width_spin)
        self._font_spin = QSpinBox(minimum=8, maximum=96, value=24)
        self._font_spin.setSuffix(" pt")
        self._font_spin.setToolTip("Font size for the Text tool")
        form.addRow("Text size", self._font_spin)
        layout.addLayout(form)
        layout.addStretch(1)

        self._update_current()
        self._rebuild_recent()

    # ---- public API used by the command builders --------------------------------

    def color(self) -> QColor:
        return self._color

    def hex(self, alpha: int | None = None) -> str:
        base = f"#{self._color.red():02X}{self._color.green():02X}{self._color.blue():02X}"
        return f"{base}{alpha:02X}" if alpha is not None else base

    def line_width(self) -> int:
        return self._width_spin.value()

    def font_size(self) -> int:
        return self._font_spin.value()

    def remember(self, value: str) -> None:
        """Push a color onto the persisted recently-used row."""
        recent = self._recent_colors()
        value = value.upper()
        if value in recent:
            recent.remove(value)
        recent.insert(0, value)
        self._settings.setValue(_RECENT_KEY, recent[:_RECENT_MAX])
        self._rebuild_recent()

    # ---- internals ---------------------------------------------------------------

    def _recent_colors(self) -> list[str]:
        stored = self._settings.value(_RECENT_KEY, [])
        if isinstance(stored, str):
            stored = [stored]
        return [str(v) for v in (stored or [])]

    def _swatch_button(self, value: str, size: int = 22) -> QToolButton:
        button = QToolButton()
        button.setFixedSize(size, size)
        button.setIcon(icons.swatch(QColor(value), size - 4))
        button.setToolTip(value)
        button.clicked.connect(lambda: self._set_color(QColor(value)))
        return button

    def _set_color(self, color: QColor) -> None:
        self._color = color
        self._update_current()

    def _pick_color(self) -> None:
        color = QColorDialog.getColor(self._color, self, "Annotation color")
        if color.isValid():
            self._set_color(color)

    def _update_current(self) -> None:
        self._color_button.setIconSize(QSize(32, 32))
        self._color_button.setIcon(icons.swatch(self._color, 32))
        self._color_label.setText(self.hex())

    def _rebuild_recent(self) -> None:
        while self._recent_row.count() > 1:  # keep the trailing stretch
            item = self._recent_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for index, value in enumerate(self._recent_colors()):
            self._recent_row.insertWidget(index, self._swatch_button(value, 20))
