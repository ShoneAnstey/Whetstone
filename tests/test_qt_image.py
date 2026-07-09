"""PIL-to-QImage conversion smoke tests (QImage needs no running QApplication)."""

from __future__ import annotations

import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

pytest.importorskip("PySide6")

from qt_image import pil_to_qimage  # noqa: E402


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "P", "CMYK"])
def test_conversion_preserves_size(mode: str) -> None:
    image = Image.new("RGB", (4, 3), (255, 0, 0)).convert(mode)
    qimage = pil_to_qimage(image)
    assert (qimage.width(), qimage.height()) == (4, 3)
    assert not qimage.isNull()


def test_rgba_pixel_survives() -> None:
    image = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    image.putpixel((1, 0), (255, 0, 0, 255))
    qimage = pil_to_qimage(image)
    pixel = qimage.pixelColor(1, 0)
    assert (pixel.red(), pixel.green(), pixel.blue(), pixel.alpha()) == (255, 0, 0, 255)
