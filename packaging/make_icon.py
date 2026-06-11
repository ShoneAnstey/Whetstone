"""Generate the placeholder Whetstone icon (a whetstone sharpening a pixel).

Deterministic Pillow drawing, supersampled 4x for clean edges:

    python packaging/make_icon.py

Writes icon.png (512px) next to this script. Placeholder until a designed
logo replaces it — regenerate freely.
"""

from __future__ import annotations

import os

from PIL import Image, ImageDraw

SIZE = 512
SS = 4  # supersampling factor

SLATE = (58, 68, 81, 255)
SLATE_LIGHT = (95, 109, 126, 255)
AMBER = (245, 158, 11, 255)
SPARK = (255, 224, 130, 255)


def draw_icon() -> Image.Image:
    size = SIZE * SS
    icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # The stone: a rounded slab with a lighter top facet, drawn straight on its
    # own layer then tilted so the sharpening edge runs diagonally.
    stone = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(stone)
    left, right = int(size * 0.10), int(size * 0.90)
    top, bottom = int(size * 0.42), int(size * 0.74)
    radius = int(size * 0.07)
    draw.rounded_rectangle((left, top, right, bottom), radius=radius, fill=SLATE)
    draw.rounded_rectangle((left, top, right, top + int(size * 0.09)), radius=radius, fill=SLATE_LIGHT)
    stone = stone.rotate(12, resample=Image.Resampling.BICUBIC, center=(size // 2, int(size * 0.58)))
    icon.alpha_composite(stone)

    # The pixel being sharpened: an amber square resting on the stone's edge.
    draw = ImageDraw.Draw(icon)
    px = int(size * 0.17)
    px_x, px_y = int(size * 0.60), int(size * 0.20)
    draw.rounded_rectangle((px_x, px_y, px_x + px, px_y + px), radius=px // 6, fill=AMBER)

    # Sparks flying off the contact point.
    width = max(SS * 3, 6)
    cx, cy = px_x - int(size * 0.02), px_y + px + int(size * 0.02)
    for dx, dy, length in ((-1, -0.4, 0.10), (-1, 0.25, 0.085), (-0.55, -1, 0.075)):
        ex = cx + int(size * length * dx * 1.6)
        ey = cy + int(size * length * dy * 1.6)
        draw.line((cx, cy, ex, ey), fill=SPARK, width=width)

    return icon.resize((SIZE, SIZE), resample=Image.Resampling.LANCZOS)


def main() -> None:
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")
    draw_icon().save(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
