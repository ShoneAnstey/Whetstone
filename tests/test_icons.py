"""Icons: every name the UI asks for exists, and each renders whole at any display scale.

The scale test is a regression guard: icons were once rendered with
``QSvgRenderer.render(painter)`` onto a HiDPI pixmap, which drew them at
pixel-ratio times their size so only the top-left corner was visible on any
display scaled above 100%.
"""

from __future__ import annotations

import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtCore import QByteArray, QRect, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QIcon, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import icons  # noqa: E402
import theme  # noqa: E402
from panels import history  # noqa: E402

NAMES = sorted(icons._BODIES)


@pytest.fixture(scope="module", autouse=True)
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _alpha(image: QImage) -> list[list[int]]:
    return [[(image.pixel(x, y) >> 24) & 0xFF for x in range(image.width())] for y in range(image.height())]


def _halved(alpha: list[list[int]]) -> list[list[float]]:
    """2x2 box-average, to compare a 2x rendering against the 1x one."""
    size = len(alpha) // 2
    return [
        [
            (alpha[2 * y][2 * x] + alpha[2 * y][2 * x + 1] + alpha[2 * y + 1][2 * x] + alpha[2 * y + 1][2 * x + 1]) / 4
            for x in range(size)
        ]
        for y in range(size)
    ]


def _used_names() -> set[str]:
    """Icon names referenced by the UI code."""
    with open(os.path.join(ROOT, "viewer.py"), encoding="utf-8") as handle:
        source = handle.read()
    names = set(re.findall(r'icon="([a-z0-9-]+)"', source))
    names |= set(re.findall(r'icons\.icon\("([a-z0-9-]+)"\)', source))
    names |= set(re.findall(r'^\s+tool\(.*,\s*"([a-z0-9-]+)"\)', source, flags=re.MULTILINE))
    names |= set(history._OP_ICONS.values()) | set(history._SHAPE_ICONS.values())
    names |= {"check", "image", "redact", "pixelate", "draw"}  # history panel / thumbnail strip literals
    return names


def test_every_referenced_icon_exists() -> None:
    used = _used_names()
    assert len(used) > 30, "the scan of viewer.py found suspiciously few icon names"
    assert used <= set(NAMES), f"missing icons: {sorted(used - set(NAMES))}"


def test_unknown_icon_is_an_error() -> None:
    with pytest.raises(KeyError):
        icons.icon("no-such-icon")


@pytest.mark.parametrize("name", NAMES)
def test_markup_is_valid_and_font_free(name: str) -> None:
    body = icons._BODIES[name]
    assert "<text" not in body, "glyphs depend on installed fonts; draw the shape instead"
    svg = icons._TEMPLATE.format(body=body).format(c="#ffffff")
    assert QSvgRenderer(QByteArray(svg.encode())).isValid()


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 2.0, 3.0])
def test_pixmap_matches_requested_scale(name: str, dpr: float) -> None:
    pixmap = icons.icon(name).pixmap(QSize(20, 20), dpr)
    assert pixmap.devicePixelRatio() == dpr
    assert (pixmap.width(), pixmap.height()) == (round(20 * dpr), round(20 * dpr))


@pytest.mark.parametrize("name", NAMES)
def test_hidpi_rendering_is_the_whole_icon(name: str) -> None:
    """A 2x pixmap must be the same picture as the 1x one, not a magnified corner of it."""
    icon = icons.icon(name)
    low = _alpha(icon.pixmap(QSize(24, 24), 1.0).toImage())
    high = _halved(_alpha(icon.pixmap(QSize(24, 24), 2.0).toImage()))
    ink = sum(map(sum, low))
    assert ink > 0, "icon renders empty"
    difference = sum(
        abs(a - b) for row_a, row_b in zip(low, high, strict=True) for a, b in zip(row_a, row_b, strict=True)
    )
    assert difference / ink < 0.35, f"1x and 2x renderings differ by {difference / ink:.0%} of the ink"


@pytest.mark.parametrize("name", NAMES)
def test_paint_on_hidpi_device_stays_inside_its_rect(name: str) -> None:
    """The QToolButton / QMenu path: paint() into a rect on a 2x paint device."""
    image = QImage(96, 96, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(2.0)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    icons.icon(name).paint(painter, QRect(12, 12, 24, 24))  # device pixels 24..72
    painter.end()
    alpha = _alpha(image)
    inked = [(x, y) for y, row in enumerate(alpha) for x, a in enumerate(row) if a > 16]
    assert inked
    assert all(24 <= x < 72 and 24 <= y < 72 for x, y in inked)
    # ...and it fills that rect rather than a corner of it.
    assert max(x for x, _ in inked) - min(x for x, _ in inked) >= 24
    assert max(y for _, y in inked) - min(y for _, y in inked) >= 20


@pytest.mark.parametrize(
    ("mode", "state", "expected"),
    [
        (QIcon.Mode.Normal, QIcon.State.Off, "ICON_COLOR"),
        (QIcon.Mode.Active, QIcon.State.Off, "ICON_COLOR"),
        (QIcon.Mode.Normal, QIcon.State.On, "ICON_ACTIVE"),
        (QIcon.Mode.Selected, QIcon.State.Off, "ICON_ACTIVE"),
        (QIcon.Mode.Disabled, QIcon.State.Off, "ICON_DISABLED"),
        (QIcon.Mode.Disabled, QIcon.State.On, "ICON_DISABLED"),
    ],
)
def test_state_tint(mode: QIcon.Mode, state: QIcon.State, expected: str) -> None:
    image = icons.icon("save").pixmap(QSize(24, 24), 2.0, mode, state).toImage()
    solid = {
        QColor.fromRgba(image.pixel(x, y)).name().upper()
        for y in range(image.height())
        for x in range(image.width())
        if (image.pixel(x, y) >> 24) & 0xFF == 255
    }
    assert solid == {getattr(theme, expected).upper()}


def test_no_two_icons_look_the_same() -> None:
    """Different actions must not share a drawing (fit vs fullscreen, open vs folder…)."""
    seen: dict[bytes, str] = {}
    for name in NAMES:
        image = icons.icon(name).pixmap(QSize(16, 16), 1.0).toImage()
        key = bytes(a for row in _alpha(image) for a in row)
        assert key not in seen, f"{name!r} renders identically to {seen[key]!r}"
        seen[key] = name
