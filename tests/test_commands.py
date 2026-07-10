"""Schema and CommandBus tests: valid commands pass, malformed ones fail loudly."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from commands import CommandBus, CommandError, known_ops, wrap  # noqa: E402

VALID_COMMANDS = [
    {"op": "open", "path": "/tmp/shot.png"},
    {"op": "new_image", "width": 1280, "height": 720, "background": "transparent"},
    {"op": "crop", "rect": {"x": 10, "y": 20, "width": 300, "height": 200}},
    {"op": "resize_image", "width": 1200},
    {"op": "resize_image", "scale": 0.5, "keep_aspect": True, "filter": "bicubic"},
    {"op": "resize_canvas", "width": 1200, "height": 630, "anchor": "center", "background": "#FFFFFF"},
    {"op": "rotate", "degrees": 90},
    {"op": "flip", "direction": "horizontal"},
    {"op": "adjust", "brightness": 1.2, "contrast": 1.1},
    {"op": "auto_fix"},
    {"op": "auto_contrast", "cutoff": 2},
    {"op": "white_balance"},
    {"op": "grayscale"},
    {"op": "invert"},
    {"op": "annotate", "shape": {"kind": "rect", "rect": {"x": 0, "y": 0, "width": 50, "height": 50}}},
    {"op": "annotate", "shape": {"kind": "arrow", "start": {"x": 0, "y": 0}, "end": {"x": 90, "y": 40}}},
    {"op": "annotate", "shape": {"kind": "text", "position": {"x": 5, "y": 5}, "text": "fails here"}},
    {"op": "annotate", "shape": {"kind": "highlight", "rect": {"x": 1, "y": 1, "width": 10, "height": 10}}},
    {"op": "annotate", "shape": {"kind": "freehand", "points": [{"x": 0, "y": 0}, {"x": 3, "y": 4}]}},
    {"op": "blur_region", "rect": {"x": 0, "y": 0, "width": 80, "height": 20}, "radius": 15},
    {"op": "redact_region", "rect": {"x": 0, "y": 0, "width": 80, "height": 20}, "style": "pixelate"},
    {"op": "export", "path": "/tmp/out.webp", "format": "webp", "max_kb": 500},
    {"op": "export_preset", "preset": "favicon", "output_dir": "/tmp/assets"},
    {
        "op": "batch",
        "inputs": ["/tmp/a.png", "/tmp/b.png"],
        "steps": [{"op": "resize_image", "width": 800}, {"op": "export", "path": "out", "format": "webp"}],
        "output_dir": "/tmp/out",
        "suffix": "-web",
    },
    {"op": "save"},
    {"op": "save_as", "path": "/tmp/copy.png"},
    {"op": "overwrite_original"},
    {"op": "paste", "mode": "onto_current", "position": {"x": 10, "y": 10}},
    {"op": "copy_image"},
    {"op": "copy_path"},
    {"op": "rename_file", "new_name": "hero.png"},
    {"op": "move_file", "destination_dir": "/tmp/sorted"},
    {"op": "delete_file"},
    {"op": "open_containing_folder"},
    {"op": "undo"},
    {"op": "redo", "steps": 3},
    {"op": "zoom", "mode": "fit"},
    {"op": "zoom", "level": 2.0},
    {"op": "navigate", "direction": "next"},
    {"op": "fullscreen"},
    {"op": "set_background", "style": "checkerboard"},
    {"op": "compare", "enabled": True},
]

INVALID_COMMANDS = [
    {"op": "sharpen_everything"},  # unknown op
    {"op": "crop"},  # missing rect
    {"op": "crop", "rect": {"x": 0, "y": 0, "width": 0, "height": 10}},  # zero width
    {"op": "resize_image"},  # needs width, height, or scale
    {"op": "adjust"},  # needs at least one factor
    {"op": "adjust", "brightness": 9},  # factor out of range
    {"op": "flip", "direction": "diagonal"},  # bad enum
    {"op": "annotate", "shape": {"kind": "text", "position": {"x": 1, "y": 1}}},  # text missing
    {"op": "export", "path": "/tmp/x.png"},  # missing format
    {"op": "redact_region", "rect": {"x": 0, "y": 0, "width": 5, "height": 5}, "color": "red"},  # bad color
    {"op": "open", "path": "/tmp/a.png", "extra": True},  # additionalProperties
]


@pytest.fixture(scope="module")
def bus() -> CommandBus:
    return CommandBus()


@pytest.mark.parametrize("command", VALID_COMMANDS, ids=lambda c: c["op"])
def test_valid_commands_pass(bus: CommandBus, command: dict) -> None:
    bus.validate(wrap(command))


@pytest.mark.parametrize("command", INVALID_COMMANDS, ids=lambda c: str(c)[:50])
def test_invalid_commands_fail(bus: CommandBus, command: dict) -> None:
    with pytest.raises(CommandError):
        bus.validate(wrap(command))


def test_every_valid_op_is_covered(bus: CommandBus) -> None:
    """Each op declared in the schema appears at least once in VALID_COMMANDS."""
    tested = {c["op"] for c in VALID_COMMANDS}
    assert tested == known_ops()


def test_execute_dispatches_in_order(bus: CommandBus) -> None:
    calls: list[str] = []
    bus.register("undo", lambda c: calls.append("undo"))
    bus.register("redo", lambda c: calls.append("redo"))
    bus.execute(wrap({"op": "undo"}, {"op": "redo"}))
    assert calls == ["undo", "redo"]


def test_execute_rejects_unregistered_handler(bus: CommandBus) -> None:
    with pytest.raises(CommandError):
        bus.execute(wrap({"op": "save"}))


def test_register_rejects_unknown_op(bus: CommandBus) -> None:
    with pytest.raises(CommandError):
        bus.register("not_a_real_op", lambda c: None)
