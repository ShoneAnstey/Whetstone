"""Optional image AI dock: explicit attachment, reviewed edits, separate generated tabs.

When first shown, the panel looks for Ollama and ComfyUI and picks a model, so
the usual case needs no settings. Addresses and the rest sit under "advanced".
"""

import json
import threading
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
import ai
import local_ai
from jobs import start_job


class AIToolsPanel(QWidget):
    plan_requested = Signal(object, object)
    image_requested = Signal(object)

    def __init__(self, snapshot, validate):
        super().__init__()
        self.snapshot = snapshot
        self.validate = validate
        self.settings = QSettings("XPC", "Whetstone")
        self.busy = False
        self.result = None
        self.token = None
        self.template = None
        self.cancel = threading.Event()
        self.found = None
        self.probing = False
        self.checked_once = False
        self.server_status = QLabel("AI servers are checked when this panel opens.")
        self.server_status.setWordWrap(True)
        self.recheck = QPushButton("Check again")
        self.recheck.setToolTip("Look for Ollama and ComfyUI again. Sends no prompt and no image.")
        self.advanced = QCheckBox("Show advanced settings (addresses, backend, workflow)")
        self.advanced.setChecked(self.settings.value("local_ai/advanced", False, type=bool))
        self.mode = QComboBox()
        self.mode.addItems(["Ask about image / read text", "Suggest photo fixes", "Generate image", "Restyle image"])
        self.backend = QComboBox()
        self.backend.addItem("Ollama", "ollama")
        self.backend.addItem("OpenAI-compatible (vLLM)", "openai")
        self.backend.setCurrentIndex(int(self.settings.value("local_ai/backend", 0)))
        self.url = QLineEdit()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(["qwen3-vl:2b-instruct", "qwen3-vl:4b-instruct"])
        self.refresh = QPushButton("List installed models")
        self.cpu = QCheckBox("CPU only (Ollama)")
        self.cpu.setChecked(self.settings.value("local_ai/cpu", False, type=bool))
        self.comfy_url = QLineEdit(self.settings.value("local_ai/comfy_url", "http://127.0.0.1:8188"))
        self.checkpoint = QLineEdit(self.settings.value("local_ai/checkpoint", "sd_xl_turbo_1.0_fp16.safetensors"))
        self.workflow = QPushButton("Import ComfyUI API workflow…")
        self.clear_workflow = QPushButton("Use basic SDXL Turbo")
        self.workflow_label = QLabel("Basic SDXL Turbo; checkpoint must already be installed.")
        self.workflow_label.setWordWrap(True)
        self.attach = QCheckBox("Send current image to the displayed server")
        self.disclosure = QLabel()
        self.disclosure.setWordWrap(True)
        self.prompt = QPlainTextEdit()
        self.prompt.setPlaceholderText("Describe your request…")
        self.prompt.setMaximumHeight(90)
        self.prompt.setMinimumHeight(64)
        self.run_button = QPushButton("Run")
        self.stop_button = QPushButton("Stop waiting")
        self.stop_button.setEnabled(False)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMinimumHeight(110)
        self.apply_button = QPushButton("Apply proposed photo fixes")
        self.open_button = QPushButton("Open generated image in new tab")
        self.apply_button.setEnabled(False)
        self.open_button.setEnabled(False)
        self.status = QLabel("No model is downloaded or started until you run a request.")
        self.status.setWordWrap(True)

        self.form_widget = QWidget()
        form = QFormLayout(self.form_widget)
        self.form = form
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow("Task", self.mode)
        form.addRow("Vision model", self.model)
        form.addRow(self.attach)
        form.addRow(self.disclosure)
        form.addRow(self.advanced)
        form.addRow("Assistant backend", self.backend)
        form.addRow("Assistant URL", self.url)
        form.addRow(self.refresh)
        form.addRow(self.cpu)
        form.addRow("ComfyUI URL", self.comfy_url)
        form.addRow("Basic checkpoint", self.checkpoint)
        form.addRow(self.workflow)
        form.addRow(self.clear_workflow)
        form.addRow(self.workflow_label)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.scroll = scroll
        self.setMinimumWidth(360)
        scroll.setWidget(self.form_widget)
        layout = QVBoxLayout(self)
        found_row = QHBoxLayout()
        found_row.addWidget(self.server_status, 1)
        found_row.addWidget(self.recheck)
        layout.addLayout(found_row)
        layout.addWidget(scroll, 2)
        layout.addWidget(self.prompt)
        buttons = QHBoxLayout()
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.stop_button)
        layout.addLayout(buttons)
        layout.addWidget(self.status)
        layout.addWidget(self.output, 1)
        layout.addWidget(self.apply_button)
        layout.addWidget(self.open_button)

        self.backend.currentIndexChanged.connect(self.backend_changed)
        self.mode.currentIndexChanged.connect(self.configuration_changed)
        self.url.textChanged.connect(self.configuration_changed)
        self.comfy_url.textChanged.connect(self.configuration_changed)
        self.model.currentTextChanged.connect(self.configuration_changed)
        self.workflow.clicked.connect(self.import_workflow)
        self.clear_workflow.clicked.connect(self.reset_workflow)
        self.refresh.clicked.connect(self.list_models)
        self.recheck.clicked.connect(self.check_servers)
        self.advanced.toggled.connect(self.advanced_toggled)
        self.run_button.clicked.connect(self.run)
        self.stop_button.clicked.connect(self.stop)
        self.apply_button.clicked.connect(self.apply)
        self.open_button.clicked.connect(self.open_result)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.backend_changed()

    def backend_changed(self, *_):
        backend = self.backend.currentData()
        default = "http://127.0.0.1:11434" if backend == "ollama" else "http://127.0.0.1:8000/v1"
        self.url.setText(self.settings.value(f"local_ai/{backend}/url", default))
        self.model.setCurrentText(
            self.settings.value(f"local_ai/{backend}/model", "qwen3-vl:2b-instruct" if backend == "ollama" else "")
        )
        self.configuration_changed()

    def configuration_changed(self, *_):
        self.attach.setChecked(False)
        self.update_rows()
        self.update_server_status()

    def advanced_toggled(self, shown):
        self.settings.setValue("local_ai/advanced", shown)
        self.update_rows()

    def update_rows(self):
        """Show the rows for the chosen task; addresses and the like only under advanced."""
        generation = self.mode.currentIndex() >= 2
        advanced = self.advanced.isChecked()
        self.form.setRowVisible(self.model, not generation)
        for widget in (self.backend, self.url, self.refresh, self.cpu):
            self.form.setRowVisible(widget, advanced and not generation)
        self.cpu.setEnabled(not generation and self.backend.currentData() == "ollama")
        for widget in (self.comfy_url, self.checkpoint, self.workflow, self.clear_workflow, self.workflow_label):
            self.form.setRowVisible(widget, advanced and generation)
        self.checkpoint.setEnabled(generation and self.template is None)
        self.attach.setEnabled(self.mode.currentIndex() != 2)
        if generation:
            self.disclosure.setText(
                "ComfyUI runs on the configured computer. Restyle sends a metadata-free "
                "copy up to 2048 px; the server may retain inputs and outputs. "
                "Basic restyle changes the whole image. Precise edits need a suitable custom workflow."
            )
        else:
            self.disclosure.setText(
                "Only the prompt is sent unless you tick the box above. Then a copy of the "
                "image, up to 1024 px with metadata removed, goes to the server too."
            )
        # Folded, the settings take only the room they need and the answer gets the rest.
        self.fit_settings()

    def fit_settings(self):
        always_off, as_needed = Qt.ScrollBarPolicy.ScrollBarAlwaysOff, Qt.ScrollBarPolicy.ScrollBarAsNeeded
        if self.advanced.isChecked():
            self.scroll.setVerticalScrollBarPolicy(as_needed)
            self.scroll.setMinimumHeight(280)
            self.scroll.setMaximumHeight(16777215)
            return
        # Folded, the few rows are shown whole, with no scroll bar. Wrapped
        # labels make their height depend on the width.
        self.scroll.setVerticalScrollBarPolicy(always_off)
        frame = 2 * self.scroll.frameWidth()
        height = self.form.totalHeightForWidth(max(self.scroll.width() - frame, 300)) + frame + 2
        self.scroll.setFixedHeight(height)

    def resizeEvent(self, event):  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.fit_settings()

    # ---- finding the servers ---------------------------------------------------

    def showEvent(self, event):  # noqa: N802 - Qt's name
        super().showEvent(event)
        if not self.checked_once:
            self.checked_once = True
            self.check_servers()

    def check_servers(self):
        if self.probing:
            return
        self.probing = True
        self.recheck.setEnabled(False)
        self.server_status.setText("Looking for AI servers…")
        url, backend, comfy = self.url.text(), self.backend.currentData(), self.comfy_url.text()
        self.probe_job = start_job(
            lambda: local_ai.discover(url, backend, comfy), self.discovered, self.discover_failed
        )

    @Slot(object)
    def discovered(self, found):
        self.probing = False
        self.recheck.setEnabled(True)
        self.found = found
        assistant = found["assistant"]
        if assistant and not self.busy:
            if assistant["url"] != self.url.text().strip().rstrip("/"):
                # Another address on this PC answered; discover() never swaps a remote one.
                self.backend.setCurrentIndex(self.backend.findData(assistant["backend"]))
                self.url.setText(assistant["url"])
            before = self.model.currentText()
            chosen = local_ai.pick_vision_model(assistant["models"], before)
            with QSignalBlocker(self.model):
                self.model.clear()
                self.model.addItems(assistant["models"])
                self.model.setCurrentText(chosen or before)
            if (chosen or before) != before:
                self.configuration_changed()
        self.update_server_status()

    @Slot(str)
    def discover_failed(self, message):
        self.probing = False
        self.recheck.setEnabled(True)
        self.server_status.setText(message)

    def update_server_status(self):
        if self.found is None or self.probing:
            return
        generation = self.mode.currentIndex() >= 2
        if generation:
            where = urllib.parse.urlsplit(self.found["comfy_url"]).netloc
            if self.found["comfy"] and self.found["comfy_url"] == self.comfy_url.text().strip().rstrip("/"):
                text = f"Ready: ComfyUI at {where}."
            else:
                text = (
                    f"ComfyUI did not answer at {where}. Pictures need it; the other tasks do not. "
                    "Start ComfyUI, then press Check again."
                )
        else:
            assistant = self.found["assistant"]
            if assistant and assistant["url"] == self.url.text().strip().rstrip("/"):
                name = "Ollama" if assistant["backend"] == "ollama" else "Server"
                where = urllib.parse.urlsplit(assistant["url"]).netloc
                count = len(assistant["models"])
                if count:
                    text = f"Ready: {name} at {where}, {count} model{'s' if count != 1 else ''} installed."
                else:
                    text = (
                        f"{name} at {where} is running but has no models. "
                        "Install one, for example: ollama pull qwen3-vl:2b-instruct"
                    )
            elif assistant:
                text = "The address changed. Press Check again."
            else:
                text = (
                    "No AI server answered (tried " + ", ".join(self.found["tried"]) + "). "
                    "Start Ollama, then press Check again, or enter another address under advanced settings."
                )
        self.server_status.setText(text)

    def import_workflow(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import trusted ComfyUI API workflow", "", "JSON (*.json)")
        if not path:
            return
        try:
            if Path(path).stat().st_size > 2_000_000:
                raise ValueError("Workflow exceeds 2 MB.")
            template = json.loads(Path(path).read_text(encoding="utf-8"))
            local_ai.prepare_workflow(template, "test", "input.png" if self.mode.currentIndex() == 3 else None)
        except (OSError, ValueError, ai.AIError) as error:
            self.status.setText(str(error))
            return
        self.template = template
        self.workflow_label.setText(Path(path).name + " — uses {{prompt}} and, for restyle, {{image}}.")
        self.configuration_changed()

    def reset_workflow(self):
        self.template = None
        self.workflow_label.setText("Basic SDXL Turbo; checkpoint must already be installed.")
        self.configuration_changed()

    def begin(self, kind, work):
        self.busy = True
        self.kind = kind
        self.result = None
        self.cancel.clear()
        self.output.clear()
        self.apply_button.setEnabled(False)
        self.open_button.setEnabled(False)
        self.form_widget.setEnabled(False)
        self.prompt.setEnabled(False)
        self.run_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.started = time.monotonic()
        self.timer.start()
        self.tick()
        self.job = start_job(work, self.ready, self.failed)

    def list_models(self):
        if not self.busy:
            url, backend = self.url.text(), self.backend.currentData()
            self.begin("models", lambda: local_ai.models(url, backend))

    def run(self):
        if self.busy:
            return
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            self.status.setText("Enter a request first.")
            return
        mode = self.mode.currentIndex()
        try:
            image, token = self.snapshot() if mode in (1, 3) or self.attach.isChecked() else (None, None)
            if mode == 3 and not self.attach.isChecked():
                raise ai.AIError("Check Send current image before restyling.")
            url = local_ai.endpoint(self.comfy_url.text() if mode >= 2 else self.url.text())
        except (ValueError, ai.AIError) as error:
            self.status.setText(str(error))
            return
        self.token = token
        image = image if self.attach.isChecked() else None
        backend, model = self.backend.currentData(), self.model.currentText()
        cpu = self.cpu.isChecked() and backend == "ollama"
        self.settings.setValue("local_ai/backend", self.backend.currentIndex())
        self.settings.setValue(f"local_ai/{backend}/url", self.url.text())
        self.settings.setValue(f"local_ai/{backend}/model", model)
        self.settings.setValue("local_ai/cpu", self.cpu.isChecked())
        self.settings.setValue("local_ai/comfy_url", self.comfy_url.text())
        self.settings.setValue("local_ai/checkpoint", self.checkpoint.text())
        if mode >= 2:
            checkpoint, template, cancel = self.checkpoint.text(), self.template, self.cancel
            self.begin("image", lambda: local_ai.generate(url, prompt, checkpoint, image, template, cancel))
        else:
            self.begin(
                "plan" if mode == 1 else "text",
                lambda: local_ai.assist(url, model, prompt, image, cpu, mode == 1, backend),
            )

    def tick(self):
        prefix = "Stopping; waiting for server response" if self.cancel.is_set() else "Working"
        self.status.setText(f"{prefix}… {time.monotonic() - self.started:.0f}s")

    def stop(self):
        self.cancel.set()
        self.stop_button.setEnabled(False)
        self.tick()

    def finish(self):
        self.busy = False
        self.timer.stop()
        self.form_widget.setEnabled(True)
        self.prompt.setEnabled(True)
        self.run_button.setEnabled(True)
        self.stop_button.setEnabled(False)

    @Slot(object)
    def ready(self, result):
        self.finish()
        if self.cancel.is_set():
            self.status.setText("Stopped waiting. A server job may still finish; no result was applied.")
            return
        self.status.setText(f"Completed in {time.monotonic() - self.started:.1f}s.")
        if self.kind == "models":
            current = self.model.currentText()
            self.model.clear()
            self.model.addItems(result)
            if current in result:
                self.model.setCurrentText(current)
            self.output.setPlainText("Installed models listed. Image input requires a vision-capable model.")
        elif self.kind == "plan":
            try:
                if not result.get("commands"):
                    self.output.setPlainText("No supported photo fixes proposed.")
                    return
                self.validate(result)
            except Exception as error:
                self.failed(str(error))
                return
            self.result = result
            self.output.setPlainText("\n".join(ai.describe_command(c) for c in result["commands"]))
            self.apply_button.setEnabled(True)
        elif self.kind == "image":
            self.result = result
            self.output.setPlainText(
                f"Generated {result.width} × {result.height}. Open in a new tab to inspect and save."
            )
            self.open_button.setEnabled(True)
        else:
            self.output.setPlainText(result)

    @Slot(str)
    def failed(self, message):
        self.finish()
        self.status.setText(message)

    def apply(self):
        if self.result is not None:
            self.apply_button.setEnabled(False)
            self.plan_requested.emit(self.result, self.token)

    def open_result(self):
        if self.result is not None:
            self.open_button.setEnabled(False)
            self.image_requested.emit(self.result)
