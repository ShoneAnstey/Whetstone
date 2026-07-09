"""Pillow-to-Qt image conversion without the PNG round-trip.

Pillow's ``ImageQt`` builds a ``QImage`` directly over the image's raw buffer,
which is far cheaper than encoding to PNG and decoding again. The catch is
buffer lifetime: the QImage only borrows the bytes, so anything longer-lived
than a local must copy — ``QPixmap.fromImage`` copies into pixmap storage, and
``pil_to_qimage`` detaches explicitly.
"""

from __future__ import annotations

from PIL import Image
from PIL.ImageQt import ImageQt
from PySide6.QtGui import QImage, QPixmap

# Modes ImageQt maps to a QImage format directly; everything else goes via RGBA.
_NATIVE_MODES = {"1", "L", "P", "RGB", "RGBA", "I;16"}


def _qt_ready(image: Image.Image) -> Image.Image:
    if image.mode == "P" and "transparency" in image.info:
        return image.convert("RGBA")  # ImageQt drops palette transparency
    if image.mode not in _NATIVE_MODES:
        return image.convert("RGBA")
    return image


def pil_to_qimage(image: Image.Image) -> QImage:
    """A QImage that owns its pixels (safe to hand to the clipboard)."""
    return QImage(ImageQt(_qt_ready(image))).copy()


def pil_to_qpixmap(image: Image.Image) -> QPixmap:
    return QPixmap.fromImage(ImageQt(_qt_ready(image)))
