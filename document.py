"""The edited image: original pixels plus a replayable operation log.

``ImageDocument`` owns the original file's pixels (EXIF-orientation corrected)
and a list of schema-valid commands applied to them. Undo/redo replays the log
from the original rather than storing pixel snapshots — the spec's operation-log
model. Handlers in the UI call ``apply``/``undo``/``redo``/``save``; nothing
else mutates pixels.

Save is non-destructive: it writes ``<name>.edited.png`` next to the original.
The original file is only touched by ``overwrite_original``, which the UI
gates behind an explicit confirmation.
"""

from __future__ import annotations

import base64
import io
import os
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat

from commands import CommandError
from export import flatten_to_white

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

# Undo checkpoints: replay restarts from the nearest snapshot instead of the
# original, bounding the ops re-applied per undo. Ops never mutate images in
# place, so a checkpoint is just a reference — no pixel copy.
_CHECKPOINT_EVERY = 8  # keep a periodic snapshot each N ops
_CHECKPOINT_MAX = 3  # periodic snapshots retained (plus the always-kept newest)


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
        self._checkpoints: dict[int, Image.Image] = {}  # op count -> image at that count
        self._saved_at = 0

    @classmethod
    def from_image(cls, image: Image.Image) -> "ImageDocument":
        """An untitled document (e.g. pasted from the clipboard); save needs Save As."""
        doc = cls.__new__(cls)
        doc.path = ""
        doc._original = image
        doc._image = image
        doc.ops = []
        doc._redo = []
        doc._checkpoints = {}
        doc._saved_at = -1  # never saved: even the unedited paste is unsaved work
        return doc

    @property
    def image(self) -> Image.Image:
        return self._image

    @property
    def original(self) -> Image.Image:
        """The baseline pixels the op log replays from (treat as read-only)."""
        return self._original

    @property
    def redo_ops(self) -> list[dict[str, Any]]:
        """Undone ops, in forward (replay) order."""
        return list(reversed(self._redo))

    @property
    def dirty(self) -> bool:
        """True when there is work that has not been written to disk."""
        return len(self.ops) != self._saved_at

    def mark_saved(self) -> None:
        self._saved_at = len(self.ops)

    @property
    def untitled(self) -> bool:
        return not self.path

    @property
    def edited_path(self) -> str:
        stem, _ = os.path.splitext(self.path)
        return f"{stem}.edited.png"

    def apply(self, command: dict[str, Any]) -> None:
        """Apply one already-schema-validated command and log it."""
        self._checkpoint()
        self._image = _apply_op(self._image, command)
        self.ops.append(command)
        self._redo.clear()

    def undo(self, steps: int = 1) -> None:
        steps = min(steps, len(self.ops))
        if not steps:
            return
        self._redo.extend(reversed(self.ops[-steps:]))
        del self.ops[-steps:]
        for count in [c for c in self._checkpoints if c > len(self.ops)]:
            del self._checkpoints[count]
        self._image = self._replay()

    def redo(self, steps: int = 1) -> None:
        for _ in range(min(steps, len(self._redo))):
            self._checkpoint()
            command = self._redo.pop()
            self._image = _apply_op(self._image, command)
            self.ops.append(command)

    def _checkpoint(self) -> None:
        """Snapshot the current image, keeping periodic ones plus the newest.

        The newest pre-op snapshot makes a single-step undo free; the periodic
        ones bound any deeper undo to at most _CHECKPOINT_EVERY replayed ops
        (once past the retained window, replay falls back toward the original).
        """
        count = len(self.ops)
        if count:
            self._checkpoints[count] = self._image
        periodic = sorted(c for c in self._checkpoints if c and c % _CHECKPOINT_EVERY == 0)
        keep = set(periodic[-_CHECKPOINT_MAX:])
        keep.add(count)
        self._checkpoints = {c: image for c, image in self._checkpoints.items() if c in keep}

    def save(self) -> str:
        """Write the edited image next to the original; never touches it."""
        if self.untitled:
            raise CommandError("untitled image: use Save As to pick a location")
        self._image.save(self.edited_path, format="PNG")
        self.mark_saved()
        return self.edited_path

    def overwrite_original(self) -> str:
        """DESTRUCTIVE: replace the original file. The UI confirms before calling."""
        if self.untitled:
            raise CommandError("untitled image: there is no original to overwrite")
        image = self._image
        ext = os.path.splitext(self.path)[1].lower()
        if ext in (".jpg", ".jpeg", ".bmp") and image.mode == "RGBA":
            image = flatten_to_white(image)
        image.save(self.path)
        # The edited state is now the baseline: restart the log from it.
        self._original = self._image
        self.ops.clear()
        self._redo.clear()
        self._checkpoints.clear()
        self._saved_at = 0
        return self.path

    def _replay(self) -> Image.Image:
        start, image = 0, self._original
        for count, snapshot in self._checkpoints.items():  # running max <= len(ops)
            if start < count <= len(self.ops):
                start, image = count, snapshot
        for command in self.ops[start:]:
            image = _apply_op(image, command)
        return image


def _apply_op(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    op = command["op"]
    handler = _OPS.get(op)
    if handler is None:
        raise CommandError(f"op {op!r} is not a pixel operation ImageDocument can apply")
    return handler(image, command)


def _op_crop(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    return image.crop(_clamped_box(image, command["rect"]))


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


# Photo adjustments work on RGB and carry the alpha channel through untouched.


def _rgb_and_alpha(image: Image.Image) -> tuple[Image.Image, Image.Image | None]:
    if image.mode == "P" and "transparency" in image.info:
        image = image.convert("RGBA")  # palette transparency has no band until converted
    alpha = image.getchannel("A") if "A" in image.getbands() else None
    return (image if image.mode == "RGB" else image.convert("RGB")), alpha


def _merge_alpha(rgb: Image.Image, alpha: Image.Image | None) -> Image.Image:
    if alpha is None:
        return rgb
    result = rgb.convert("RGBA")
    result.putalpha(alpha)
    return result


def _stat_mask(alpha: Image.Image | None) -> Image.Image | None:
    """Alpha as a histogram mask so fully transparent pixels can't skew statistics."""
    if alpha is None or alpha.getbbox() is None:  # no alpha, or nothing visible
        return None
    return alpha


def _op_adjust(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    rgb, alpha = _rgb_and_alpha(image)
    enhancers = (
        ("brightness", ImageEnhance.Brightness),
        ("contrast", ImageEnhance.Contrast),
        ("saturation", ImageEnhance.Color),
        ("sharpness", ImageEnhance.Sharpness),
    )
    for key, enhancer in enhancers:
        factor = command.get(key)
        if factor is not None and factor != 1.0:
            rgb = enhancer(rgb).enhance(factor)
    return _merge_alpha(rgb, alpha)


def _op_auto_fix(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    rgb, alpha = _rgb_and_alpha(image)
    rgb = ImageOps.autocontrast(rgb, cutoff=1, mask=_stat_mask(alpha))
    rgb = ImageEnhance.Color(rgb).enhance(1.12)
    rgb = ImageEnhance.Sharpness(rgb).enhance(1.15)
    return _merge_alpha(rgb, alpha)


def _op_auto_contrast(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    rgb, alpha = _rgb_and_alpha(image)
    return _merge_alpha(ImageOps.autocontrast(rgb, cutoff=command.get("cutoff", 1), mask=_stat_mask(alpha)), alpha)


def _op_white_balance(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    rgb, alpha = _rgb_and_alpha(image)
    means = ImageStat.Stat(rgb, _stat_mask(alpha)).mean
    gray = sum(means) / 3
    channels = [
        channel.point(lambda v, s=(gray / m if m else 1.0): min(255, round(v * s)))
        for channel, m in zip(rgb.split(), means, strict=True)
    ]
    return _merge_alpha(Image.merge("RGB", channels), alpha)


def _op_grayscale(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    rgb, alpha = _rgb_and_alpha(image)
    return _merge_alpha(ImageOps.grayscale(rgb).convert("RGB"), alpha)


def _op_invert(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    rgb, alpha = _rgb_and_alpha(image)
    return _merge_alpha(ImageOps.invert(rgb), alpha)


def _clamped_box(image: Image.Image, rect: dict[str, int]) -> tuple[int, int, int, int]:
    left = max(rect["x"], 0)
    top = max(rect["y"], 0)
    right = min(rect["x"] + rect["width"], image.width)
    bottom = min(rect["y"] + rect["height"], image.height)
    if right <= left or bottom <= top:
        raise CommandError("region lies outside the image")
    return (left, top, right, bottom)


def _op_blur_region(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    box = _clamped_box(image, command["rect"])
    result = image.copy()
    result.paste(result.crop(box).filter(ImageFilter.GaussianBlur(command.get("radius", 12))), box)
    return result


def _op_redact_region(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    box = _clamped_box(image, command["rect"])
    result = image.copy()
    if command.get("style", "solid") == "pixelate":
        cell = command.get("pixel_size", 16)
        region = result.crop(box)
        coarse = region.resize((max(1, region.width // cell), max(1, region.height // cell)), Image.Resampling.NEAREST)
        result.paste(coarse.resize(region.size, Image.Resampling.NEAREST), box)
    else:
        ImageDraw.Draw(result).rectangle(
            (box[0], box[1], box[2] - 1, box[3] - 1), fill=_parse_color(command.get("color", "#000000"))[:3]
        )
    return result


def _op_paste(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    if command.get("mode", "new_image") != "onto_current":
        raise CommandError("paste new_image starts a new document; it is not a pixel op")
    data = command.get("data")
    if not data:
        raise CommandError("paste onto_current needs embedded image data")
    pasted = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGBA")
    position = command.get("position")
    if position is None:
        offset = ((image.width - pasted.width) // 2, (image.height - pasted.height) // 2)
    else:
        offset = (position["x"], position["y"])
    result = image.convert("RGBA")
    result.alpha_composite(pasted, dest=(max(0, offset[0]), max(0, offset[1])))
    return result


# Annotations rasterize at apply time: the op log still makes them fully
# undoable, and later geometry ops (crop after annotate) stay simple because
# the pixels are already in place when those ops run.

_FONT_CANDIDATES = (
    "DejaVuSans-Bold.ttf",
    "DejaVuSans.ttf",
    "arialbd.ttf",
    "arial.ttf",
    "segoeui.ttf",
)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _arrow_head(start: tuple[int, int], end: tuple[int, int], width: int) -> list[tuple[float, float]]:
    """Triangle points for an arrow head at ``end``."""
    import math

    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    length = max(12.0, width * 4.0)
    spread = math.pi / 7
    return [
        (end[0], end[1]),
        (end[0] - length * math.cos(angle - spread), end[1] - length * math.sin(angle - spread)),
        (end[0] - length * math.cos(angle + spread), end[1] - length * math.sin(angle + spread)),
    ]


def _op_annotate(image: Image.Image, command: dict[str, Any]) -> Image.Image:
    shape = command["shape"]
    kind = shape["kind"]
    base = image.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    if kind == "rect":
        rect = shape["rect"]
        box = (rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"])
        fill = _parse_color(shape["fill_color"]) if "fill_color" in shape else None
        draw.rectangle(
            box,
            outline=_parse_color(shape.get("stroke_color", "#FF3B30")),
            width=shape.get("stroke_width", 3),
            fill=fill,
        )
    elif kind == "arrow":
        start = (shape["start"]["x"], shape["start"]["y"])
        end = (shape["end"]["x"], shape["end"]["y"])
        color = _parse_color(shape.get("color", "#FF3B30"))
        draw.line((start, end), fill=color, width=shape.get("width", 3))
        draw.polygon(_arrow_head(start, end, shape.get("width", 3)), fill=color)
    elif kind == "text":
        position = (shape["position"]["x"], shape["position"]["y"])
        font = _load_font(shape.get("font_size", 18))
        if "background_color" in shape:
            pad = 4
            box = draw.textbbox(position, shape["text"], font=font)
            draw.rectangle(
                (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad),
                fill=_parse_color(shape["background_color"]),
            )
        draw.text(position, shape["text"], font=font, fill=_parse_color(shape.get("color", "#FF3B30")))
    elif kind == "highlight":
        rect = shape["rect"]
        box = (rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"])
        draw.rectangle(box, fill=_parse_color(shape.get("color", "#FFEB3B66")))
    elif kind == "freehand":
        points = [(p["x"], p["y"]) for p in shape["points"]]
        width = shape.get("width", 3)
        color = _parse_color(shape.get("color", "#FF3B30"))
        draw.line(points, fill=color, width=width, joint="curve")
        # Round caps so fast strokes do not look chopped.
        radius = width / 2
        for x, y in (points[0], points[-1]):
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)

    return Image.alpha_composite(base, overlay)


_OPS = {
    "crop": _op_crop,
    "rotate": _op_rotate,
    "flip": _op_flip,
    "resize_image": _op_resize_image,
    "resize_canvas": _op_resize_canvas,
    "adjust": _op_adjust,
    "auto_fix": _op_auto_fix,
    "auto_contrast": _op_auto_contrast,
    "white_balance": _op_white_balance,
    "grayscale": _op_grayscale,
    "invert": _op_invert,
    "annotate": _op_annotate,
    "blur_region": _op_blur_region,
    "redact_region": _op_redact_region,
    "paste": _op_paste,
}
