"""The edited image: original pixels plus a replayable operation log.

``ImageDocument`` owns the original file's pixels (EXIF-orientation corrected)
and a list of schema-valid commands applied to them. Undo/redo replays the log
from the original rather than storing pixel snapshots — the spec's operation-log
model. Handlers in the UI call ``apply``/``undo``/``redo``/``save``; nothing
else mutates pixels.

Save is non-destructive: it writes ``<name>.edited.png`` next to the original.
The original file is only touched by an explicit ``overwrite_original``
command (not implemented yet).
"""

from __future__ import annotations

import os
from typing import Any

from PIL import Image, ImageOps

from commands import CommandError

_FILTERS = {
    "lanczos": Image.Resampling.LANCZOS,
    "bicubic": Image.Resampling.BICUBIC,
    "nearest": Image.Resampling.NEAREST,
}

# Right-angle clockwise rotations map to lossless transposes (PIL's enum names
# describe counter-clockwise rotation, hence the apparent mismatch).
_RIGHT_ANGLES = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def _parse_color(value: str) -> tuple[int, int, int, int]:
    """#RRGGBB or #RRGGBBAA hex (already schema-validated) to an RGBA tuple."""
    raw = value.lstrip("#")
    r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    a = int(raw[6:8], 16) if len(raw) == 8 else 255
    return (r, g, b, a)


def _anchor_xy(anchor: str, outer: tuple[int, int], inner: tuple[int, int]) -> tuple[int, int]:
    """Top-left offset that places the inner size within the outer per the anchor."""
    horizontal = {"top-left": 0, "left": 0, "bottom-left": 0, "top": 1, "center": 1, "bottom": 1}.get(anchor, 2)
    vertical = {"top-left": 0, "top": 0, "top-right": 0, "left": 1, "center": 1, "right": 1}.get(anchor, 2)
    x = (0, (outer[0] - inner[0]) // 2, outer[0] - inner[0])[horizontal]
    y = (0, (outer[1] - inner[1]) // 2, outer[1] - inner[1])[vertical]
    return x, y


class ImageDocument:
    """An open image plus its operation log."""

    def __init__(self, path: str) -> None:
        self.path = os.path.abspath(path)
        with Image.open(self.path) as handle:
            image = ImageOps.exif_transpose(handle)
            image.load()
        self._original = image
        self._image = image
        self.ops: list[dict[str, Any]] = []
        self._redo: list[dict[str, Any]] = []

    @property
    def image(self) -> Image.Image:
        return self._image

    @property
    def dirty(self) -> bool:
        return bool(self.ops)

    @property
    def edited_path(self) -> str:
        stem, _ = os.path.splitext(self.path)
        return f"{stem}.edited.png"

    def apply(self, command: dict[str, Any]) -> None:
        """Apply one already-schema-validated command and log it."""
        self._image = _apply_op(self._image, command)
        self.ops.append(command)
        self._redo.clear()

    def undo(self, steps: int = 1) -> None:
        steps = min(steps, len(self.ops))
        if not steps:
            return
        self._redo.extend(reversed(self.ops[-steps:]))
        del self.ops[-steps:]
        self._image = self._replay()

    def redo(self, steps: int = 1) -> None:
        for _ in range(min(steps, len(self._redo))):
            command = self._redo.pop()
            self._image = _apply_op(self._image, command)
            self.ops.append(command)

    def save(self) -> str:
        """Write the edited image next to the original; never touches it."""
        self._image.save(self.edited_path, format="PNG")
        return self.edited_path

    def _replay(self) -> Image.Image:
        image = self._original
        for command in self.ops:
            image = _apply_op(image, command)
        return image


def _apply_op(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    op = command["op"]
    handler = _OPS.get(op)
    if handler is None:
        raise CommandError(f"op {op!r} is not a pixel operation ImageDocument can apply")
    return handler(image, command)


def _op_crop(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    rect = command["rect"]
    left = max(rect["x"], 0)
    top = max(rect["y"], 0)
    right = min(rect["x"] + rect["width"], image.width)
    bottom = min(rect["y"] + rect["height"], image.height)
    if right <= left or bottom <= top:
        raise CommandError("crop rect lies outside the image")
    return image.crop((left, top, right, bottom))


def _op_rotate(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    degrees = command["degrees"] % 360
    if degrees == 0:
        return image
    if degrees in _RIGHT_ANGLES and float(command["degrees"]).is_integer():
        return image.transpose(_RIGHT_ANGLES[int(degrees)])
    background = command.get("background", "transparent")
    if background == "transparent":
        return image.convert("RGBA").rotate(-degrees, expand=True, resample=Image.Resampling.BICUBIC)
    return image.convert("RGBA").rotate(
        -degrees, expand=True, resample=Image.Resampling.BICUBIC, fillcolor=_parse_color(background)
    )


def _op_flip(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    if command["direction"] == "horizontal":
        return image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def _op_resize_image(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    keep_aspect = command.get("keep_aspect", True)
    resample = _FILTERS[command.get("filter", "lanczos")]
    scale = command.get("scale")
    width, height = command.get("width"), command.get("height")
    if scale is not None:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    elif keep_aspect:
        if width and height:
            ratio = min(width / image.width, height / image.height)
        else:
            ratio = (width / image.width) if width else (height / image.height)  # type: ignore[operator]
        size = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
    else:
        size = (width or image.width, height or image.height)
    return image.resize(size, resample=resample)


def _op_resize_canvas(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    width, height = command["width"], command["height"]
    background = command.get("background", "transparent")
    if background == "transparent":
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        source = image.convert("RGBA")
    else:
        canvas = Image.new("RGBA", (width, height), _parse_color(background))
        source = image.convert("RGBA")
    offset = _anchor_xy(command.get("anchor", "center"), (width, height), source.size)
    canvas.paste(source, offset, source)
    return canvas


_OPS = {
    "crop": _op_crop,
    "rotate": _op_rotate,
    "flip": _op_flip,
    "resize_image": _op_resize_image,
    "resize_canvas": _op_resize_canvas,
}
