"""AI settings dialog and stored provider configuration.

Edit, resize and export requests are typed into the Image AI panel
(panels/ai_tools.py); this module holds the provider, model and key they use.
"""

from __future__ import annotations

from PySide6.QtCore import QSettings, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
)

import ai
import theme
from jobs import start_job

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
        self.test = QPushButton("Test")
        self.test.setToolTip("Checks the key and address by listing models. Sends no prompt; costs nothing.")
        self.test.clicked.connect(self._test)
        self.test_result = QLabel("")
        self.test_result.setWordWrap(True)
        test_row = QHBoxLayout()
        test_row.addWidget(self.test)
        test_row.addWidget(self.test_result, 1)
        form.addRow(test_row)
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
        self.base_url.setEnabled(provider in ("custom", "ollama"))
        self.api_key.setPlaceholderText("(unchanged)" if self._stored_key(provider) else "")
        self.api_key.setEnabled(provider != "ollama")
        if provider == "ollama":
            self.note.setText("Ollama needs no key. Enter the name of an installed model.")
        elif provider == "custom":
            self.note.setText("Local endpoints (vLLM and similar) usually need no API key — leave it blank.")
        else:
            self.note.setText("")

    def _current_config(self) -> ai.AIConfig:
        """What the fields say now; a blank key field means the stored key."""
        provider = self.provider.currentData()
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        key = self.api_key.text().strip() or ai.load_api_key(provider) or str(settings.value(f"ai/key_{provider}", ""))
        return ai.AIConfig(
            provider=provider,
            model=self.model.text().strip(),
            base_url=self.base_url.text().strip(),
            api_key=key,
        )

    def _test(self) -> None:
        config = self._current_config()
        self.test.setEnabled(False)
        self.test_result.setStyleSheet("")
        self.test_result.setText("Testing…")
        self._job = start_job(lambda: ai.check_connection(config), self._tested, self._test_failed)

    @Slot(object)
    def _tested(self, message: str) -> None:
        self.test.setEnabled(True)
        self.test_result.setStyleSheet("")
        self.test_result.setText(message)

    @Slot(str)
    def _test_failed(self, message: str) -> None:
        self.test.setEnabled(True)
        self.test_result.setStyleSheet(f"color: {theme.DANGER};")
        self.test_result.setText(message[:1].upper() + message[1:])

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
