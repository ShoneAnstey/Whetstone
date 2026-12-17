"""Offscreen UI checks: clipboard pixels, stale AI proposals, preview invalidation."""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from commands import wrap  # noqa: E402
from document import ImageDocument  # noqa: E402
from optimizer import Options, optimize  # noqa: E402
from optimizer_dialog import OptimizerDialog  # noqa: E402
from viewer import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    application = QApplication.instance() or QApplication([])
    # Never alter the person's saved window layout or provider preferences.
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path_factory.mktemp("settings")))
    yield application


@pytest.fixture()
def window(app):
    win = MainWindow()
    tab = win._add_tab()
    win._set_content(tab, "", ImageDocument.from_image(Image.new("RGBA", (20, 10), (255, 0, 0, 100))))
    yield win
    win.hide()
    win.deleteLater()
    app.processEvents()


def test_context_copy_uses_edited_pixels_not_view(window, app):
    window.bus.execute(wrap({"op": "resize_image", "width": 8}))
    tab = window._current()
    tab.view.show_proposal_rects([{"x": 0, "y": 0, "width": 3, "height": 3}])
    menu = window._make_image_context_menu(tab)
    action = next(a for a in menu.actions() if a.text() == "Copy Image")
    action.trigger()
    copied = QApplication.clipboard().image()
    assert (copied.width(), copied.height()) == (8, 4)
    assert copied.pixelColor(0, 0).alpha() == 100
    assert copied.pixelColor(0, 0).red() == 255


def test_context_menu_disables_copy_without_raster(window):
    tab = window._current()
    tab.doc = None
    menu = window._make_image_context_menu(tab)
    assert not next(a for a in menu.actions() if a.text() == "Copy Image").isEnabled()


def test_ai_stale_plan_cannot_edit_different_or_changed_document(window):
    _, token = window._ai_snapshot()
    plan = wrap({"op": "grayscale"})
    window.bus.execute(wrap({"op": "flip", "direction": "horizontal"}))
    window._apply_local_ai_plan(plan, token)
    assert len(window._require_doc().ops) == 1
    assert "changed" in window.ai_tools.status.text()
    _, token = window._ai_snapshot()
    window._open_ai_result(Image.new("RGB", (5, 5)))
    window._apply_local_ai_plan(plan, token)
    assert len(window._require_doc().ops) == 0


def test_ai_applied_plan_uses_undo_log(window):
    _, token = window._ai_snapshot()
    window._apply_local_ai_plan(wrap({"op": "invert"}), token)
    assert len(window._require_doc().ops) == 1
    window.bus.execute(wrap({"op": "undo"}))
    assert len(window._require_doc().ops) == 0


def test_optimizer_invalidates_old_preview(app):
    dialog = OptimizerDialog(None, Image.new("RGBA", (20, 10)))
    dialog.request_revision = dialog.revision
    result = optimize(dialog.source, Options(format="png"))
    dialog.ready(result)
    assert dialog.save_button.isEnabled()
    dialog.quality.setValue(70)
    assert dialog.result is None
    assert not dialog.save_button.isEnabled()
    dialog.ready(result)
    assert dialog.result is None
    assert "Settings changed" in dialog.status.text()
    dialog.deleteLater()


def test_backend_change_resets_image_consent(window):
    panel = window.ai_tools
    panel.attach.setChecked(True)
    panel.backend.setCurrentIndex(1)
    assert not panel.attach.isChecked()
    assert panel.url.text().endswith(":8000/v1")
    assert not panel.cpu.isEnabled()


def test_background_result_returns_to_gui_thread(app):
    import time
    from PySide6.QtCore import QObject, QThread, Slot
    from jobs import start_job

    class Receiver(QObject):
        def __init__(self):
            super().__init__()
            self.result = None
            self.error = None

        @Slot(object)
        def ready(self, result):
            self.result = (result, QThread.currentThread() == app.thread())

        @Slot(str)
        def failed(self, error):
            self.error = error

    receiver = Receiver()
    job = start_job(lambda: 42, receiver.ready, receiver.failed)
    deadline = time.monotonic() + 5
    while receiver.result is None and receiver.error is None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert receiver.error is None
    assert receiver.result == (42, True)
    assert job is not None


def test_addresses_are_folded_away_until_advanced_is_ticked(window):
    panel = window.ai_tools
    panel.advanced.setChecked(False)
    panel.mode.setCurrentIndex(0)
    assert not panel.form.isRowVisible(panel.url)
    assert not panel.form.isRowVisible(panel.backend)
    assert panel.form.isRowVisible(panel.model)
    panel.attach.setChecked(True)
    panel.advanced.setChecked(True)
    assert panel.form.isRowVisible(panel.url)
    assert not panel.form.isRowVisible(panel.comfy_url)
    # Unfolding the settings is not a change of server, so consent stays.
    assert panel.attach.isChecked()
    panel.mode.setCurrentIndex(2)
    assert panel.form.isRowVisible(panel.comfy_url)
    assert not panel.form.isRowVisible(panel.url)
    panel.mode.setCurrentIndex(0)
    panel.advanced.setChecked(False)


def test_found_server_fills_in_address_and_vision_model(window):
    panel = window.ai_tools
    panel.backend.setCurrentIndex(0)
    panel.mode.setCurrentIndex(0)
    panel.url.setText("http://127.0.0.1:11434")
    panel.discovered(
        {
            "assistant": {
                "url": "http://127.0.0.1:11435",
                "backend": "ollama",
                "models": ["llama3:8b", "qwen3-vl:2b-instruct-q4_K_M"],
            },
            "tried": ["127.0.0.1:11434", "127.0.0.1:11435"],
            "comfy": False,
            "comfy_url": "http://127.0.0.1:8188",
        }
    )
    assert panel.url.text() == "http://127.0.0.1:11435"
    assert panel.model.currentText() == "qwen3-vl:2b-instruct-q4_K_M"
    assert panel.server_status.text().startswith("Ready: Ollama at 127.0.0.1:11435, 2 models")
    panel.mode.setCurrentIndex(2)
    assert "ComfyUI did not answer" in panel.server_status.text()
    panel.mode.setCurrentIndex(0)


def test_nothing_found_says_what_to_do(window):
    panel = window.ai_tools
    panel.mode.setCurrentIndex(0)
    panel.discovered(
        {"assistant": None, "tried": ["127.0.0.1:11434"], "comfy": True, "comfy_url": panel.comfy_url.text()}
    )
    assert "Set up AI" in panel.server_status.text()
    panel.mode.setCurrentIndex(2)
    assert panel.server_status.text().startswith("Ready: ComfyUI")
    panel.mode.setCurrentIndex(0)


def test_ctrl_space_opens_the_panel_on_the_edit_task(window):
    from panels.ai_tools import COMMANDS

    window._show_ai_panel(COMMANDS)
    panel = window.ai_tools
    assert panel.task() == COMMANDS
    # Edit requests never send pixels, so the image tick box is not offered.
    assert not panel.form.isRowVisible(panel.attach)
    assert "never its pixels" in panel.disclosure.text()
    panel.set_task(0)


def test_edit_requests_use_the_found_server_when_no_key_is_set(window, monkeypatch):
    import ai
    import panels.ai_tools as tools

    monkeypatch.setattr(tools, "load_ai_config", lambda: ai.AIConfig(provider="anthropic"))
    panel = window.ai_tools
    panel.backend.setCurrentIndex(0)
    panel.url.setText("http://127.0.0.1:11434")
    panel.model.setCurrentText("gemma3:12b")
    config, where = panel.command_route()
    assert (config.provider, config.base_url, config.model) == ("ollama", "http://127.0.0.1:11434", "gemma3:12b")
    assert "Ollama at 127.0.0.1:11434" in where

    keyed = ai.AIConfig(provider="anthropic", api_key="k")
    monkeypatch.setattr(tools, "load_ai_config", lambda: keyed)
    config, where = panel.command_route()
    assert config is keyed and "Anthropic (claude-opus-5-5)" in where


def test_edit_proposal_is_outlined_reviewed_and_undoable(window, monkeypatch):
    import ai
    import panels.ai_tools as tools

    monkeypatch.setattr(tools, "load_ai_config", lambda: ai.AIConfig(provider="anthropic", api_key="k"))
    proposal = wrap({"op": "grayscale"})
    seen = []
    monkeypatch.setattr(
        ai.AIProvider, "translate", lambda self, request, context, validate: seen.append(context) or proposal
    )
    started = []
    monkeypatch.setattr(tools, "start_job", lambda work, ok, bad: started.append((work, ok)))
    panel = window.ai_tools
    panel.set_task(tools.COMMANDS)
    panel.prompt.setPlainText("make it black and white")
    panel.run()
    work, ok = started[-1]
    ok(work())
    assert seen[0]["width"] == 20 and seen[0]["height"] == 10  # metadata only
    assert "1. " in panel.output.toPlainText() and panel.apply_button.isEnabled()
    panel.apply()
    assert len(window._require_doc().ops) == 1
    assert "Ctrl+Z" in panel.status.text()
    window.bus.execute(wrap({"op": "undo"}))
    panel.set_task(0)


def test_stale_edit_proposal_is_refused(window):
    _, token = window._ai_snapshot()
    window.bus.execute(wrap({"op": "invert"}))
    window._apply_ai_command(wrap({"op": "grayscale"}), token)
    assert len(window._require_doc().ops) == 1
    assert "changed" in window.ai_tools.status.text()


def test_quick_buttons_send_the_image_only_to_this_pc(window, monkeypatch):
    import panels.ai_tools as tools

    started = []
    monkeypatch.setattr(tools, "start_job", lambda work, ok, bad: started.append(work))
    panel = window.ai_tools
    panel.backend.setCurrentIndex(0)
    panel.url.setText("http://127.0.0.1:11434")
    panel.quick(tools.ASK, "Describe this image.")
    assert panel.attach.isChecked() and len(started) == 1
    panel.finish()

    panel.url.setText("http://spark.example:11434")
    panel.quick(tools.ASK, "Describe this image.")
    assert not panel.attach.isChecked() and len(started) == 1
    assert "Tick Send current image" in panel.status.text()
    panel.url.setText("http://127.0.0.1:11434")
