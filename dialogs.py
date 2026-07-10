"""Modal dialogs that build commands: resize image/canvas and export.

Each dialog's ``command()`` returns a schema-valid command dict (or None if
the user cancelled); the caller pushes it through the CommandBus like any
other entry point.
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)

ANCHORS = ["top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right"]


class NewImageDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("New image")
        self.width_spin = QSpinBox(minimum=1, maximum=32768, value=1280)
        self.height_spin = QSpinBox(minimum=1, maximum=32768, value=720)
        self.background = QComboBox()
        self.background.addItems(["white", "transparent", "black"])

        form = QFormLayout(self)
        form.addRow("Width (px)", self.width_spin)
        form.addRow("Height (px)", self.height_spin)
        form.addRow("Background", self.background)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def command(self) -> dict | None:
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        background = {"white": "#FFFFFF", "transparent": "transparent", "black": "#000000"}[
            self.background.currentText()
        ]
        return {
            "op": "new_image",
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
            "background": background,
        }


class ResizeImageDialog(QDialog):
    def __init__(self, parent, width: int, height: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("Resize image")
        self._aspect = width / height
        self._syncing = False

        self.width_spin = QSpinBox(minimum=1, maximum=32768, value=width)
        self.height_spin = QSpinBox(minimum=1, maximum=32768, value=height)
        self.keep_aspect = QCheckBox("Keep aspect ratio")
        self.keep_aspect.setChecked(True)
        self.width_spin.valueChanged.connect(lambda v: self._sync(from_width=True))
        self.height_spin.valueChanged.connect(lambda v: self._sync(from_width=False))

        form = QFormLayout(self)
        form.addRow("Width (px)", self.width_spin)
        form.addRow("Height (px)", self.height_spin)
        form.addRow(self.keep_aspect)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _sync(self, from_width: bool) -> None:
        if self._syncing or not self.keep_aspect.isChecked():
            return
        self._syncing = True
        if from_width:
            self.height_spin.setValue(max(1, round(self.width_spin.value() / self._aspect)))
        else:
            self.width_spin.setValue(max(1, round(self.height_spin.value() * self._aspect)))
        self._syncing = False

    def command(self) -> dict | None:
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        return {
            "op": "resize_image",
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
            "keep_aspect": False,  # the dialog already resolved the aspect
        }


class ResizeCanvasDialog(QDialog):
    def __init__(self, parent, width: int, height: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("Resize canvas")
        self.width_spin = QSpinBox(minimum=1, maximum=32768, value=width)
        self.height_spin = QSpinBox(minimum=1, maximum=32768, value=height)
        self.anchor = QComboBox()
        self.anchor.addItems(ANCHORS)
        self.anchor.setCurrentText("center")
        self.background = QComboBox()
        self.background.addItems(["transparent", "white", "black"])

        form = QFormLayout(self)
        form.addRow("Width (px)", self.width_spin)
        form.addRow("Height (px)", self.height_spin)
        form.addRow("Anchor", self.anchor)
        form.addRow("Background", self.background)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def command(self) -> dict | None:
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        background = {"transparent": "transparent", "white": "#FFFFFF", "black": "#000000"}[
            self.background.currentText()
        ]
        return {
            "op": "resize_canvas",
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
            "anchor": self.anchor.currentText(),
            "background": background,
        }


class AdjustDialog(QDialog):
    """Brightness / contrast / saturation / sharpness, PSP 'Adjust' style.

    Sliders map 25–300 to enhancement factors 0.25–3.0 (100 = unchanged).
    """

    _CHANNELS = (
        ("brightness", "Brightness"),
        ("contrast", "Contrast"),
        ("saturation", "Saturation"),
        ("sharpness", "Sharpness"),
    )

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("Adjust colors")
        self.setMinimumWidth(380)
        self._sliders: dict[str, QSlider] = {}

        form = QFormLayout(self)
        for key, label in self._CHANNELS:
            slider = QSlider(Qt.Orientation.Horizontal, minimum=25, maximum=300, value=100)
            slider.setTickInterval(25)
            value_label = QLabel("1.00")
            value_label.setMinimumWidth(36)
            slider.valueChanged.connect(lambda v, target=value_label: target.setText(f"{v / 100:.2f}"))
            row = QHBoxLayout()
            row.addWidget(slider)
            row.addWidget(value_label)
            form.addRow(label, row)
            self._sliders[key] = slider

        reset = QPushButton("Reset")
        reset.clicked.connect(self._reset)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _reset(self) -> None:
        for slider in self._sliders.values():
            slider.setValue(100)

    def command(self) -> dict | None:
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        command: dict = {"op": "adjust"}
        for key, slider in self._sliders.items():
            if slider.value() != 100:
                command[key] = slider.value() / 100
        return command if len(command) > 1 else None


class ExportDialog(QDialog):
    def __init__(self, parent, suggested_path: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.setMinimumWidth(460)

        self.path_edit = QLineEdit(suggested_path)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit)
        path_row.addWidget(browse)

        self.format_combo = QComboBox()
        self.format_combo.addItems(["webp", "png", "jpeg"])
        self.format_combo.currentTextChanged.connect(self._format_changed)

        self.quality_slider = QSlider(Qt.Orientation.Horizontal, minimum=1, maximum=100, value=85)
        self.quality_label = QLabel("85")
        self.quality_slider.valueChanged.connect(lambda v: self.quality_label.setText(str(v)))
        quality_row = QHBoxLayout()
        quality_row.addWidget(self.quality_slider)
        quality_row.addWidget(self.quality_label)

        self.max_kb_check = QCheckBox("Compress under")
        self.max_kb_spin = QSpinBox(minimum=1, maximum=100000, value=500, suffix=" KB")
        self.max_kb_spin.setEnabled(False)
        self.max_kb_check.toggled.connect(self.max_kb_spin.setEnabled)
        kb_row = QHBoxLayout()
        kb_row.addWidget(self.max_kb_check)
        kb_row.addWidget(self.max_kb_spin)
        kb_row.addStretch()

        form = QFormLayout()
        form.addRow("File", path_row)
        form.addRow("Format", self.format_combo)
        form.addRow("Quality", quality_row)
        form.addRow(kb_row)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        ext = os.path.splitext(suggested_path)[1].lower().lstrip(".")
        self.format_combo.setCurrentText(
            {"jpg": "jpeg"}.get(ext, ext) if ext in ("png", "jpg", "jpeg", "webp") else "webp"
        )

    def _format_changed(self, format: str) -> None:
        self.quality_slider.setEnabled(format != "png")
        stem = os.path.splitext(self.path_edit.text())[0]
        ext = {"jpeg": "jpg"}.get(format, format)
        self.path_edit.setText(f"{stem}.{ext}")

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export to", self.path_edit.text(), "Images (*.png *.jpg *.webp)")
        if path:
            self.path_edit.setText(path)

    def command(self) -> dict | None:
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        command: dict = {
            "op": "export",
            "path": self.path_edit.text(),
            "format": self.format_combo.currentText(),
        }
        if self.format_combo.currentText() != "png":
            command["quality"] = self.quality_slider.value()
        if self.max_kb_check.isChecked():
            command["max_kb"] = self.max_kb_spin.value()
        return command
