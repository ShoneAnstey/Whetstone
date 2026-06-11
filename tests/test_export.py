"""Export engine tests: encoding, the max_kb search, and web presets."""

from __future__ import annotations

import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from commands import CommandError  # noqa: E402
from export import cover, encode, encode_under_kb, export_image, export_preset, fit, format_for_path  # noqa: E402


@pytest.fixture()
def photo() -> Image.Image:
    """A noisy gradient: compresses like a real photo, not like a flat fill."""
    import random

    random.seed(7)
    image = Image.new("RGB", (640, 400))
    px = image.load()
    for y in range(400):
        for x in range(640):
            px[x, y] = (x % 256, y % 256, random.randrange(256))
    return image


def test_encode_jpeg_quality_changes_size(photo: Image.Image) -> None:
    assert len(encode(photo, "jpeg", 90)) > len(encode(photo, "jpeg", 20))


def test_encode_jpeg_flattens_alpha() -> None:
    rgba = Image.new("RGBA", (10, 10), (255, 0, 0, 128))
    data = encode(rgba, "jpeg")
    assert Image.open(__import__("io").BytesIO(data)).mode == "RGB"


def test_encode_under_kb_fits_budget(photo: Image.Image) -> None:
    budget = 30
    data = encode_under_kb(photo, "jpeg", budget)
    assert len(data) <= budget * 1024
    # And it should use most of the budget, not bail at minimum quality.
    assert len(data) > budget * 1024 * 0.5


def test_encode_under_kb_impossible_raises(photo: Image.Image) -> None:
    with pytest.raises(CommandError):
        encode_under_kb(photo, "jpeg", 1)


def test_encode_under_kb_png_over_budget_suggests_lossy(photo: Image.Image) -> None:
    with pytest.raises(CommandError, match="WebP or JPEG"):
        encode_under_kb(photo, "png", 5)


def test_export_image_writes_file(photo: Image.Image, tmp_path) -> None:
    path = export_image(photo, str(tmp_path / "out.webp"), "webp", max_kb=50)
    assert os.path.getsize(path) <= 50 * 1024


def test_format_for_path() -> None:
    assert format_for_path("a.JPG") == "jpeg"
    assert format_for_path("a.webp") == "webp"
    with pytest.raises(CommandError):
        format_for_path("a.tiff")


def test_cover_crops_to_exact_size(photo: Image.Image) -> None:
    assert cover(photo, 1200, 630).size == (1200, 630)
    assert cover(photo, 100, 100).size == (100, 100)


def test_fit_never_upscales() -> None:
    small = Image.new("RGB", (100, 50))
    assert fit(small, 320).size == (100, 50)
    assert fit(Image.new("RGB", (640, 320)), 320).size == (320, 160)


def test_export_preset_favicon(photo: Image.Image, tmp_path) -> None:
    paths = export_preset(photo, "favicon", str(tmp_path))
    names = sorted(os.path.basename(p) for p in paths)
    assert names == ["favicon-16.png", "favicon-32.png", "favicon-48.png", "favicon.ico"]
    assert Image.open(paths[0]).size in ((16, 16), (32, 32), (48, 48))


def test_export_preset_og(photo: Image.Image, tmp_path) -> None:
    (path,) = export_preset(photo, "og-1200x630", str(tmp_path))
    assert Image.open(path).size == (1200, 630)
