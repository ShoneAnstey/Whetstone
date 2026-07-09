"""Encoding and web-asset export: the pixels-to-files half of the command API.

Pure Pillow, no Qt — unit-testable headless. ``export_image`` implements the
"compress under X KB" search; ``export_preset`` emits the common web asset
sizes from a single source image.
"""

from __future__ import annotations

import io
import os

from PIL import Image

from commands import CommandError

# JPEG/WebP quality search range for max_kb. Below ~10 the output is garbage;
# above 95 encoders blow up file size for no visible gain.
QUALITY_FLOOR = 10
QUALITY_CEILING = 95


def flatten_to_white(image: Image.Image) -> Image.Image:
    """Composite an RGBA image onto white for formats without alpha."""
    background = Image.new("RGB", image.size, (255, 255, 255))
    background.paste(image, mask=image.getchannel("A"))
    return background


def _prepare(image: Image.Image, format: str) -> Image.Image:
    if format == "jpeg":
        return flatten_to_white(image) if image.mode == "RGBA" else image.convert("RGB")
    if image.mode not in ("RGB", "RGBA"):
        return image.convert("RGBA")
    return image


def encode(image: Image.Image, format: str, quality: int | None = None) -> bytes:
    """Encode to bytes. Metadata is stripped by construction: only pixels go in."""
    image = _prepare(image, format)
    buffer = io.BytesIO()
    options: dict = {"optimize": True} if format == "png" else {"quality": quality or 85}
    if format == "webp" and quality is None:
        options["quality"] = 85
    image.save(buffer, format=format.upper(), **options)
    return buffer.getvalue()


def encode_under_kb(image: Image.Image, format: str, max_kb: int, quality: int | None = None) -> bytes:
    """Largest-quality encoding that fits in max_kb, or CommandError if impossible."""
    limit = max_kb * 1024
    if format == "png":
        data = encode(image, "png")
        if len(data) <= limit:
            return data
        raise CommandError(
            f"PNG is {len(data) // 1024} KB and PNG has no quality dial — export as WebP or JPEG to hit {max_kb} KB"
        )
    ceiling = min(quality or QUALITY_CEILING, QUALITY_CEILING)
    data = encode(image, format, ceiling)
    if len(data) <= limit:
        return data
    floor_data = encode(image, format, QUALITY_FLOOR)
    if len(floor_data) > limit:
        raise CommandError(
            f"{format.upper()} at minimum quality is still {len(floor_data) // 1024} KB; "
            f"resize the image to get under {max_kb} KB"
        )
    low, high = QUALITY_FLOOR, ceiling
    best = floor_data
    while low <= high:
        mid = (low + high) // 2
        candidate = encode(image, format, mid)
        if len(candidate) <= limit:
            best = candidate
            low = mid + 1
        else:
            high = mid - 1
    return best


def export_image(
    image: Image.Image,
    path: str,
    format: str,
    quality: int | None = None,
    max_kb: int | None = None,
) -> str:
    data = encode_under_kb(image, format, max_kb, quality) if max_kb else encode(image, format, quality)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


def format_for_path(path: str) -> str:
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    mapped = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp"}.get(ext)
    if mapped is None:
        raise CommandError(f"unsupported export extension {ext!r}: use png, jpg, or webp")
    return mapped


def cover(image: Image.Image, width: int, height: int) -> Image.Image:
    """Scale to fill width x height, center-cropping the overflow."""
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (max(width, round(image.width * scale)), max(height, round(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def fit(image: Image.Image, bound: int) -> Image.Image:
    """Scale down to fit within a bound x bound box (never upscales)."""
    if max(image.size) <= bound:
        return image
    ratio = bound / max(image.size)
    return image.resize(
        (max(1, round(image.width * ratio)), max(1, round(image.height * ratio))), Image.Resampling.LANCZOS
    )


def export_preset(image: Image.Image, preset: str, output_dir: str) -> list[str]:
    """Write the files for one web-asset preset; returns the paths written."""
    os.makedirs(output_dir, exist_ok=True)
    out: list[str] = []

    def write(name: str, img: Image.Image) -> None:
        path = os.path.join(output_dir, name)
        img.save(path)
        out.append(path)

    if preset == "favicon":
        square = cover(image, 512, 512)
        for size in (16, 32, 48):
            write(f"favicon-{size}.png", square.resize((size, size), Image.Resampling.LANCZOS))
        ico_path = os.path.join(output_dir, "favicon.ico")
        square.resize((48, 48), Image.Resampling.LANCZOS).save(ico_path, sizes=[(16, 16), (32, 32), (48, 48)])
        out.append(ico_path)
    elif preset == "apple-touch-180":
        write("apple-touch-icon.png", cover(image, 180, 180))
    elif preset == "app-icon-512":
        write("app-icon-512.png", cover(image, 512, 512))
    elif preset == "og-1200x630":
        write("og-image.png", cover(image, 1200, 630))
    elif preset == "square-profile-512":
        write("profile-512.png", cover(image, 512, 512))
    elif preset == "thumbnail-320":
        write("thumbnail-320.png", fit(image, 320))
    else:
        raise CommandError(f"unknown preset {preset!r}")
    return out
