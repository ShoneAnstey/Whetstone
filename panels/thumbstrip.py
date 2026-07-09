"""Folder thumbnail strip: a bottom-docked filmstrip of the current folder.

Thumbnails decode on the global thread pool at reduced size (QImageReader
scales during decode, so large photos stay cheap). A generation counter drops
results that arrive after the folder has changed — workers are never
cancelled mid-decode, their output is just ignored.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget

import icons

_THUMB_EDGE = 88  # logical icon size in the strip
_DECODE_EDGE = 176  # decode at 2x for HiDPI
_MAX_FILES = 500


class GenerationGate:
    """Tracks which load generation is current; stale results are dropped."""

    def __init__(self) -> None:
        self._generation = 0

    def bump(self) -> int:
        self._generation += 1
        return self._generation

    def is_live(self, generation: int) -> bool:
        return generation == self._generation


class _ThumbSignals(QObject):
    loaded = Signal(int, str, QImage)  # generation, path, image


class _ThumbJob(QRunnable):
    def __init__(self, path: str, generation: int, gate: GenerationGate, signals: _ThumbSignals) -> None:
        super().__init__()
        self._path = path
        self._generation = generation
        self._gate = gate
        self._signals = signals

    def run(self) -> None:
        if not self._gate.is_live(self._generation):
            return
        reader = QImageReader(self._path)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(_DECODE_EDGE, _DECODE_EDGE, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        if not image.isNull() and self._gate.is_live(self._generation):
            self._signals.loaded.emit(self._generation, self._path, image)


class ThumbStripPanel(QWidget):
    activated = Signal(str)  # path the user clicked

    def __init__(self) -> None:
        super().__init__()
        self._gate = GenerationGate()
        self._signals = _ThumbSignals()
        self._signals.loaded.connect(self._thumb_loaded)
        self._pool = QThreadPool.globalInstance()
        self._paths: tuple[str, ...] = ()
        self._rows: dict[str, int] = {}

        self._list = QListWidget()
        self._list.setViewMode(QListWidget.ViewMode.IconMode)
        self._list.setFlow(QListWidget.Flow.LeftToRight)
        self._list.setWrapping(False)
        self._list.setIconSize(QSize(_THUMB_EDGE, _THUMB_EDGE))
        self._list.setUniformItemSizes(True)
        self._list.setMovement(QListWidget.Movement.Static)
        self._list.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._list.setFixedHeight(118)
        self._list.itemClicked.connect(self._clicked)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._list)

    def set_folder(self, paths: list[str], current: str) -> None:
        """Rebuild for a new path list, or just move the highlight if unchanged."""
        capped = tuple(paths[:_MAX_FILES])
        if capped == self._paths:
            self._highlight(current)
            return
        self._paths = capped
        generation = self._gate.bump()
        self._list.blockSignals(True)
        self._list.clear()
        self._rows = {}
        placeholder = icons.icon("image")
        for row, path in enumerate(capped):
            item = QListWidgetItem(placeholder, os.path.basename(path))
            item.setToolTip(path)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self._list.addItem(item)
            self._rows[path] = row
        self._list.blockSignals(False)
        self._highlight(current)
        for path in capped:
            self._pool.start(_ThumbJob(path, generation, self._gate, self._signals))

    def _highlight(self, current: str) -> None:
        row = self._rows.get(current, -1)
        self._list.blockSignals(True)
        self._list.setCurrentRow(row)
        self._list.blockSignals(False)
        if row >= 0:
            item = self._list.item(row)
            if item is not None:
                self._list.scrollToItem(item)

    def _thumb_loaded(self, generation: int, path: str, image: QImage) -> None:
        if not self._gate.is_live(generation):
            return
        row = self._rows.get(path)
        if row is None:
            return
        item = self._list.item(row)
        if item is not None:
            item.setIcon(QIcon(QPixmap.fromImage(image)))

    def _clicked(self, item) -> None:
        path = item.toolTip()
        if path:
            self.activated.emit(path)
