"""Permanent status bar widgets: cursor position, image dimensions, zoom.

The transient message area (left side) stays untouched; these labels sit as
permanent widgets on the right, PSP-style.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QStatusBar


class StatusBarInfo:
    """Owns the right-aligned labels and formats their text."""

    def __init__(self, status_bar: QStatusBar) -> None:
        self.pos_label = QLabel("")
        self.dims_label = QLabel("")
        self.zoom_label = QLabel("")
        self.pos_label.setMinimumWidth(110)
        self.dims_label.setMinimumWidth(120)
        self.zoom_label.setMinimumWidth(52)
        for label in (self.pos_label, self.dims_label, self.zoom_label):
            status_bar.addPermanentWidget(label)

    def set_cursor(self, x: int, y: int) -> None:
        self.pos_label.setText(f"x: {x}  y: {y}" if x >= 0 and y >= 0 else "")

    def set_document(self, tab) -> None:
        """Show dimensions + color mode for the active tab (or clear)."""
        if tab is None:
            self.dims_label.setText("")
            self.pos_label.setText("")
            return
        if tab.doc is not None:
            image = tab.doc.image
            self.dims_label.setText(f"{image.width} × {image.height}  {image.mode}")
        else:
            pixmap = tab.view.pixmap()
            self.dims_label.setText(f"{pixmap.width()} × {pixmap.height()}" if not pixmap.isNull() else "")

    def set_zoom(self, factor: float) -> None:
        self.zoom_label.setText(f"{factor * 100:.0f}%" if factor > 0 else "")
