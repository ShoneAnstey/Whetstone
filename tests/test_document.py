"""ImageDocument tests: pixel ops, operation-log undo/redo, non-destructive save."""

from __future__ import annotations

import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from commands import CommandError  # noqa: E402
from document import ImageDocument  # noqa: E402

RED = (255, 0, 0)
BLUE = (0, 0, 255)


@pytest.fixture()
def doc(tmp_path) -> ImageDocument:
    """A 100x60 red image with one blue pixel at the top-left corner."""
    image = Image.new("RGB", (100, 60), RED)
    image.putpixel((0, 0), BLUE)
    path = tmp_path / "sample.png"
    image.save(path)
    return ImageDocument(str(path))


def test_crop(doc: ImageDocument) -> None:
    doc.apply({"op": "crop", "rect": {"x": 10, "y": 5, "width": 30, "height": 20}})
    assert doc.image.size == (30, 20)


def test_crop_clamps_to_image(doc: ImageDocument) -> None:
    doc.apply({"op": "crop", "rect": {"x": 90, "y": 50, "width": 100, "height": 100}})
    assert doc.image.size == (10, 10)


def test_crop_outside_image_fails(doc: ImageDocument) -> None:
    with pytest.raises(CommandError):
        doc.apply({"op": "crop", "rect": {"x": 500, "y": 500, "width": 10, "height": 10}})


def test_rotate_right_angle_swaps_dimensions(doc: ImageDocument) -> None:
    doc.apply({"op": "rotate", "degrees": 90})
    assert doc.image.size == (60, 100)
    # Clockwise 90°: the top-left blue pixel moves to the top-right corner.
    assert doc.image.getpixel((59, 0)) == BLUE


def test_rotate_arbitrary_expands_canvas(doc: ImageDocument) -> None:
    doc.apply({"op": "rotate", "degrees": 45})
    assert doc.image.width > 100 and doc.image.height > 60
    assert doc.image.mode == "RGBA"


def test_flip_horizontal(doc: ImageDocument) -> None:
    doc.apply({"op": "flip", "direction": "horizontal"})
    assert doc.image.getpixel((99, 0)) == BLUE


def test_flip_vertical(doc: ImageDocument) -> None:
    doc.apply({"op": "flip", "direction": "vertical"})
    assert doc.image.getpixel((0, 59)) == BLUE


def test_resize_width_keeps_aspect(doc: ImageDocument) -> None:
    doc.apply({"op": "resize_image", "width": 50})
    assert doc.image.size == (50, 30)


def test_resize_both_keep_aspect_fits_within(doc: ImageDocument) -> None:
    doc.apply({"op": "resize_image", "width": 50, "height": 50})
    assert doc.image.size == (50, 30)


def test_resize_exact(doc: ImageDocument) -> None:
    doc.apply({"op": "resize_image", "width": 50, "height": 50, "keep_aspect": False})
    assert doc.image.size == (50, 50)


def test_resize_scale(doc: ImageDocument) -> None:
    doc.apply({"op": "resize_image", "scale": 0.5})
    assert doc.image.size == (50, 30)


def test_resize_canvas_anchor_center(doc: ImageDocument) -> None:
    doc.apply({"op": "resize_canvas", "width": 200, "height": 100, "background": "#FFFFFF"})
    assert doc.image.size == (200, 100)
    assert doc.image.getpixel((50, 20))[:3] == BLUE  # original offset by (50, 20)
    assert doc.image.getpixel((0, 0))[:3] == (255, 255, 255)


def test_resize_canvas_anchor_top_left_transparent(doc: ImageDocument) -> None:
    doc.apply({"op": "resize_canvas", "width": 200, "height": 100, "anchor": "top-left"})
    assert doc.image.getpixel((0, 0))[:3] == BLUE
    assert doc.image.getpixel((150, 80))[3] == 0  # exposed canvas is transparent


def test_undo_redo_roundtrip(doc: ImageDocument) -> None:
    doc.apply({"op": "crop", "rect": {"x": 0, "y": 0, "width": 50, "height": 30}})
    doc.apply({"op": "rotate", "degrees": 90})
    assert doc.image.size == (30, 50)
    doc.undo()
    assert doc.image.size == (50, 30)
    doc.undo()
    assert doc.image.size == (100, 60) and not doc.dirty
    doc.redo(2)
    assert doc.image.size == (30, 50) and len(doc.ops) == 2


def test_new_edit_clears_redo(doc: ImageDocument) -> None:
    doc.apply({"op": "rotate", "degrees": 90})
    doc.undo()
    doc.apply({"op": "flip", "direction": "horizontal"})
    doc.redo()  # nothing to redo — must be a no-op
    assert [op["op"] for op in doc.ops] == ["flip"]


def test_undo_replay_matches_fresh_application(doc: ImageDocument) -> None:
    """Replaying the log from the original gives identical pixels."""
    doc.apply({"op": "resize_image", "width": 64})
    doc.apply({"op": "flip", "direction": "horizontal"})
    doc.apply({"op": "rotate", "degrees": 180})
    before = doc.image.tobytes()
    doc.undo(3)
    doc.redo(3)
    assert doc.image.tobytes() == before


def test_save_is_non_destructive(doc: ImageDocument, tmp_path) -> None:
    original_bytes = open(doc.path, "rb").read()
    doc.apply({"op": "crop", "rect": {"x": 0, "y": 0, "width": 10, "height": 10}})
    saved = doc.save()
    assert saved == str(tmp_path / "sample.edited.png")
    assert os.path.exists(saved)
    assert open(doc.path, "rb").read() == original_bytes
    with Image.open(saved) as edited:
        assert edited.size == (10, 10)
