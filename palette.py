"""Command palette: every menu action, one fuzzy-filtered keystroke away.

The palette lists the same QActions the menus expose — which all build
commands for the CommandBus — so it adds no second code path, just a faster
way to reach the first one.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout


class CommandPalette(QDialog):
    def __init__(self, parent, actions: list[tuple[str, QAction]]) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Popup)
        self.setMinimumWidth(420)
        self._actions = actions

        self.search = QLineEdit(placeholderText="Type a command…")
        self.results = QListWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.search)
        layout.addWidget(self.results)

        self.search.textChanged.connect(self._refilter)
        self.search.returnPressed.connect(self._run_selected)
        self.results.itemActivated.connect(lambda _item: self._run_selected())
        self._refilter("")

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            self.results.keyPressEvent(event)
        else:
            super().keyPressEvent(event)

    def _refilter(self, text: str) -> None:
        needle = text.lower()
        self.results.clear()
        for label, action in self._actions:
            if not action.isEnabled():
                continue
            if all(word in label.lower() for word in needle.split()):
                item = QListWidgetItem(label)
                shortcut = action.shortcut()
                if not shortcut.isEmpty():
                    item.setText(f"{label}    ({shortcut.toString(QKeySequence.SequenceFormat.NativeText)})")
                item.setData(Qt.ItemDataRole.UserRole, action)
                self.results.addItem(item)
        if self.results.count():
            self.results.setCurrentRow(0)

    def _run_selected(self) -> None:
        item = self.results.currentItem()
        if item is None:
            return
        action: QAction = item.data(Qt.ItemDataRole.UserRole)
        self.accept()
        action.trigger()
