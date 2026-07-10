"""Permanent status bar widgets: cursor position, image dimensions, zoom.

The transient message area (left side) stays untouched; these labels sit as
permanent widgets on the right, PSP-style.
"""

from __future__ import annotations

from PIL import Image
from PySide6.QtWidgets import QLabel, QStatusBar


def pixel_summary(image: Image.Image, x: int, y: int) -> str:
    """Channel readout for one pixel, naming each band ("R:255 G:0 B:0 A:255").

    Palette pixels resolve through the palette to their actual color; every
    other mode is labeled with the image's own band names, so L/LA/CMYK/I;16
    read correctly instead of being guessed at.
    """
    value = image.getpixel((x, y))
    if image.mode == "P":
        palette = image.getpalette()
        base = value * 3 if isinstance(value, int) else -1
        if palette is None or base < 0 or base + 3 > len(palette):
            return ""
        r, g, b = palette[base : base + 3]
        return f"R:{r} G:{g} B:{b}"
    values = value if isinstance(value, tuple) else (value,)
    return " ".join(f"{band}:{round(v)}" for band, v in zip(image.getbands(), values, strict=False))


class StatusBarInfo:
    """Owns the right-aligned labels and formats their text."""

    def __init__(self, status_bar: QStatusBar) -> None:
        self.pos_label = QLabel("")
        self.pixel_label = QLabel("")
        self.dims_label = QLabel("")
        self.zoom_label = QLabel("")
        self.pos_label.setMinimumWidth(110)
        self.pixel_label.setMinimumWidth(150)
        self.dims_label.setMinimumWidth(120)
        self.zoom_label.setMinimumWidth(52)
        for label in (self.pos_label, self.pixel_label, self.dims_label, self.zoom_label):
            status_bar.addPermanentWidget(label)

    def set_cursor(self, x: int, y: int) -> None:
        self.pos_label.setText(f"x: {x}  y: {y}" if x >= 0 and y >= 0 else "")

    def set_pixel(self, text: str | None) -> None:
        """Show a preformatted pixel readout (see pixel_summary); None clears."""
        self.pixel_label.setText(text or "")

    def set_document(self, tab) -> None:
        """Show dimensions + color mode for the active tab (or clear)."""
        # The document changed under the cursor: the hover readouts describe
        # pixels that may no longer exist, so blank them until the next move.
        self.pos_label.setText("")
        self.pixel_label.setText("")
        if tab is None:
            self.dims_label.setText("")
            return
        if tab.doc is not None:
            image = tab.doc.image
            self.dims_label.setText(f"{image.width} × {image.height}  {image.mode}")
        else:
            pixmap = tab.view.pixmap()
            self.dims_label.setText(f"{pixmap.width()} × {pixmap.height()}" if not pixmap.isNull() else "")

    def set_zoom(self, factor: float) -> None:
        self.zoom_label.setText(f"{factor * 100:.0f}%" if factor > 0 else "")
