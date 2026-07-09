"""AI command box and settings dialog (the Qt half of the AI layer).

The box collects a natural-language request, runs the provider call on a
worker thread, and shows the proposed plan in plain English. Nothing executes
until the user clicks Apply — the caller receives the validated command
document and pushes it through the same CommandBus as every menu action.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
)

import ai
import theme

SETTINGS_ORG = "XPC"
SETTINGS_APP = "Whetstone"


def load_ai_config() -> ai.AIConfig:
    settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
    provider = str(settings.value("ai/provider", "anthropic"))
    if provider not in ai.PROVIDERS:
        provider = "anthropic"
    key = ai.load_api_key(provider) or str(settings.value(f"ai/key_{provider}", ""))
    return ai.AIConfig(
        provider=provider,
        model=str(settings.value("ai/model", "")),
        base_url=str(settings.value("ai/base_url", "")),
        api_key=key,
    )


class AISettingsDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI settings")
        self.setMinimumWidth(480)
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)

        self.provider = QComboBox()
        for key, info in ai.PROVIDERS.items():
            self.provider.addItem(info["label"], key)
        current = str(settings.value("ai/provider", "anthropic"))
        index = self.provider.findData(current)
        self.provider.setCurrentIndex(max(0, index))
        self.provider.currentIndexChanged.connect(self._provider_changed)

        self.model = QLineEdit(str(settings.value("ai/model", "")))
        self.base_url = QLineEdit(str(settings.value("ai/base_url", "")))
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("(unchanged)" if self._stored_key(current) else "")

        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {theme.DANGER};")

        form = QFormLayout(self)
        form.addRow("Provider", self.provider)
        form.addRow("Model", self.model)
        form.addRow("Base URL", self.base_url)
        form.addRow("API key", self.api_key)
        form.addRow(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._provider_changed()

    def _stored_key(self, provider: str) -> bool:
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        return bool(ai.load_api_key(provider) or settings.value(f"ai/key_{provider}", ""))

    def _provider_changed(self) -> None:
        provider = self.provider.currentData()
        info = ai.PROVIDERS[provider]
        self.model.setPlaceholderText(info["default_model"] or "model name (required)")
        self.base_url.setPlaceholderText(info["base_url"])
        self.base_url.setEnabled(provider == "custom")
        self.api_key.setPlaceholderText("(unchanged)" if self._stored_key(provider) else "")
        if provider == "custom":
            self.note.setText("Local endpoints (Ollama, vLLM) usually need no API key — leave it blank.")
        else:
            self.note.setText("")

    def _save(self) -> None:
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        provider = self.provider.currentData()
        settings.setValue("ai/provider", provider)
        settings.setValue("ai/model", self.model.text().strip())
        settings.setValue("ai/base_url", self.base_url.text().strip())
        key = self.api_key.text().strip()
        if key:
            if ai.save_api_key(provider, key):
                settings.remove(f"ai/key_{provider}")
            else:
                # No OS keychain available (e.g. headless Linux) — fall back,
                # visibly, to the settings file rather than silently failing.
                settings.setValue(f"ai/key_{provider}", key)
                self.note.setText("No OS keychain found — key stored in the local settings file instead.")
        self.accept()


class _Worker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def run(self, provider: ai.AIProvider, request: str, context: dict, validate: Callable) -> None:
        def work() -> None:
            try:
                self.finished.emit(provider.translate(request, context, validate))
            except Exception as error:
                self.failed.emit(str(error))

        threading.Thread(target=work, daemon=True).start()


class AICommandDialog(QDialog):
    """Type a request, see the proposed plan, apply it (or don't)."""

    proposal_ready = Signal(dict)  # forwarded so the caller can draw overlays

    def __init__(self, parent, context: dict[str, Any], validate: Callable[[dict], None]) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI command")
        self.setMinimumWidth(560)
        self._context = context
        self._validate = validate
        self.document: dict | None = None

        self.request = QLineEdit()
        self.request.setPlaceholderText('e.g. "make this 1200 wide and export under 500 KB as webp"')
        self.ask = QPushButton("Ask")
        self.ask.setDefault(True)
        self.ask.clicked.connect(self._ask)
        self.request.returnPressed.connect(self._ask)
        row = QHBoxLayout()
        row.addWidget(self.request)
        row.addWidget(self.ask)

        self.status = QLabel("Your text and image metadata are sent to the configured AI provider — never the pixels.")
        self.status.setWordWrap(True)
        self.plan = QListWidget()
        self.plan.setSelectionMode(QListWidget.SelectionMode.NoSelection)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.status)
        layout.addWidget(self.plan)
        layout.addWidget(self.buttons)

        self._worker = _Worker()
        self._worker.finished.connect(self._proposal, Qt.ConnectionType.QueuedConnection)
        self._worker.failed.connect(self._error, Qt.ConnectionType.QueuedConnection)

    def _ask(self) -> None:
        request = self.request.text().strip()
        if not request:
            return
        config = load_ai_config()
        self.ask.setEnabled(False)
        self.plan.clear()
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(False)
        self.status.setText(f"Asking {ai.PROVIDERS[config.provider]['label']} ({config.resolved_model()})…")
        self._worker.run(ai.AIProvider(config), request, self._context, self._validate)

    def _proposal(self, document: dict) -> None:
        self.ask.setEnabled(True)
        self.document = document
        commands = document.get("commands", [])
        if not commands:
            self.status.setText(
                "The model proposed no commands — it may need to see the image, or the request is out of scope."
            )
            return
        self.plan.clear()
        for index, command in enumerate(commands, 1):
            self.plan.addItem(f"{index}. {ai.describe_command(command)}")
        risky = [c["op"] for c in commands if c["op"] in ai.RISKY_OPS]
        self.status.setText(
            "⚠ This plan touches files on disk — review carefully before applying."
            if risky
            else "Review the plan, then Apply. Everything is undoable."
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(True)
        self.proposal_ready.emit(document)

    def _error(self, message: str) -> None:
        self.ask.setEnabled(True)
        self.status.setText(f"Error: {message}")
