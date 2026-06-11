"""Build the shipped logo assets from the AI-generated source art.

The sources (icon-source.png, wordmark-source.png) have a *painted*
checkerboard instead of a real alpha channel. This script removes it and
emits the assets the app and README actually use:

    python packaging/make_assets.py

      icon.png      512px app icon, real transparency
      icon.ico      multi-size Windows icon (16-256px)
      wordmark.png  trimmed wordmark, real transparency

Checkerboard detection: near-neutral pixels above a brightness floor are
grouped into connected regions; regions touching the image border are
background. Enclosed regions are only removed where the artwork genuinely
encloses checkerboard (the wordmark's letter counters) — and then only when
their interior shows both checker shades. The icon never removes enclosed
regions at all: its solid light elements (white crop brackets, the stone's
highlight edge) carry soft gradients that overlap the checker's shade range,
so any shade-based rule would eat them. The icon also uses a lower brightness
floor to catch checkerboard dimmed by the tile's drop shadow.
"""

from __future__ import annotations

import os
from collections import deque

from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))

# A checkerboard region must span both shades in its interior: pixels at
# least this bright and pixels at most this dark (luminance).
SHADE_LIGHT = 249
SHADE_DARK = 245
# Minimum interior pixels of each shade before a region counts as checkerboard.
MIN_INTERIOR = 30


def remove_checkerboard(image: Image.Image, remove_enclosed: bool, min_brightness: int = 215) -> Image.Image:
    width, height = image.size
    rgb = image.convert("RGB")
    pixels = rgb.load()

    def is_candidate(pixel: tuple[int, int, int]) -> bool:
        """Near-neutral pixels bright enough to be checkerboard background."""
        r, g, b = pixel
        return min(r, g, b) > min_brightness and max(r, g, b) - min(r, g, b) < 22

    candidate = [[is_candidate(pixels[x, y]) for x in range(width)] for y in range(height)]
    background = [[False] * width for _ in range(height)]
    seen = [[False] * width for _ in range(height)]

    for start_y in range(height):
        for start_x in range(width):
            if seen[start_y][start_x] or not candidate[start_y][start_x]:
                continue
            # BFS one candidate component, tracking the evidence that it is
            # checkerboard rather than a solid light element of the artwork.
            component: list[tuple[int, int]] = []
            touches_border = False
            interior_light = interior_dark = 0
            queue = deque([(start_x, start_y)])
            seen[start_y][start_x] = True
            while queue:
                x, y = queue.popleft()
                component.append((x, y))
                if x in (0, width - 1) or y in (0, height - 1):
                    touches_border = True
                else:
                    neighbors = ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
                    if all(candidate[ny][nx] for nx, ny in neighbors):
                        lum = sum(pixels[x, y]) // 3
                        interior_light += lum >= SHADE_LIGHT
                        interior_dark += lum <= SHADE_DARK
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < width and 0 <= ny < height and not seen[ny][nx] and candidate[ny][nx]:
                        seen[ny][nx] = True
                        queue.append((nx, ny))
            checker_interior = interior_light >= MIN_INTERIOR and interior_dark >= MIN_INTERIOR
            if touches_border or (remove_enclosed and checker_interior):
                for x, y in component:
                    background[y][x] = True

    alpha = Image.new("L", (width, height), 255)
    alpha_px = alpha.load()
    for y in range(height):
        for x in range(width):
            if background[y][x]:
                alpha_px[x, y] = 0
    # Erode 1px then blur to swallow the light anti-aliasing fringe left
    # where the artwork blended into the checkerboard.
    alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))

    result = rgb.convert("RGBA")
    result.putalpha(alpha)
    return result.crop(alpha.getbbox())


def main() -> None:
    icon = remove_checkerboard(
        Image.open(os.path.join(HERE, "icon-source.png")), remove_enclosed=False, min_brightness=185
    )
    square = icon.resize((512, 512), resample=Image.Resampling.LANCZOS)
    square.save(os.path.join(HERE, "icon.png"))
    square.save(
        os.path.join(HERE, "icon.ico"),
        sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)],
    )

    wordmark = remove_checkerboard(Image.open(os.path.join(HERE, "wordmark-source.png")), remove_enclosed=True)
    wordmark.save(os.path.join(HERE, "wordmark.png"))

    print("wrote icon.png, icon.ico, wordmark.png")


if __name__ == "__main__":
    main()
