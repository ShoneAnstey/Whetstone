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


def test_annotate_rect_draws_stroke(doc: ImageDocument) -> None:
    doc.apply(
        {
            "op": "annotate",
            "shape": {
                "kind": "rect",
                "rect": {"x": 10, "y": 10, "width": 40, "height": 30},
                "stroke_color": "#00FF00",
                "stroke_width": 2,
            },
        }
    )
    assert doc.image.getpixel((10, 10))[:3] == (0, 255, 0)
    assert doc.image.getpixel((30, 25))[:3] == RED  # interior untouched


def test_annotate_arrow_and_freehand_change_pixels(doc: ImageDocument) -> None:
    before = doc.image.convert("RGBA").tobytes()
    doc.apply({"op": "annotate", "shape": {"kind": "arrow", "start": {"x": 5, "y": 50}, "end": {"x": 90, "y": 10}}})
    doc.apply(
        {
            "op": "annotate",
            "shape": {"kind": "freehand", "points": [{"x": 5, "y": 5}, {"x": 50, "y": 30}, {"x": 90, "y": 5}]},
        }
    )
    assert doc.image.tobytes() != before


def test_annotate_text_draws_something(doc: ImageDocument) -> None:
    before = doc.image.convert("RGBA").tobytes()
    doc.apply(
        {
            "op": "annotate",
            "shape": {
                "kind": "text",
                "position": {"x": 10, "y": 10},
                "text": "fails here",
                "background_color": "#FFFFFF",
            },
        }
    )
    assert doc.image.tobytes() != before


def test_annotate_highlight_is_translucent(doc: ImageDocument) -> None:
    doc.apply({"op": "annotate", "shape": {"kind": "highlight", "rect": {"x": 0, "y": 0, "width": 20, "height": 20}}})
    r, g, b = doc.image.getpixel((5, 5))[:3]
    assert r == 255 and 50 < g < 200 and b < 60  # red shows through the yellow wash


def test_blur_region_localized(doc: ImageDocument) -> None:
    doc.apply({"op": "blur_region", "rect": {"x": 0, "y": 0, "width": 20, "height": 20}, "radius": 8})
    assert doc.image.getpixel((0, 0))[:3] != BLUE  # blue pixel smeared away
    assert doc.image.getpixel((60, 30))[:3] == RED  # outside untouched


def test_redact_solid(doc: ImageDocument) -> None:
    doc.apply({"op": "redact_region", "rect": {"x": 0, "y": 0, "width": 20, "height": 20}})
    assert doc.image.getpixel((5, 5))[:3] == (0, 0, 0)
    assert doc.image.getpixel((30, 5))[:3] == RED


def test_redact_pixelate_destroys_detail(doc: ImageDocument) -> None:
    doc.apply(
        {
            "op": "redact_region",
            "rect": {"x": 0, "y": 0, "width": 32, "height": 32},
            "style": "pixelate",
            "pixel_size": 16,
        }
    )
    # The lone blue pixel is averaged into a 16px cell — no longer pure blue.
    assert doc.image.getpixel((0, 0))[:3] != BLUE


def test_paste_onto_current_embedded(doc: ImageDocument) -> None:
    import base64
    import io

    from PIL import Image as PILImage

    stamp = PILImage.new("RGBA", (10, 10), (0, 255, 0, 255))
    buffer = io.BytesIO()
    stamp.save(buffer, format="PNG")
    data = base64.b64encode(buffer.getvalue()).decode()
    doc.apply({"op": "paste", "mode": "onto_current", "position": {"x": 20, "y": 20}, "data": data})
    assert doc.image.getpixel((25, 25))[:3] == (0, 255, 0)
    doc.undo()
    assert doc.image.getpixel((25, 25))[:3] == RED  # replay restores the embedded paste... and undo removes it


def test_untitled_document_save_requires_path() -> None:
    from PIL import Image as PILImage

    doc = ImageDocument.from_image(PILImage.new("RGB", (8, 8), RED))
    assert doc.untitled
    with pytest.raises(CommandError):
        doc.save()


def test_overwrite_original_replaces_file_and_resets_log(doc: ImageDocument) -> None:
    doc.apply({"op": "crop", "rect": {"x": 0, "y": 0, "width": 10, "height": 10}})
    path = doc.overwrite_original()
    assert path == doc.path and not doc.dirty
    with Image.open(path) as written:
        assert written.size == (10, 10)


def test_save_is_non_destructive(doc: ImageDocument, tmp_path) -> None:
    original_bytes = open(doc.path, "rb").read()
    doc.apply({"op": "crop", "rect": {"x": 0, "y": 0, "width": 10, "height": 10}})
    saved = doc.save()
    assert saved == str(tmp_path / "sample.edited.png")
    assert os.path.exists(saved)
    assert open(doc.path, "rb").read() == original_bytes
    with Image.open(saved) as edited:
        assert edited.size == (10, 10)


def test_original_is_untouched_baseline(doc: ImageDocument) -> None:
    doc.apply({"op": "flip", "direction": "horizontal"})
    assert doc.original.getpixel((0, 0)) == BLUE  # baseline unchanged
    assert doc.image.getpixel((99, 0)) == BLUE  # edited image flipped


def test_redo_ops_lists_undone_in_replay_order(doc: ImageDocument) -> None:
    doc.apply({"op": "crop", "rect": {"x": 0, "y": 0, "width": 50, "height": 30}})
    doc.apply({"op": "flip", "direction": "horizontal"})
    assert doc.redo_ops == []
    doc.undo(2)
    assert [op["op"] for op in doc.redo_ops] == ["crop", "flip"]
    doc.redo()
    assert [op["op"] for op in doc.redo_ops] == ["flip"]


def test_adjust_brightness_lightens(doc: ImageDocument) -> None:
    before = doc.image.getpixel((50, 30))
    doc.apply({"op": "adjust", "brightness": 0.5})
    after = doc.image.getpixel((50, 30))
    assert after[0] < before[0]  # red channel darkened
    assert doc.image.size == (100, 60)


def test_grayscale_equalizes_channels(doc: ImageDocument) -> None:
    doc.apply({"op": "grayscale"})
    r, g, b = doc.image.getpixel((50, 30))
    assert r == g == b


def test_invert_flips_channels(doc: ImageDocument) -> None:
    doc.apply({"op": "invert"})
    assert doc.image.getpixel((50, 30)) == (0, 255, 255)  # RED inverted


def test_white_balance_removes_color_cast() -> None:
    from PIL import ImageStat

    warm = ImageDocument.from_image(Image.new("RGB", (40, 30), (200, 150, 100)))  # orange cast
    warm.apply({"op": "white_balance"})
    means = ImageStat.Stat(warm.image).mean
    assert max(means) - min(means) < 2.0


def test_auto_fix_preserves_size_and_alpha() -> None:
    image = Image.new("RGBA", (40, 30), (100, 120, 140, 200))
    doc = ImageDocument.from_image(image)
    doc.apply({"op": "auto_fix"})
    assert doc.image.size == (40, 30)
    assert doc.image.mode == "RGBA"
    assert doc.image.getpixel((5, 5))[3] == 200  # alpha carried through


def test_adjustments_are_undoable(doc: ImageDocument) -> None:
    doc.apply({"op": "invert"})
    doc.apply({"op": "auto_contrast"})
    doc.undo(2)
    assert doc.image.getpixel((0, 0)) == BLUE and not doc.dirty


def test_adjust_preserves_la_alpha() -> None:
    doc = ImageDocument.from_image(Image.new("LA", (4, 4), (120, 77)))
    doc.apply({"op": "invert"})
    pixel = doc.image.getpixel((0, 0))
    assert pixel[0] == 135  # 255 - 120
    assert pixel[-1] == 77  # alpha carried through


def test_adjust_preserves_palette_transparency() -> None:
    source = Image.new("P", (4, 4), 2)
    source.putpalette([0, 0, 0, 50, 100, 150, 200, 210, 220] + [0] * 759)
    source.info["transparency"] = 2
    doc = ImageDocument.from_image(source)
    doc.apply({"op": "grayscale"})
    assert doc.image.mode == "RGBA"
    assert doc.image.getpixel((0, 0))[3] == 0  # palette index 2 was transparent


def test_white_balance_ignores_transparent_pixels() -> None:
    image = Image.new("RGBA", (2, 1), (0, 0, 255, 0))  # hidden blue, fully transparent
    image.putpixel((0, 0), (200, 150, 100, 255))
    doc = ImageDocument.from_image(image)
    doc.apply({"op": "white_balance"})
    r, g, b, a = doc.image.getpixel((0, 0))
    assert a == 255
    assert max(r, g, b) - min(r, g, b) <= 1  # cast removed; hidden pixel didn't skew


def test_auto_contrast_ignores_transparent_pixels() -> None:
    image = Image.new("RGBA", (3, 1), (0, 0, 0, 0))  # hidden black, fully transparent
    image.putpixel((0, 0), (100, 100, 100, 255))
    image.putpixel((1, 0), (200, 200, 200, 255))
    doc = ImageDocument.from_image(image)
    doc.apply({"op": "auto_contrast", "cutoff": 0})
    assert doc.image.getpixel((0, 0))[:3] == (0, 0, 0)  # stretched to full range
    assert doc.image.getpixel((1, 0))[0] >= 254  # ~255 modulo Pillow LUT rounding
    assert doc.image.getpixel((2, 0))[3] == 0  # transparency intact


def test_white_balance_on_fully_transparent_image_is_safe() -> None:
    doc = ImageDocument.from_image(Image.new("RGBA", (4, 4), (10, 20, 30, 0)))
    doc.apply({"op": "white_balance"})  # empty mask must not divide by zero
    assert doc.image.size == (4, 4)


def _image_after(path: str, commands: list[dict]) -> Image.Image:
    reference = ImageDocument(path)
    for command in commands:
        reference.apply(command)
    return reference.image


def test_checkpointed_undo_matches_scratch_replay(doc: ImageDocument) -> None:
    commands = [
        {"op": "flip", "direction": "horizontal"},
        {"op": "invert"},
        {"op": "rotate", "degrees": 180},
        {"op": "adjust", "brightness": 1.1},
    ] * 3  # 12 ops: crosses the periodic checkpoint interval
    for command in commands:
        doc.apply(command)
    for steps in (1, 2, 5):  # 12 -> 11 -> 9 -> 4
        doc.undo(steps)
        expected = _image_after(doc.path, commands[: len(doc.ops)])
        assert doc.image.tobytes() == expected.tobytes()
    doc.redo(3)  # 4 -> 7
    expected = _image_after(doc.path, commands[: len(doc.ops)])
    assert doc.image.tobytes() == expected.tobytes()


def test_checkpoints_pruned_after_truncating_edit(doc: ImageDocument) -> None:
    for _ in range(10):
        doc.apply({"op": "invert"})
    doc.undo(7)
    doc.apply({"op": "flip", "direction": "horizontal"})  # truncates the redo tail
    expected = _image_after(doc.path, [{"op": "invert"}] * 3 + [{"op": "flip", "direction": "horizontal"}])
    assert doc.image.tobytes() == expected.tobytes()


def test_checkpoint_count_is_bounded(doc: ImageDocument) -> None:
    for _ in range(40):
        doc.apply({"op": "invert"})
    assert len(doc._checkpoints) <= 4  # 3 periodic + the newest pre-op snapshot
