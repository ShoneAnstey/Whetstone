"""pixel_summary: correct channel labels for every PIL mode the app can meet."""

from __future__ import annotations

import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

pytest.importorskip("PySide6")

from statusbar import pixel_summary  # noqa: E402


def test_palette_pixel_resolves_to_rgb() -> None:
    image = Image.new("P", (2, 2), 1)
    image.putpalette([0, 0, 0, 250, 128, 5] + [0] * 762)
    assert pixel_summary(image, 0, 0) == "R:250 G:128 B:5"


@pytest.mark.parametrize(
    ("mode", "fill", "expected"),
    [
        ("RGB", (1, 2, 3), "R:1 G:2 B:3"),
        ("RGBA", (1, 2, 3, 4), "R:1 G:2 B:3 A:4"),
        ("L", 9, "L:9"),
        ("LA", (9, 8), "L:9 A:8"),
        ("CMYK", (1, 2, 3, 4), "C:1 M:2 Y:3 K:4"),
    ],
)
def test_channel_labels_follow_bands(mode: str, fill, expected: str) -> None:
    assert pixel_summary(Image.new(mode, (1, 1), fill), 0, 0) == expected


def test_float_mode_rounds_instead_of_crashing() -> None:
    assert pixel_summary(Image.new("F", (1, 1), 3.7), 0, 0) == "F:4"
