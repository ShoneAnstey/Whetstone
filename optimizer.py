"""Image optimization without Qt. Never modifies the source or writes over it."""

from dataclasses import dataclass
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image, ImageCms
from commands import CommandError
from export import flatten_to_white


@dataclass(frozen=True)
class Options:
    format: str = "jpeg"
    quality: int = 85
    max_kb: int = 0
    max_dimension: int = 0
    colors: int = 0
    progressive: bool = True
    preserve_color: bool = True
    oxipng: bool = False


@dataclass
class Result:
    data: bytes
    image: Image.Image
    quality: int | None
    note: str


def optimize(source, options):
    if options.format not in ("png", "jpeg", "webp"):
        raise CommandError("Unsupported format")
    if not 10 <= options.quality <= 95:
        raise CommandError("Quality must be between 10 and 95")
    if options.colors not in (0, 64, 128, 256):
        raise CommandError("Choose original colors or 64, 128, 256 colors")
    if options.max_kb < 0 or options.max_dimension < 0:
        raise CommandError("Size limits cannot be negative")
    image = source.copy()
    profile = image.info.get("icc_profile") if options.preserve_color else None
    if "transparency" in image.info:
        image = image.convert("RGBA")
    if profile and image.mode in ("CMYK", "LAB"):
        # Convert pixels and profile together; never label RGB with a CMYK profile.
        rgb_profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
        image = ImageCms.profileToProfile(
            image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), rgb_profile, outputMode="RGB"
        )
        profile = rgb_profile.tobytes()
    image.info.clear()  # Explicit privacy policy, not an implicit Pillow default.
    if options.max_dimension:
        image.thumbnail((options.max_dimension, options.max_dimension), Image.Resampling.LANCZOS)
    if options.format == "jpeg":
        image = (
            flatten_to_white(image.convert("RGBA"))
            if "A" in image.getbands() or "transparency" in source.info
            else (image if image.mode in ("RGB", "L") else image.convert("RGB"))
        )
    elif image.mode not in ("RGB", "RGBA", "P", "L", "LA", "I", "I;16", "1"):
        image = image.convert("RGB")
    if options.format == "png" and options.colors:
        image = image.convert("RGBA").quantize(colors=options.colors, method=Image.Quantize.FASTOCTREE)

    def encode(quality):
        buffer = io.BytesIO()
        params = {"icc_profile": profile} if profile else {}
        if options.format == "jpeg":
            params.update(quality=quality, optimize=True, progressive=options.progressive)
        elif options.format == "png":
            params.update(optimize=True)
        else:
            params.update(quality=quality, method=6)
        image.save(buffer, format=options.format.upper(), **params)
        return buffer.getvalue()

    quality = options.quality
    data = encode(quality)
    limit = options.max_kb * 1024
    if options.format != "png" and limit and len(data) > limit:
        # A bounded search; every accepted candidate is measured.
        low, high = 10, options.quality - 1
        best = None
        while low <= high:
            mid = (low + high) // 2
            candidate = encode(mid)
            if len(candidate) <= limit:
                best = (candidate, mid)
                low = mid + 1
            else:
                high = mid - 1
        if best:
            data, quality = best
    note = "PNG palette reduction changes colors." if options.format == "png" and options.colors else ""
    if options.format == "png" and options.oxipng:
        executable = shutil.which("oxipng")
        if not executable:
            raise CommandError("Oxipng is not installed. Turn off extra compression or install it first.")
        with tempfile.TemporaryDirectory(prefix="whetstone-optimize-") as directory:
            p = Path(directory) / "image.png"
            p.write_bytes(data)
            subprocess.run(
                [executable, "-o", "2", "--strip", "safe", str(p)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
            )
            candidate = p.read_bytes()
            if len(candidate) < len(data):
                data = candidate
    if limit and len(data) > limit:
        raise CommandError(
            f"Cannot meet {options.max_kb} KiB with these settings. "
            "Choose smaller dimensions, fewer PNG colors, or another format."
        )
    preview = Image.open(io.BytesIO(data))
    preview.load()
    return Result(data, preview, quality if options.format != "png" else None, note)


def save_copy(data, destination, source_path=""):
    dest = Path(destination).absolute()
    if source_path:
        source = Path(source_path).absolute()
        if dest.resolve() == source.resolve() or (dest.exists() and source.exists() and os.path.samefile(dest, source)):
            raise CommandError("Optimize saves a separate copy. Choose a different filename.")
    # No implicit replacement, including symlinks/hardlinks to another source.
    with dest.open("xb") as output:
        output.write(data)
