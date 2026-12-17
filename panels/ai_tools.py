"""Optional image AI dock: explicit attachment, reviewed edits, separate generated tabs.

When first shown, the panel looks for Ollama and ComfyUI and picks a model, so
the usual case needs no settings. Addresses and the rest sit under "advanced".
The same panel takes edit, resize and export requests (Ctrl+Space): those send
only the request and the image's name, size and folder, never its pixels.
"""

import json
import threading
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QSignalBlocker, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
import ai
import local_ai
from ai_box import load_ai_config
from jobs import start_job

# Task list order. COMMANDS is last so saved indices and tests keep their meaning.
ASK, FIXES, GENERATE, RESTYLE, COMMANDS = range(5)

OLLAMA_DOWNLOAD_PAGE = "https://ollama.com/download"

# One-click requests: (label, task, prompt, tooltip).
QUICK_ACTIONS = (
    (
        "Read the text",
        ASK,
        "Read all the text in this image. Reply with the text only, keeping its line breaks.",
        "Copy out the words in the picture",
    ),
    ("Describe", ASK, "Describe this image in two or three sentences.", "A short description of the picture"),
    (
        "Suggest fixes",
        FIXES,
        "Suggest a few adjustments that would improve this photo.",
        "Proposes brightness, contrast, colour and similar fixes for you to review and apply",
    ),
    (
        "Find private info",
        ASK,
        "List anything in this image that should be hidden before sharing it, such as names, addresses, "
        "card or account numbers, email addresses, phone numbers, keys or passwords. Say where each one is. "
        "If there is nothing, say so.",
        "Lists what to black out before you share the picture; use the redact tools to hide it",
    ),
)


class AIToolsPanel(QWidget):
    plan_requested = Signal(object, object)
    image_requested = Signal(object)
    command_requested = Signal(object, object)
    # A command proposal to outline on the image, or None to clear the outline.
    proposal_changed = Signal(object)

    def __init__(self, snapshot, validate, context=None, open_settings=None):
        super().__init__()
        self.snapshot = snapshot
        self.validate = validate
        self.context = context or (lambda: {})
        self.open_settings = open_settings
        self.settings = QSettings("XPC", "Whetstone")
        self.busy = False
        self.kind = None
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
        self.setup_button = QPushButton("Set up AI…")
        self.setup_button.setToolTip("Install a free model on this PC, or add a cloud API key")
        self.advanced = QCheckBox("Show advanced settings (addresses, backend, workflow)")
        self.advanced.setChecked(self.settings.value("local_ai/advanced", False, type=bool))
        self.mode = QComboBox()
        self.mode.addItems(
            [
                "Ask about image / read text",
                "Suggest photo fixes",
                "Generate image",
                "Restyle image",
                "Edit, resize or export",
            ]
        )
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
        self.quick_buttons = []
        for label, task, prompt, tip in QUICK_ACTIONS:
            button = QPushButton(label)
            button.setToolTip(tip + ". Sends the current image to the AI server shown above.")
            button.clicked.connect(lambda _=False, t=task, p=prompt: self.quick(t, p))
            self.quick_buttons.append(button)
        self.prompt = QPlainTextEdit()
        self.prompt.setPlaceholderText("Describe your request… (Ctrl+Enter runs it)")
        self.prompt.setMaximumHeight(90)
        self.prompt.setMinimumHeight(64)
        self.run_button = QPushButton("Run")
        self.stop_button = QPushButton("Stop waiting")
        self.stop_button.setEnabled(False)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMinimumHeight(110)
        self.apply_button = QPushButton("Apply proposed changes")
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
        found_buttons = QVBoxLayout()
        found_buttons.addWidget(self.recheck)
        found_buttons.addWidget(self.setup_button)
        found_row.addLayout(found_buttons)
        layout.addLayout(found_row)
        layout.addWidget(scroll, 2)
        quick = QGridLayout()
        for index, button in enumerate(self.quick_buttons):
            quick.addWidget(button, index // 2, index % 2)
        layout.addLayout(quick)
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
        self.setup_button.clicked.connect(self.open_setup)
        self.advanced.toggled.connect(self.advanced_toggled)
        self.run_button.clicked.connect(self.run)
        self.stop_button.clicked.connect(self.stop)
        self.apply_button.clicked.connect(self.apply)
        self.open_button.clicked.connect(self.open_result)
        for keys in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(keys), self.prompt, self.run)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.backend_changed()

    # ---- task and settings ----------------------------------------------------

    def task(self):
        return self.mode.currentIndex()

    def generation(self):
        return self.task() in (GENERATE, RESTYLE)

    def set_task(self, task):
        self.mode.setCurrentIndex(task)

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
        task = self.task()
        generation = self.generation()
        commands = task == COMMANDS
        advanced = self.advanced.isChecked()
        cloud = commands and self.command_route()[0].provider in ("anthropic", "openai")
        self.form.setRowVisible(self.model, not generation and not cloud)
        self.form.labelForField(self.model).setText("Model" if commands else "Vision model")
        self.form.setRowVisible(self.attach, not commands)
        for widget in (self.backend, self.url, self.refresh, self.cpu):
            self.form.setRowVisible(widget, advanced and not generation)
        self.cpu.setEnabled(not generation and not commands and self.backend.currentData() == "ollama")
        for widget in (self.comfy_url, self.checkpoint, self.workflow, self.clear_workflow, self.workflow_label):
            self.form.setRowVisible(widget, advanced and generation)
        self.checkpoint.setEnabled(generation and self.template is None)
        self.attach.setEnabled(task not in (GENERATE, COMMANDS))
        if commands:
            _config, where = self.command_route()
            self.disclosure.setText(
                f"Uses {where}. Only your request and the image's name, size and folder are sent, never "
                "its pixels. You review the proposed steps before anything changes; Ctrl+Z undoes them."
            )
        elif generation:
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

    def command_route(self):
        """The AI that turns edit requests into commands, and a phrase naming it.

        A cloud key or a custom server set in AI settings wins. Without one, the
        model on the Ollama or vLLM server this panel found is used, so edits
        work with no setup beyond that server.
        """
        config = load_ai_config()
        if config.provider in ("custom", "ollama") and config.resolved_model():
            where = urllib.parse.urlsplit(config.resolved_base_url()).netloc
            return config, f"{config.resolved_model()} at {where}, from AI settings"
        if config.provider in ("anthropic", "openai") and config.api_key:
            label = ai.PROVIDERS[config.provider]["label"]
            return config, f"{label} ({config.resolved_model()}), from AI settings"
        base = self.url.text().strip().rstrip("/")
        model = self.model.currentText().strip()
        if self.backend.currentData() == "ollama":
            name, local = "Ollama", ai.AIConfig(provider="ollama", model=model, base_url=base)
        else:
            name, local = "the server", ai.AIConfig(provider="custom", model=model, base_url=base)
        where = urllib.parse.urlsplit(base).netloc
        return local, f"{model or 'the chosen model'} on {name} at {where} (a key in AI settings switches to the cloud)"

    def import_workflow(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import trusted ComfyUI API workflow", "", "JSON (*.json)")
        if not path:
            return
        try:
            if Path(path).stat().st_size > 2_000_000:
                raise ValueError("Workflow exceeds 2 MB.")
            template = json.loads(Path(path).read_text(encoding="utf-8"))
            local_ai.prepare_workflow(template, "test", "input.png" if self.task() == RESTYLE else None)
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
        self.update_rows()
        self.update_server_status()

    @Slot(str)
    def discover_failed(self, message):
        self.probing = False
        self.recheck.setEnabled(True)
        self.server_status.setText(message)

    def update_server_status(self):
        if self.found is None or self.probing:
            return
        if self.generation():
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
                    text = f"{name} at {where} is running but has no models. Press Set up AI to download one."
            elif assistant:
                text = "The address changed. Press Check again."
            else:
                text = (
                    "No AI server answered (tried " + ", ".join(self.found["tried"]) + "). "
                    "Press Set up AI, or start Ollama and press Check again."
                )
        self.server_status.setText(text)

    def open_setup(self):
        url = self.url.text() if self.backend.currentData() == "ollama" else local_ai.LOCAL_OLLAMA[0]
        AISetupDialog(self, url, self.open_settings).exec()
        self.update_rows()
        self.check_servers()

    # ---- running requests -------------------------------------------------------

    def begin(self, kind, work):
        self.busy = True
        self.kind = kind
        self.result = None
        self.cancel.clear()
        self.output.clear()
        self.proposal_changed.emit(None)
        self.apply_button.setEnabled(False)
        self.open_button.setEnabled(False)
        self.form_widget.setEnabled(False)
        self.prompt.setEnabled(False)
        self.run_button.setEnabled(False)
        for button in self.quick_buttons:
            button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.started = time.monotonic()
        self.timer.start()
        self.tick()
        self.job = start_job(work, self.ready, self.failed)

    def list_models(self):
        if not self.busy:
            url, backend = self.url.text(), self.backend.currentData()
            self.begin("models", lambda: local_ai.models(url, backend))

    def quick(self, task, prompt):
        """One-click request: pick the task, fill in the prompt, run it on the current image."""
        if self.busy:
            return
        self.set_task(task)  # clears the image tick box, as any change does
        self.prompt.setPlainText(prompt)
        if not self.attach.isChecked():
            if local_ai.is_local(self.url.text()):
                # The image stays on this PC, and the button says it is sent.
                self.attach.setChecked(True)
            else:
                host = urllib.parse.urlsplit(self.url.text().strip()).netloc or "the server"
                self.status.setText(
                    f"This needs the image. Tick Send current image to send it to {host}, then press Run."
                )
                return
        self.run()

    def run(self):
        if self.busy:
            return
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            self.status.setText("Enter a request first.")
            return
        mode = self.task()
        if mode == COMMANDS:
            self.run_command(prompt)
            return
        try:
            image, token = self.snapshot() if mode in (FIXES, RESTYLE) or self.attach.isChecked() else (None, None)
            if mode == RESTYLE and not self.attach.isChecked():
                raise ai.AIError("Check Send current image before restyling.")
            url = local_ai.endpoint(self.comfy_url.text() if self.generation() else self.url.text())
        except (ValueError, ai.AIError) as error:
            self.status.setText(str(error))
            return
        self.token = token
        image = image if self.attach.isChecked() else None
        backend, model = self.backend.currentData(), self.model.currentText()
        cpu = self.cpu.isChecked() and backend == "ollama"
        self.save_settings()
        if self.generation():
            checkpoint, template, cancel = self.checkpoint.text(), self.template, self.cancel
            self.begin("image", lambda: local_ai.generate(url, prompt, checkpoint, image, template, cancel))
        else:
            self.begin(
                "plan" if mode == FIXES else "text",
                lambda: local_ai.assist(url, model, prompt, image, cpu, mode == FIXES, backend),
            )

    def run_command(self, prompt):
        config, _where = self.command_route()
        if config.provider in ("custom", "ollama"):
            if local_ai.is_cloud_model(config.model):
                self.status.setText("Cloud model tags are not allowed here. Pick a model that runs on the server.")
                return
            try:
                local_ai.endpoint(config.resolved_base_url())
            except ai.AIError as error:
                self.status.setText(str(error))
                return
        try:
            _image, self.token = self.snapshot()
        except ai.AIError:
            self.token = None  # no image open: requests such as "open" still work
        context, validate = self.context(), self.validate
        provider = ai.AIProvider(config)
        self.save_settings()
        self.begin("commands", lambda: provider.translate(prompt, context, validate))

    def save_settings(self):
        backend = self.backend.currentData()
        self.settings.setValue("local_ai/backend", self.backend.currentIndex())
        self.settings.setValue(f"local_ai/{backend}/url", self.url.text())
        self.settings.setValue(f"local_ai/{backend}/model", self.model.currentText())
        self.settings.setValue("local_ai/cpu", self.cpu.isChecked())
        self.settings.setValue("local_ai/comfy_url", self.comfy_url.text())
        self.settings.setValue("local_ai/checkpoint", self.checkpoint.text())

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
        for button in self.quick_buttons:
            button.setEnabled(True)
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
        elif self.kind == "commands":
            commands = result.get("commands", [])
            if not commands:
                self.output.setPlainText(
                    "No steps proposed. The request may need the model to see the picture (try Ask about "
                    "image), or it is not something Whetstone can do."
                )
                return
            self.result = result
            self.output.setPlainText("\n".join(f"{n}. {ai.describe_command(c)}" for n, c in enumerate(commands, 1)))
            if any(c["op"] in ai.RISKY_OPS for c in commands):
                self.status.setText("This plan touches files on disk. Review it carefully before applying.")
            else:
                self.status.setText("Review the steps, then Apply. Ctrl+Z undoes them.")
            self.apply_button.setEnabled(True)
            self.proposal_changed.emit(result)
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
            if self.kind == "commands":
                self.proposal_changed.emit(None)
                self.command_requested.emit(self.result, self.token)
            else:
                self.plan_requested.emit(self.result, self.token)

    def open_result(self):
        if self.result is not None:
            self.open_button.setEnabled(False)
            self.image_requested.emit(self.result)


class _Progress(QObject):
    """Carries download progress from the worker thread to the dialog."""

    changed = Signal(str, object, object)


class AISetupDialog(QDialog):
    """Two ways to get AI working: a free model on this PC, or a cloud key."""

    def __init__(self, parent, ollama_url, open_settings=None):
        super().__init__(parent)
        self.setWindowTitle("Set up AI")
        self.setMinimumWidth(520)
        self.url = ollama_url
        self.cancel = threading.Event()
        self.busy = False
        self.progress = _Progress()
        self.progress.changed.connect(self.show_progress)

        local = QLabel(
            "<b>On this PC: free and private.</b> Ollama runs AI models on your own computer; "
            "nothing leaves it. A small model that can read images needs about 2 GB of disk and "
            "runs best with a graphics card."
        )
        local.setWordWrap(True)
        get = QPushButton("1. Get Ollama (opens its download page)")
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(OLLAMA_DOWNLOAD_PAGE)))
        where = urllib.parse.urlsplit(ollama_url).netloc
        step2 = QLabel(f"2. Start Ollama, then download a model into it ({where}):")
        step2.setWordWrap(True)
        self.model = QLineEdit(local_ai.RECOMMENDED_MODEL)
        self.download = QPushButton("Download")
        self.download.clicked.connect(self.toggle_download)
        row = QHBoxLayout()
        row.addWidget(self.model, 1)
        row.addWidget(self.download)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.note = QLabel("")
        self.note.setWordWrap(True)

        cloud = QLabel(
            "<b>In the cloud, for edit, resize and export requests.</b> Use your own Anthropic or OpenAI "
            "API key. Only the request and the image's name, size and folder are sent, never its pixels."
        )
        cloud.setWordWrap(True)
        key = QPushButton("Add a key… (AI settings)")
        key.setEnabled(open_settings is not None)
        if open_settings is not None:
            key.clicked.connect(open_settings)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(local)
        layout.addWidget(get)
        layout.addWidget(step2)
        layout.addLayout(row)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        layout.addSpacing(12)
        layout.addWidget(cloud)
        layout.addWidget(key)
        layout.addWidget(close)

    def toggle_download(self):
        if self.busy:
            self.cancel.set()
            self.note.setText("Stopping…")
            return
        model, url, cancel, progress = self.model.text().strip(), self.url, self.cancel, self.progress
        self.cancel.clear()
        self.busy = True
        self.download.setText("Stop")
        self.model.setEnabled(False)
        self.bar.setValue(0)
        self.note.setText("Asking Ollama for " + model + "…")
        self.job = start_job(
            lambda: local_ai.pull(url, model, progress.changed.emit, cancel), self.downloaded, self.download_failed
        )

    @Slot(str, object, object)
    def show_progress(self, status, done, total):
        if isinstance(done, (int, float)) and isinstance(total, (int, float)) and total > 0:
            self.bar.setValue(int(1000 * done / total))
            self.note.setText(f"{status}: {done / 1e9:.2f} of {total / 1e9:.2f} GB")
        elif status:
            self.note.setText(status)

    def end_download(self):
        self.busy = False
        self.download.setText("Download")
        self.model.setEnabled(True)

    @Slot(object)
    def downloaded(self, model):
        self.end_download()
        self.bar.setValue(1000)
        self.note.setText(f"{model} is ready. Close this window; the panel picks it up.")

    @Slot(str)
    def download_failed(self, message):
        self.end_download()
        self.note.setText(message)

    def reject(self):
        self.cancel.set()  # a running download stops; Ollama resumes it next time
        super().reject()
