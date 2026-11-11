"""History palette: the document's op log, with click-to-rewind.

Rewinding is just the existing ``undo``/``redo`` bus commands with a computed
step count — the panel never touches pixels itself. Undone ops stay visible
(grayed) until a fresh edit truncates them, exactly like the redo stack.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget

import icons
import theme

# op -> icon name; annotate resolves by shape kind below.
_OP_ICONS = {
    "crop": "crop",
    "rotate": "rotate-cw",
    "flip": "flip-h",
    "resize_image": "resize",
    "resize_canvas": "resize",
    "blur_region": "blur",
    "paste": "paste",
    "adjust": "sliders",
    "auto_fix": "wand",
    "auto_contrast": "contrast",
    "white_balance": "white-balance",
    "grayscale": "grayscale",
    "invert": "invert",
}
_SHAPE_ICONS = {
    "rect": "rect",
    "arrow": "arrow",
    "text": "text",
    "highlight": "highlight",
    "freehand": "draw",
}


def _icon_for(command: dict) -> str:
    op = command["op"]
    if op == "annotate":
        return _SHAPE_ICONS.get(command["shape"]["kind"], "draw")
    if op == "redact_region":
        return "pixelate" if command.get("style") == "pixelate" else "redact"
    return _OP_ICONS.get(op, "image")


class HistoryPanel(QWidget):
    revert_requested = Signal(int)  # target position in the op log (0 = original)

    def __init__(self) -> None:
        super().__init__()
        self._list = QListWidget()
        self._list.setSpacing(1)
        self._list.itemClicked.connect(self._clicked)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._list)

    def update_for(self, doc, describe: Callable[[dict], str]) -> None:
        self._list.blockSignals(True)
        self._list.clear()
        if doc is None:
            self._list.blockSignals(False)
            return
        current = len(doc.ops)
        self._add_row("Original", "image", position=0, current=current)
        for index, command in enumerate(doc.ops):
            self._add_row(describe(command), _icon_for(command), position=index + 1, current=current)
        for offset, command in enumerate(doc.redo_ops):
            self._add_row(describe(command), _icon_for(command), position=current + offset + 1, current=current)
        self._list.setCurrentRow(current)
        self._list.blockSignals(False)

    def _add_row(self, text: str, icon_name: str, position: int, current: int) -> None:
        item = QListWidgetItem(icons.icon("check" if position == current else icon_name), text)
        if position == current:
            font = QFont()
            font.setBold(True)
            item.setFont(font)
        elif position > current:  # undone tail
            item.setForeground(QColor(theme.TEXT_DISABLED))
        self._list.addItem(item)

    def _clicked(self, item) -> None:
        self.revert_requested.emit(self._list.row(item))
