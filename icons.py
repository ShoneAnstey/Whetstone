"""Toolbar and menu icons: hand-authored line SVGs rendered at load time.

The SVGs live as string templates with a ``{c}`` stroke-color placeholder so
one drawing serves every state — normal, disabled, and checked/active get
their tint from the theme. Everything is rendered at 1x and 2x device pixel
ratio, which is all Qt needs to stay crisp on HiDPI screens. Keeping the
markup inline (rather than .svg files) means nothing new to bundle in the
PyInstaller spec.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

import theme

_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{{c}}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
)

_BODIES = {
    # tools
    "pan": '<path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/>',
    "crop": '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>',
    "rect": '<rect x="4" y="6" width="16" height="12" rx="1"/>',
    "arrow": '<path d="M5 19L19 5"/><path d="M9 5h10v10"/>',
    "text": '<path d="M5 5h14M12 5v14M9 19h6"/>',
    "highlight": '<path d="M15 3l6 6-9 9H6v-6l9-9z"/><path d="M3 21h8"/>',
    "draw": '<path d="M17 3a2.83 2.83 0 0 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/>',
    "blur": '<path d="M12 2s7 7.6 7 12a7 7 0 0 1-14 0c0-4.4 7-12 7-12z"/>',
    "redact": (
        '<path d="M3 3l18 18"/>'
        '<path d="M10.5 5.2A10 10 0 0 1 12 5c7 0 10 7 10 7a17.4 17.4 0 0 1-3.2 4.2"/>'
        '<path d="M6.6 6.6A16.8 16.8 0 0 0 2 12s3 7 10 7a9.9 9.9 0 0 0 4.4-1"/>'
        '<path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>'
    ),
    "pixelate": (
        '<rect x="4" y="4" width="6" height="6"/><rect x="14" y="4" width="6" height="6"/>'
        '<rect x="4" y="14" width="6" height="6"/><rect x="14" y="14" width="6" height="6"/>'
    ),
    # file
    "new": (
        '<path d="M14 2H7a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7l-5-5z"/>'
        '<path d="M14 2v5h5M12 11v6M9 14h6"/>'
    ),
    "open": '<path d="M2 8V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2v2"/><path d="M2 8h20l-2 11H4L2 8z"/>',
    "save": (
        '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>'
    ),
    "save-as": (
        '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M7 3v5h8M12 12v6M9 15h6"/>'
    ),
    "export": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M12 3v12M7 8l5-5 5 5"/>',
    "trash": '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/><path d="M10 11v6M14 11v6"/>',
    "folder": '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    # edit
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H9a5 5 0 0 0 0 10h3"/>',
    "copy": (
        '<rect x="9" y="9" width="12" height="12" rx="2"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'
    ),
    "paste": (
        '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>'
        '<rect x="8" y="2" width="8" height="4" rx="1"/>'
    ),
    "rotate-cw": '<path d="M23 4v6h-6"/><path d="M20.5 15a9 9 0 1 1-2-9.4L23 10"/>',
    "rotate-ccw": '<path d="M1 4v6h6"/><path d="M3.5 15a9 9 0 1 0 2-9.4L1 10"/>',
    "flip-h": '<path d="M12 2v20"/><path d="M8 7L3 12l5 5M16 7l5 5-5 5"/>',
    "flip-v": '<path d="M2 12h20"/><path d="M7 8l5-5 5 5M7 16l5 5 5-5"/>',
    "resize": '<path d="M21 3l-7 7M21 3h-6M21 3v6"/><path d="M3 21l7-7M3 21h6M3 21v-6"/>',
    # view
    "zoom-in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>',
    "zoom-out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6"/>',
    "zoom-fit": (
        '<path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M8 21H5a2 2 0 0 1-2-2v-3'
        'M16 21h3a2 2 0 0 0 2-2v-3"/><rect x="9" y="9" width="6" height="6"/>'
    ),
    "zoom-actual": (
        '<path d="M7 8v8M7 8L5 9.5M17 8v8M17 8l-2 1.5"/>'
        '<circle cx="12" cy="10" r="0.6"/><circle cx="12" cy="14" r="0.6"/>'
    ),
    "fullscreen": '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
    "compare": '<circle cx="12" cy="12" r="9"/><path d="M12 3v18M12 7h5M12 12h9M12 17h5"/>',
    # adjust
    "wand": (
        '<path d="M14 7L3 18l3 3L17 10l-3-3z"/>'
        '<path d="M15 4V2M15 10V8M11 6H9M21 6h-2M18.5 2.5l-1.4 1.4M18.5 9.5l-1.4-1.4"/>'
    ),
    "sliders": (
        '<path d="M4 6h16M4 12h16M4 18h16"/>'
        '<circle cx="9" cy="6" r="2.2"/><circle cx="15" cy="12" r="2.2"/><circle cx="7" cy="18" r="2.2"/>'
    ),
    "sun": (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'
    ),
    "contrast": '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18V3z" fill="{c}"/>',
    "invert": (
        '<rect x="4" y="4" width="16" height="16" rx="2"/>'
        '<path d="M12 4h6a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-6V4z" fill="{c}"/>'
    ),
    # panels / misc
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><circle cx="12" cy="7.5" r="0.6"/>',
    "history": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.5"/><path d="M21 16l-5-5-9 9"/>',
    "sparkle": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/>',
    "check": '<path d="M4 12l6 6L20 6"/>',
}

_SIZES = (16, 20, 24, 32)
_DPRS = (1.0, 2.0)


def _render(svg: str, color: str, size: int, dpr: float) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg.format(c=color).encode()))
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    return pixmap


@lru_cache(maxsize=None)
def icon(name: str) -> QIcon:
    """A theme-tinted QIcon; checked/selected states render in the accent color."""
    svg = _TEMPLATE.format(body=_BODIES[name])
    result = QIcon()
    for size in _SIZES:
        for dpr in _DPRS:
            normal = _render(svg, theme.ICON_COLOR, size, dpr)
            active = _render(svg, theme.ICON_ACTIVE, size, dpr)
            disabled = _render(svg, theme.ICON_DISABLED, size, dpr)
            result.addPixmap(normal, QIcon.Mode.Normal, QIcon.State.Off)
            result.addPixmap(active, QIcon.Mode.Normal, QIcon.State.On)
            result.addPixmap(active, QIcon.Mode.Active, QIcon.State.On)
            result.addPixmap(active, QIcon.Mode.Selected, QIcon.State.Off)
            result.addPixmap(active, QIcon.Mode.Selected, QIcon.State.On)
            result.addPixmap(disabled, QIcon.Mode.Disabled, QIcon.State.Off)
            result.addPixmap(disabled, QIcon.Mode.Disabled, QIcon.State.On)
    return result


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
