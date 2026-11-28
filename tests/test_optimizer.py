"""Regression checks for optimizer output and source-file protection."""

import io
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from commands import CommandError  # noqa: E402
from optimizer import Options, optimize, save_copy  # noqa: E402


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "P", "I;16"])
def test_png_preserves_pixels_and_source(mode):
    image = Image.new(mode, (30, 20))
    if mode == "P":
        image.putpalette([255, 0, 0, 0, 255, 0] + [0] * 762)
        image.putpixel((3, 4), 1)
        image.info["transparency"] = 0
    elif mode == "RGBA":
        image.putpixel((3, 4), (220, 120, 10, 30))
    elif mode == "I;16":
        image.putpixel((3, 4), 50000)
    image.info["exif"] = b"private-exif"
    before, metadata = image.tobytes(), image.info.copy()
    result = optimize(image, Options(format="png"))
    assert result.image.size == image.size
    if mode == "I;16":
        assert result.image.getpixel((3, 4)) == 50000
    else:
        assert result.image.convert("RGBA").tobytes() == image.convert("RGBA").tobytes()
    assert "exif" not in result.image.info
    assert image.tobytes() == before
    assert image.info == metadata


def test_palette_transparency_becomes_white_in_jpeg():
    image = Image.new("P", (16, 16))
    image.putpalette([255, 0, 0] + [0] * 765)
    image.info["transparency"] = 0
    result = optimize(image, Options(format="jpeg"))
    assert result.image.getpixel((8, 8)) == (255, 255, 255)


def test_icc_preserved_only_when_requested():
    from PIL import ImageCms

    image = Image.new("RGB", (10, 10), "red")
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    image.info["icc_profile"] = profile
    assert optimize(image, Options(format="png")).image.info["icc_profile"] == profile
    assert "icc_profile" not in optimize(image, Options(format="png", preserve_color=False)).image.info


def test_target_budget_measured_and_dimensions_unchanged():
    image = Image.effect_noise((300, 200), 70).convert("RGB")
    result = optimize(image, Options(format="jpeg", max_kb=20))
    assert len(result.data) <= 20 * 1024
    assert result.image.size == image.size
    assert result.quality <= 85


def test_unreachable_budget_is_explicit():
    image = Image.effect_noise((300, 200), 70)
    with pytest.raises(CommandError, match="Cannot meet"):
        optimize(image, Options(format="png", max_kb=1))


def test_resize_and_palette_are_opt_in():
    image = Image.effect_noise((300, 200), 70).convert("RGBA")
    result = optimize(image, Options(format="png", max_dimension=150, colors=64))
    assert result.image.size == (150, 100)
    assert len(result.image.getcolors()) <= 64
    assert "changes colors" in result.note
    assert image.size == (300, 200)


def test_save_rejects_source_existing_file_and_hardlink(tmp_path):
    source = tmp_path / "original.png"
    source.write_bytes(b"original")
    with pytest.raises(CommandError):
        save_copy(b"new", source, source)
    other = tmp_path / "other.png"
    other.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        save_copy(b"new", other, source)
    link = tmp_path / "linked.png"
    os.link(source, link)
    with pytest.raises(CommandError):
        save_copy(b"new", link, source)
    target = tmp_path / "copy.png"
    save_copy(b"new", target, source)
    assert target.read_bytes() == b"new"
    assert source.read_bytes() == b"original"
    assert other.read_bytes() == b"existing"


def test_preview_is_exact_saved_bytes(tmp_path):
    result = optimize(Image.new("RGB", (10, 10), "blue"), Options())
    target = tmp_path / "out.jpg"
    save_copy(result.data, target)
    assert target.read_bytes() == result.data
    with Image.open(io.BytesIO(target.read_bytes())) as decoded:
        assert decoded.tobytes() == result.image.tobytes()
