"""AI layer tests: prompt building, parsing, provider payloads, repair retry."""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai  # noqa: E402
from commands import CommandBus, CommandError  # noqa: E402

VALID_REPLY = json.dumps(
    {
        "schema_version": 1,
        "commands": [
            {"op": "resize_image", "width": 1200},
            {"op": "export", "path": "/tmp/out.webp", "format": "webp", "max_kb": 500},
        ],
    }
)


@pytest.fixture(scope="module")
def validate():
    return CommandBus().validate


class FakeTransport:
    """Records requests; replays scripted replies."""

    def __init__(self, replies: list[str], provider: str = "anthropic") -> None:
        self.calls: list[tuple[str, dict, dict]] = []
        self._replies = list(replies)
        self._provider = provider

    def __call__(self, url: str, headers: dict, payload: dict) -> dict:
        self.calls.append((url, headers, payload))
        text = self._replies.pop(0)
        if self._provider == "anthropic":
            return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}
        return {"choices": [{"message": {"content": text}}]}


def test_extract_document_tolerates_fences() -> None:
    text = "Here you go:\n```json\n" + VALID_REPLY + "\n```"
    doc = ai.extract_document(text)
    assert doc["commands"][0]["op"] == "resize_image"


def test_extract_document_rejects_prose() -> None:
    with pytest.raises(ai.AIError):
        ai.extract_document("I cannot help with that.")


def test_system_prompt_embeds_schema() -> None:
    prompt = ai.system_prompt()
    assert "resize_image" in prompt and "schema_version" in prompt


def test_user_prompt_includes_context() -> None:
    prompt = ai.user_prompt("make it smaller", {"name": "shot.png", "width": 3840, "height": 2088})
    assert "shot.png" in prompt and "3840x2088" in prompt and "make it smaller" in prompt


def test_anthropic_payload_shape(validate) -> None:
    transport = FakeTransport([VALID_REPLY])
    provider = ai.AIProvider(ai.AIConfig(provider="anthropic", api_key="sk-test"), transport)
    doc = provider.translate("resize to 1200 and export under 500KB", {"name": "a.png"}, validate)
    url, headers, payload = transport.calls[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == "sk-test"
    assert headers["anthropic-version"] == "2023-06-01"
    assert payload["model"] == "claude-opus-4-8"
    assert payload["system"].startswith("You translate")
    assert payload["messages"][0]["role"] == "user"
    assert "temperature" not in payload  # removed on current Anthropic models
    assert len(doc["commands"]) == 2


def test_openai_payload_shape(validate) -> None:
    transport = FakeTransport([VALID_REPLY], provider="openai")
    provider = ai.AIProvider(ai.AIConfig(provider="openai", api_key="sk-test"), transport)
    provider.translate("resize", {}, validate)
    url, headers, payload = transport.calls[0]
    assert url == "https://api.openai.com/v1/chat/completions"
    assert headers["Authorization"] == "Bearer sk-test"
    assert payload["messages"][0]["role"] == "system"


def test_custom_endpoint_no_key_needed(validate) -> None:
    transport = FakeTransport([VALID_REPLY], provider="openai")
    config = ai.AIConfig(provider="custom", model="llama3.2", base_url="http://localhost:11434/v1")
    ai.AIProvider(config, transport).translate("resize", {}, validate)
    url, headers, _payload = transport.calls[0]
    assert url == "http://localhost:11434/v1/chat/completions"
    assert "Authorization" not in headers


def test_missing_key_raises(validate) -> None:
    provider = ai.AIProvider(ai.AIConfig(provider="anthropic", api_key=""), FakeTransport([VALID_REPLY]))
    with pytest.raises(ai.AIError, match="API key"):
        provider.translate("resize", {}, validate)


def test_repair_retry_fixes_invalid_document(validate) -> None:
    bad = json.dumps({"schema_version": 1, "commands": [{"op": "resize_image"}]})  # needs width/height/scale
    transport = FakeTransport([bad, VALID_REPLY])
    provider = ai.AIProvider(ai.AIConfig(provider="anthropic", api_key="k"), transport)
    doc = provider.translate("resize", {}, validate)
    assert len(transport.calls) == 2
    # The repair turn carries the validation error back to the model.
    repair_payload = transport.calls[1][2]
    assert "failed validation" in repair_payload["messages"][-1]["content"]
    assert doc["commands"][0]["width"] == 1200


def test_repair_retry_gives_up_after_second_failure(validate) -> None:
    bad = json.dumps({"schema_version": 1, "commands": [{"op": "nonsense"}]})
    transport = FakeTransport([bad, bad])
    provider = ai.AIProvider(ai.AIConfig(provider="anthropic", api_key="k"), transport)
    with pytest.raises((ai.AIError, CommandError)):
        provider.translate("do something", {}, validate)


def test_describe_command_covers_plan() -> None:
    doc = json.loads(VALID_REPLY)
    lines = [ai.describe_command(c) for c in doc["commands"]]
    assert lines[0] == "Resize image to width 1200 px"
    assert "under 500 KB" in lines[1] and "WEBP" in lines[1]


def test_proposal_rects_collects_regions() -> None:
    doc = {
        "schema_version": 1,
        "commands": [
            {"op": "blur_region", "rect": {"x": 1, "y": 2, "width": 3, "height": 4}},
            {"op": "annotate", "shape": {"kind": "rect", "rect": {"x": 5, "y": 6, "width": 7, "height": 8}}},
            {"op": "rotate", "degrees": 90},
        ],
    }
    assert len(ai.proposal_rects(doc)) == 2
