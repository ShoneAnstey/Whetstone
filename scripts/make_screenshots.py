"""Regenerate the README screenshots in images/screenshots/.

Run from the repository root:  .venv/bin/python scripts/make_screenshots.py

It starts the real main window headless, with throwaway settings and sample
images it draws itself, so no personal file or setting appears in a shot.
"""

from __future__ import annotations

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

OUT = os.path.join(ROOT, "images", "screenshots")
WORK = tempfile.mkdtemp(prefix="whetstone-shots-")


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(name, size)


def make_invoice(path: str) -> None:
    """A made-up billing page, the kind of screenshot people need to redact."""
    img = Image.new("RGB", (1100, 700), "#F5F6F8")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1100, 64), fill="#1F2937")
    d.text((28, 18), "Northwind Hosting", font=font(24, True), fill="#FFFFFF")
    d.text((880, 22), "Billing  ·  Account", font=font(17), fill="#CBD5E1")
    d.rounded_rectangle((28, 92, 700, 660), 10, fill="#FFFFFF", outline="#E2E5EA")
    d.text((52, 114), "Invoice #20418", font=font(26, True), fill="#111827")
    d.text((52, 152), "Issued 3 March  ·  Due 2 April", font=font(16), fill="#6B7280")
    rows = [
        ("Cloud server, 4 vCPU", "$48.00"),
        ("Managed backups", "$12.00"),
        ("Object storage, 250 GB", "$5.75"),
        ("Support plan", "$19.00"),
    ]
    y = 212
    for name, price in rows:
        d.text((52, y), name, font=font(18), fill="#1F2937")
        d.text((600, y), price, font=font(18), fill="#1F2937")
        d.line((52, y + 36, 676, y + 36), fill="#EEF0F3", width=2)
        y += 54
    d.text((52, y + 14), "Total due", font=font(21, True), fill="#111827")
    d.text((586, y + 14), "$84.75", font=font(21, True), fill="#111827")
    d.rounded_rectangle((52, 560, 250, 612), 8, fill="#2563EB")
    d.text((92, 574), "Pay invoice", font=font(19, True), fill="#FFFFFF")
    d.rounded_rectangle((728, 92, 1072, 400), 10, fill="#FFFFFF", outline="#E2E5EA")
    d.text((752, 114), "Payment method", font=font(19, True), fill="#111827")
    d.text((752, 162), "Card number", font=font(14), fill="#6B7280")
    d.text((752, 184), "4929 1038 5521 7764", font=font(19), fill="#1F2937")
    d.text((752, 232), "Name on card", font=font(14), fill="#6B7280")
    d.text((752, 254), "Jordan A. Example", font=font(19), fill="#1F2937")
    d.text((752, 302), "API key", font=font(14), fill="#6B7280")
    d.text((752, 324), "nw_live_8f3a91c2d7e04b65", font=font(17), fill="#1F2937")
    img.save(path)


def make_photo(path: str) -> None:
    """A soft landscape drawn in code, for the optimizer shot."""
    w, h = 1600, 1000
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / h
        for x in range(w):
            px[x, y] = (int(250 - 120 * t), int(190 - 60 * t), int(140 + 70 * t))
    d = ImageDraw.Draw(img)
    d.ellipse((1120, 150, 1330, 360), fill=(255, 236, 190))
    d.polygon([(0, 760), (380, 420), (700, 700), (1020, 380), (1600, 780), (1600, 1000), (0, 1000)], fill=(56, 62, 92))
    d.polygon([(0, 860), (500, 640), (900, 850), (1300, 660), (1600, 840), (1600, 1000), (0, 1000)], fill=(34, 38, 60))
    img.save(path, quality=95)


def settle(ms: int = 600) -> None:
    QTest.qWait(ms)
    QApplication.processEvents()


def shot(widget, name: str) -> None:
    settle()
    widget.grab().save(os.path.join(OUT, name))
    print("wrote", name)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, WORK)
    app = QApplication.instance() or QApplication([])

    from commands import wrap
    from theme import apply_theme
    from viewer import MainWindow

    apply_theme(app)

    invoice = os.path.join(WORK, "billing-page.png")
    photo = os.path.join(WORK, "evening-ridge.jpg")
    make_invoice(invoice)
    make_photo(photo)

    window = MainWindow()
    window.resize(1360, 860)
    window.show()
    settle()
    window.open_image(photo)
    window.open_image(invoice)
    settle(900)
    window.bus.execute(
        wrap(
            {"op": "redact_region", "rect": {"x": 748, "y": 180, "width": 250, "height": 30}},
            {
                "op": "redact_region",
                "rect": {"x": 748, "y": 250, "width": 220, "height": 30},
                "style": "pixelate",
                "pixel_size": 8,
            },
            {"op": "redact_region", "rect": {"x": 748, "y": 320, "width": 290, "height": 28}},
            {
                "op": "annotate",
                "shape": {"kind": "rect", "rect": {"x": 572, "y": 418, "width": 116, "height": 50}, "stroke_width": 4},
            },
            {
                "op": "annotate",
                "shape": {"kind": "arrow", "start": {"x": 470, "y": 520}, "end": {"x": 566, "y": 462}, "width": 4},
            },
            {
                "op": "annotate",
                "shape": {
                    "kind": "text",
                    "position": {"x": 300, "y": 512},
                    "text": "Check this total",
                    "font_size": 22,
                },
            },
        )
    )
    shot(window, "redact.png")

    window.tabs.setCurrentIndex(0)
    settle(700)
    shot(window, "viewer.png")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
