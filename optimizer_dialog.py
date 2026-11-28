"""Preview optimizer: immutable input snapshot and background encoding."""

import os
from PySide6.QtCore import Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)
from canvas import ImageView
from commands import CommandError
from jobs import start_job
from optimizer import Options, optimize, save_copy
from qt_image import pil_to_qpixmap


class OptimizerDialog(QDialog):
    def __init__(self, parent, image, source_path=""):
        super().__init__(parent)
        self.setWindowTitle("Optimize Image")
        self.resize(900, 650)
        self.source = image.copy()
        self.source_path = source_path
        self.result = None
        self.revision = 0
        self.busy = False
        self.format = QComboBox()
        self.format.addItems(["png", "jpeg", "webp"])
        self.format.setCurrentText("jpeg" if source_path.lower().endswith((".jpg", ".jpeg")) else "png")
        self.quality = QSpinBox(minimum=10, maximum=95, value=85)
        self.budget = QSpinBox(minimum=0, maximum=1000000, value=0, suffix=" KiB")
        self.budget.setSpecialValueText("No target")
        self.dimension = QSpinBox(minimum=0, maximum=32768, value=0, suffix=" px")
        self.dimension.setSpecialValueText("Keep dimensions")
        self.colors = QComboBox()
        for label, value in [
            ("Original colors (lossless)", 0),
            ("256 colors (lossy)", 256),
            ("128 colors (lossy)", 128),
            ("64 colors (lossy)", 64),
        ]:
            self.colors.addItem(label, value)
        self.progressive = QCheckBox("Progressive JPEG")
        self.progressive.setChecked(True)
        self.profile = QCheckBox("Preserve color profile")
        self.profile.setChecked(True)
        self.extra = QCheckBox("Extra lossless PNG compression (requires Oxipng)")
        self.preview_button = QPushButton("Update preview")
        self.save_button = QPushButton("Save optimized copy…")
        self.save_button.setEnabled(False)
        self.status = QLabel("Preview uses the edited image. EXIF/GPS is removed. JPEG transparency becomes white.")
        self.status.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Format", self.format)
        form.addRow("Quality", self.quality)
        form.addRow("Target file size", self.budget)
        form.addRow("Maximum edge", self.dimension)
        form.addRow("PNG colors", self.colors)
        form.addRow(self.progressive)
        form.addRow(self.profile)
        form.addRow(self.extra)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        views = QHBoxLayout()
        self.original_view = ImageView()
        self.output_view = ImageView()
        for title, view in [("Current image", self.original_view), ("Optimized preview", self.output_view)]:
            column = QVBoxLayout()
            column.addWidget(QLabel(title + " — Ctrl+wheel to zoom"))
            view.setMinimumHeight(200)
            view.set_background_style("checkerboard")
            column.addWidget(view)
            views.addLayout(column, 1)
        layout.addLayout(views, 1)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addWidget(self.preview_button)
        buttons.addWidget(self.save_button)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.original_view.set_pixmap(pil_to_qpixmap(self.source))
        for widget in (self.format, self.colors):
            widget.currentIndexChanged.connect(self.invalidate)
        for widget in (self.quality, self.budget, self.dimension):
            widget.valueChanged.connect(self.invalidate)
        for widget in (self.progressive, self.profile, self.extra):
            widget.toggled.connect(self.invalidate)
        self.preview_button.clicked.connect(self.preview)
        self.save_button.clicked.connect(self.save)
        self.invalidate()

    def invalidate(self, *_):
        self.revision += 1
        self.result = None
        self.save_button.setEnabled(False)
        self.output_view.set_pixmap(QPixmap())
        fmt = self.format.currentText()
        self.quality.setEnabled(fmt != "png")
        self.progressive.setEnabled(fmt == "jpeg")
        self.colors.setEnabled(fmt == "png")
        self.extra.setEnabled(fmt == "png")
        self.status.setText("Settings changed — update the preview before saving. EXIF/GPS is removed.")

    def preview(self):
        if self.busy:
            return
        self.busy = True
        self.preview_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.request_revision = self.revision
        options = Options(
            self.format.currentText(),
            self.quality.value(),
            self.budget.value(),
            self.dimension.value(),
            self.colors.currentData() if self.format.currentText() == "png" else 0,
            self.progressive.isChecked(),
            self.profile.isChecked(),
            self.extra.isChecked() and self.format.currentText() == "png",
        )
        self.output_format = options.format
        self.status.setText("Encoding preview…")
        self.job = start_job(lambda: optimize(self.source, options), self.ready, self.failed)

    @Slot(object)
    def ready(self, result):
        self.busy = False
        self.preview_button.setEnabled(True)
        if self.request_revision != self.revision:
            self.status.setText("Settings changed while encoding. Update preview again.")
            return
        self.result = result
        self.output_view.set_pixmap(pil_to_qpixmap(result.image))
        size = len(result.data)
        text = f"Output: {size / 1024:,.1f} KiB • {result.image.width} × {result.image.height}"
        if self.source_path and os.path.isfile(self.source_path):
            old = os.path.getsize(self.source_path)
            if old:
                text += f" • original file: {old / 1024:,.1f} KiB • {(1 - size / old) * 100:.1f}% smaller"
        if result.quality is not None:
            text += f" • quality {result.quality}"
        self.status.setText(text + "\n" + result.note + " The original stays unchanged.")
        self.save_button.setEnabled(True)

    @Slot(str)
    def failed(self, message):
        self.busy = False
        self.preview_button.setEnabled(True)
        self.status.setText(message)

    def save(self):
        if self.result is None:
            return
        stem = os.path.splitext(self.source_path)[0] if self.source_path else "Untitled"
        ext = "jpg" if self.output_format == "jpeg" else self.output_format
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save optimized copy",
            stem + ".optimized." + ext,
            f"Image (*.{ext})",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += "." + ext
        if os.path.splitext(path)[1].lower() not in (("." + ext, ".jpeg") if ext == "jpg" else ("." + ext,)):
            self.status.setText(f"Choose a .{ext} filename matching the preview.")
            return
        try:
            save_copy(self.result.data, path, self.source_path)
        except (OSError, CommandError) as error:
            self.status.setText(str(error))
        else:
            self.status.setText("Saved " + path)
