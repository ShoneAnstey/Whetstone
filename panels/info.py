"""File/image metadata panel (name, size, dimensions, EXIF)."""

from __future__ import annotations

import os
from datetime import datetime

from PIL import ExifTags
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QLabel, QWidget

EXIF_FIELDS = (
    "Make",
    "Model",
    "DateTime",
    "DateTimeOriginal",
    "ExposureTime",
    "FNumber",
    "ISOSpeedRatings",
    "FocalLength",
)


def human_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


class InfoPanel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._form = QFormLayout(self)
        self._form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

    def update_for(self, tab) -> None:
        while self._form.rowCount():
            self._form.removeRow(0)
        if tab is None:
            return

        def row(label: str, value: str) -> None:
            value_label = QLabel(value)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._form.addRow(f"{label}:", value_label)

        if tab.path:
            row("Name", os.path.basename(tab.path))
            row("Folder", os.path.dirname(tab.path))
            try:
                stat = os.stat(tab.path)
                row("Size", human_size(stat.st_size))
                row("Modified", datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"))
            except OSError:
                pass
        if tab.doc is not None:
            row("Dimensions", f"{tab.doc.image.width} x {tab.doc.image.height}")
            row("Mode", tab.doc.image.mode)
            row("Edits", str(len(tab.doc.ops)))
            exif = tab.doc.original.getexif()
            merged = dict(exif)
            try:
                merged.update(exif.get_ifd(0x8769))
            except KeyError:
                pass
            for tag_id, value in merged.items():
                name = ExifTags.TAGS.get(tag_id, "")
                if name in EXIF_FIELDS:
                    row(name, str(value)[:60])
