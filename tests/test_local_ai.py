"""Protocol tests with stub servers: no model downloads or remote requests."""

import base64
import io
import json
import os
import sys
import threading

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import local_ai  # noqa: E402
from ai import AIError  # noqa: E402


def test_ollama_cpu_and_no_implicit_attachment(monkeypatch):
    calls = []

    def reply(url, body=None):
        calls.append((url, body))
        return {"message": {"content": "hello"}}

    monkeypatch.setattr(local_ai, "json_request", reply)
    assert local_ai.assist("http://localhost:11434", "qwen3-vl:2b", "hello", cpu=True) == "hello"
    url, body = calls[0]
    assert url.endswith("/api/chat")
    assert body["options"]["num_gpu"] == 0
    assert "images" not in body["messages"][1]


def test_vllm_vision_payload_and_metadata_removal(monkeypatch):
    calls = []

    def reply(url, body=None):
        calls.append((url, body))
        return {"choices": [{"message": {"content": "a picture"}}]}

    monkeypatch.setattr(local_ai, "json_request", reply)
    image = Image.new("RGB", (2000, 1000))
    image.info["exif"] = b"secret"
    assert local_ai.assist("http://spark:8000/v1", "vision-model", "describe", image, backend="openai") == "a picture"
    url, body = calls[0]
    assert url == "http://spark:8000/v1/chat/completions"
    content = body["messages"][1]["content"]
    blob = base64.b64decode(content[1]["image_url"]["url"].split(",")[1])
    with Image.open(io.BytesIO(blob)) as decoded:
        assert decoded.size == (1024, 512)
        assert "exif" not in decoded.info
    assert image.size == (2000, 1000)


def test_vllm_cpu_is_a_server_setting():
    with pytest.raises(AIError, match="configured on the server"):
        local_ai.assist("http://localhost:8000/v1", "qwen", "hi", cpu=True, backend="openai")


def test_cloud_tag_rejected_before_request():
    with pytest.raises(AIError, match="Cloud"):
        local_ai.assist("http://localhost:11434", "qwen:cloud", "hi")


@pytest.mark.parametrize("op", ["delete_file", "export", "batch", "open", "overwrite_original"])
def test_file_commands_never_accepted_from_photo_assistant(monkeypatch, op):
    monkeypatch.setattr(
        local_ai,
        "json_request",
        lambda *args: {"message": {"content": json.dumps({"schema_version": 1, "commands": [{"op": op}]})}},
    )
    with pytest.raises(AIError, match="unsupported"):
        local_ai.assist("http://localhost:11434", "qwen", "hi", plan=True)


def test_template_replaces_values_without_json_injection():
    template = {"1": {"class_type": "Text", "inputs": {"text": "{{prompt}}"}}}
    prompt = 'quote " and newline\n and \\ backslash'
    graph = local_ai.prepare_workflow(template, prompt)
    assert graph["1"]["inputs"]["text"] == prompt
    assert template["1"]["inputs"]["text"] == "{{prompt}}"
    with pytest.raises(AIError, match="image"):
        local_ai.prepare_workflow(template, prompt, "input.png")


def test_no_redirect_can_send_image_to_another_server():
    with pytest.raises(AIError, match="redirected"):
        local_ai.NoRedirect().redirect_request(None, None, 302, "", {}, "http://elsewhere")


def test_comfy_output_decoding(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), "blue").save(buffer, format="PNG")
    calls = []

    def reply(url, body=None):
        calls.append((url, body))
        if url.endswith("/prompt"):
            return {"prompt_id": "our-job"}
        return {"our-job": {"outputs": {"7": {"images": [{"filename": "out.png", "subfolder": "", "type": "output"}]}}}}

    monkeypatch.setattr(local_ai, "json_request", reply)
    monkeypatch.setattr(local_ai, "request", lambda *args: buffer.getvalue())
    result = local_ai.generate("http://localhost:8188", "blue", "turbo.safetensors")
    assert result.size == (8, 6)
    assert calls[0][1]["prompt"]["1"]["inputs"]["ckpt_name"] == "turbo.safetensors"


def test_comfy_stop_deletes_only_own_queued_job(monkeypatch):
    cancelled = threading.Event()
    calls = []

    def reply(url, body=None):
        calls.append((url, body))
        if url.endswith("/prompt"):
            cancelled.set()
            return {"prompt_id": "our-job"}
        return {}

    monkeypatch.setattr(local_ai, "json_request", reply)
    with pytest.raises(AIError, match="already-running"):
        local_ai.generate("http://localhost:8188", "blue", "turbo", cancel=cancelled)
    assert calls[-1] == ("http://localhost:8188/queue", {"delete": ["our-job"]})
    assert not any("/interrupt" in url for url, _ in calls)


def test_photo_plan_grammar_is_bounded_and_matches_command_schema(monkeypatch):
    from jsonschema import Draft202012Validator
    from commands import CommandBus

    schema = local_ai.photo_plan_schema()
    document = {"schema_version": 1, "commands": [{"op": "adjust", "brightness": 1.2}]}
    Draft202012Validator(schema).validate(document)
    CommandBus().validate(document)
    assert not Draft202012Validator(schema).is_valid({"schema_version": 1, "commands": [{"op": "grayscale"}] * 5})
    assert not Draft202012Validator(schema).is_valid({"schema_version": 1, "commands": [{"op": "delete_file"}]})
    calls = []

    def reply(url, body=None):
        calls.append(body)
        return {"message": {"content": json.dumps(document)}}

    monkeypatch.setattr(local_ai, "json_request", reply)
    assert local_ai.assist("http://localhost:11435", "qwen", "brighten", plan=True) == document
    assert calls[0]["format"] == schema
    assert calls[0]["options"]["temperature"] == 0


def test_discover_prefers_configured_address_then_this_pc(monkeypatch):
    asked = []

    def fake(url, body=None, timeout=120):
        asked.append((url, timeout))
        if url == "http://127.0.0.1:11435/api/tags":
            return {"models": [{"name": "llama3:8b"}, {"name": "qwen3-vl:2b"}]}
        raise AIError("down")

    monkeypatch.setattr(local_ai, "json_request", fake)
    found = local_ai.discover("http://127.0.0.1:11434", "ollama")
    assert found["assistant"]["url"] == "http://127.0.0.1:11435"
    assert found["assistant"]["models"] == ["llama3:8b", "qwen3-vl:2b"]
    assert found["comfy"] is False
    # Probes are short and carry no body.
    assert all(timeout == local_ai.PROBE_TIMEOUT for _, timeout in asked)


def test_discover_never_replaces_a_remote_server(monkeypatch):
    asked = []

    def fake(url, body=None, timeout=120):
        asked.append(url)
        raise AIError("down")

    monkeypatch.setattr(local_ai, "json_request", fake)
    found = local_ai.discover("http://spark.example:8000/v1", "openai")
    assert found["assistant"] is None
    assert asked == ["http://spark.example:8000/v1/models", "http://127.0.0.1:8188/system_stats"]


def test_pick_vision_model():
    assert local_ai.pick_vision_model(["llama3:8b", "llava:7b"]) == "llava:7b"
    assert local_ai.pick_vision_model(["llama3:8b", "llava:7b"], "llama3:8b") == "llama3:8b"
    assert local_ai.pick_vision_model(["llama3:8b"]) == "llama3:8b"
    assert local_ai.pick_vision_model([]) == ""


def test_failures_say_what_to_do():
    import urllib.error

    refused = urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))
    message = local_ai.explain_failure("http://127.0.0.1:11434/api/chat", refused)
    assert message.startswith("Nothing is listening at 127.0.0.1:11434. Is Ollama running?")
    assert "ComfyUI" in local_ai.explain_failure("http://127.0.0.1:8188/prompt", refused)

    missing = urllib.error.HTTPError(
        "http://127.0.0.1:11434/api/chat", 404, "Not Found", {}, io.BytesIO(b'{"error":"model \'x\' not found"}')
    )
    assert "ollama pull" in local_ai.explain_failure("http://127.0.0.1:11434/api/chat", missing)

    slow = urllib.error.URLError(TimeoutError("timed out"))
    assert "did not answer in time" in local_ai.explain_failure("http://10.0.0.5:8000/v1/models", slow)
