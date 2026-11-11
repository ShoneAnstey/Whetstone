"""Toolbar and menu icons: hand-authored line SVGs rendered at load time.

The SVGs live as string templates with a ``{c}`` stroke-color placeholder so
one drawing serves every state — normal, disabled, and checked/active get
their tint from the theme. Icons are rendered on demand at exactly the pixel
size Qt asks for (see ``_SvgIconEngine``), so they stay crisp at any display
scale factor. Keeping the markup inline (rather than .svg files) means
nothing new to bundle in the PyInstaller spec.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QIconEngine, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

import theme

# Drawing rules, so the set stays one family: 24x24 grid, geometry kept inside
# 2..22, outlines in the template's 2px round stroke, solid areas only via
# fill="{c}", and no <text> (glyphs depend on installed fonts). Every icon must
# stay legible at 16px and look different from every other one — both are
# checked in tests/test_icons.py.
_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{{c}}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
)

_BODIES = {
    # tools
    "pan": '<path d="M12 2v20M2 12h20M9 5l3-3 3 3M9 19l3 3 3-3M5 9l-3 3 3 3M19 9l3 3-3 3"/>',
    "crop": '<path d="M6 2v14a2 2 0 0 0 2 2h14M18 22V8a2 2 0 0 0-2-2H2"/>',
    "rect": '<rect x="3" y="3" width="18" height="18" rx="2"/>',
    "arrow": '<path d="M3 21L21 3M10 3h11v11"/>',
    "text": '<path d="M4 7V4h16v3M12 4v16M8 20h8"/>',
    "highlight": '<path d="M7 3h10v8l-3 4h-4l-3-4ZM10 15v3h4v-3M3 22h18"/>',
    "draw": '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="M15 5l4 4"/>',
    "blur": '<path d="M12 2C10 6 4 10 4 14a8 8 0 0 0 16 0C20 10 14 6 12 2Z"/>',
    "redact": '<path d="M3 5h14M3 19h12"/><rect x="3" y="10" width="18" height="4" rx="1" fill="{c}"/>',
    "pixelate": '<rect x="3" y="3" width="6" height="6" fill="{c}"/><rect x="15" y="3" width="6" height="6"/><rect x="3" y="15" width="6" height="6"/><rect x="15" y="15" width="6" height="6" fill="{c}"/>',
    # file
    "new": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M12 18v-6M9 15h6"/>',
    "open": '<path d="M3 20V4a1 1 0 0 1 1-1h5l3 3h6a1 1 0 0 1 1 1v4M3 20l4-9h15l-4 9Z"/>',
    "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>',
    "save-as": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M7 3v5h8M12 12v6M9 15h6"/>',
    "export": '<path d="M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4M12 15V3M7 8l5-5 5 5"/>',
    "trash": '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/>',
    "folder": '<path d="M3 18V6a2 2 0 0 1 2-2h4l3 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    # edit
    "undo": '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>',
    "redo": '<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6 2.3l3 2.7"/>',
    "copy": '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    "paste": '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect width="8" height="4" x="8" y="2" rx="1" ry="1"/>',
    "rotate-cw": '<path d="M21 12a9 9 0 1 1-9-9c2.5 0 4.9 1 6.7 2.8L21 8"/><path d="M21 3v5h-5"/>',
    "rotate-ccw": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.7 2.8L3 8"/><path d="M3 3v5h5"/>',
    "flip-h": '<path d="M12 2v20M8 7L3 12l5 5M16 7l5 5-5 5"/>',
    "flip-v": '<path d="M2 12h20M7 8l5-5 5 5M7 16l5 5 5-5"/>',
    "resize": '<rect x="3" y="11" width="10" height="10" rx="1.5"/><path d="M3 7V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-2"/><path d="M13 5h6v6M19 5l-5 5"/>',
    # view
    "zoom-in": '<circle cx="11" cy="11" r="8"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>',
    "zoom-out": '<circle cx="11" cy="11" r="8"/><path d="M21 21l-4.3-4.3M8 11h6"/>',
    "zoom-fit": '<path d="M5 3H2v18h3M19 3h3v18h-3"/><rect x="6" y="7" width="12" height="10" rx="1"/>',
    "zoom-actual": '<path d="M3 8l3-3v14M3 19h6M15 8l3-3v14M15 19h6"/><circle cx="12" cy="9" r="1" fill="{c}" stroke-width="0"/><circle cx="12" cy="15" r="1" fill="{c}" stroke-width="0"/>',
    "fullscreen": '<path d="M8 3H3v5M16 3h5v5M3 16v5h5M16 21h5v-5"/>',
    "compare": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M12 5H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h7Z" fill="{c}"/><path d="M12 2v20"/>',
    # adjust
    "wand": '<path d="M15 4V2M15 16v-2M8 9h2M20 9h2M17.8 11.8l1.4 1.4M17.8 6.2l1.4-1.4M3 21l9-9M12.2 6.2l1.4 1.4"/>',
    "sliders": '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/>',
    "white-balance": '<path d="M12 13.5V5a2 2 0 0 0-4 0v8.5a4 4 0 1 0 4 0ZM17 5h4M17 10h3M18 15h3"/>',
    "contrast": '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18Z" fill="{c}"/>',
    "grayscale": '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 0 0 18Z" fill="{c}"/><path d="M12 8h8M12 12h9M12 16h8"/>',
    "invert": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M21 5v14a2 2 0 0 1-2 2H5Z" fill="{c}"/>',
    # panels / misc
    "info": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    "history": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    "image": '<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/>',
    "sparkle": '<path d="M10 4l2.5 6.5L18 13l-5.5 2.5L10 22l-2.5-6.5L2 13l5.5-2.5ZM19 2v6M16 5h6"/>',
    "check": '<path d="M20 6L9 17l-5-5"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
}


def _color_for(mode: QIcon.Mode, state: QIcon.State) -> str:
    """Theme tint for an icon state: disabled is dimmed, checked/selected use the accent."""
    if mode == QIcon.Mode.Disabled:
        return theme.ICON_DISABLED
    if state == QIcon.State.On or mode == QIcon.Mode.Selected:
        return theme.ICON_ACTIVE
    return theme.ICON_COLOR


@lru_cache(maxsize=1024)
def _render(name: str, color: str, width: int, height: int) -> QPixmap:
    """The icon drawn to fill a ``width`` x ``height`` *device-pixel* pixmap."""
    svg = _TEMPLATE.format(body=_BODIES[name]).format(c=color)
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    pixmap = QPixmap(max(1, width), max(1, height))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Always pass the target rect. render(painter) alone sizes itself from the
    # painter's viewport, which on a HiDPI pixmap is in device pixels while
    # drawing is in logical ones — the icon comes out scaled up by the pixel
    # ratio and only its top-left corner lands on the pixmap.
    edge = min(pixmap.width(), pixmap.height())
    renderer.render(painter, QRectF((pixmap.width() - edge) / 2, (pixmap.height() - edge) / 2, edge, edge))
    painter.end()
    return pixmap


class _SvgIconEngine(QIconEngine):
    """Draws an icon on demand at exactly the pixel size Qt asks for.

    A fixed set of pre-rendered pixmaps is only sharp at the scale factors
    someone thought to include; rendering per request stays crisp at 100%,
    125%, 150%, 200%… and on mixed-DPI multi-monitor setups alike. Results
    are cached per (icon, colour, pixel size), so each is drawn once.
    """

    def __init__(self, name: str) -> None:
        super().__init__()
        self._name = name

    def clone(self) -> QIconEngine:
        return _SvgIconEngine(self._name)

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State, scale: float) -> QPixmap:
        # `size` is in logical pixels (Qt >= 6.8); render size x scale device pixels.
        width, height = round(size.width() * scale), round(size.height() * scale)
        pixmap = QPixmap(_render(self._name, _color_for(mode, state), width, height))
        pixmap.setDevicePixelRatio(scale)
        return pixmap

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        device = painter.device()
        dpr = device.devicePixelRatioF() if device is not None else 1.0
        pixmap = _render(self._name, _color_for(mode, state), round(rect.width() * dpr), round(rect.height() * dpr))
        painter.drawPixmap(rect, pixmap)


@lru_cache(maxsize=None)
def icon(name: str) -> QIcon:
    """A theme-tinted QIcon; checked/selected states render in the accent color."""
    if name not in _BODIES:
        raise KeyError(f"unknown icon {name!r}")
    return QIcon(_SvgIconEngine(name))


def swatch(color: QColor, size: int = 18) -> QIcon:
    """A filled rounded-square color swatch (color pickers, recent colors)."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2.0)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(color)
    painter.setPen(QPen(QColor(theme.BORDER_LIGHT), 1))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
    painter.end()
    return QIcon(pixmap)
