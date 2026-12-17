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
    assert payload["model"] == "claude-opus-5-5"
    assert payload["max_tokens"] == ai.MAX_TOKENS
    assert payload["fallbacks"] == "default"
    assert headers["anthropic-beta"] == ai.ANTHROPIC_FALLBACK_BETA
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
    # Leaves room in a 16k local context for the ~7k-token instructions.
    assert payload["max_tokens"] == ai.OPENAI_MAX_TOKENS == 4096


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
    # The model's own turn is sent back exactly as it came, blocks and all.
    assert repair_payload["messages"][1] == {"role": "assistant", "content": [{"type": "text", "text": bad}]}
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


def test_older_or_custom_anthropic_models_get_no_fallback(validate) -> None:
    transport = FakeTransport([VALID_REPLY])
    config = ai.AIConfig(provider="anthropic", api_key="k", model="claude-haiku-4-5")
    ai.AIProvider(config, transport).translate("resize", {}, validate)
    _url, headers, payload = transport.calls[0]
    assert "fallbacks" not in payload and "anthropic-beta" not in headers


def test_cut_off_answer_is_reported(validate) -> None:
    def transport(url, headers, payload):
        return {"content": [{"type": "text", "text": "{"}], "stop_reason": "max_tokens"}

    provider = ai.AIProvider(ai.AIConfig(provider="anthropic", api_key="k"), transport)
    with pytest.raises(ai.AIError, match="cut off"):
        provider.translate("resize", {}, validate)


def test_connection_test_lists_models_without_a_prompt() -> None:
    calls = []

    def getter(url, headers):
        calls.append((url, headers))
        return {"data": [{"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"}]}

    result = ai.check_connection(ai.AIConfig(provider="anthropic", api_key="k"), getter)
    assert calls == [("https://api.anthropic.com/v1/models", {"x-api-key": "k", "anthropic-version": "2023-06-01"})]
    assert result.startswith("Connected. 2 models") and "claude-opus-5-5 is ready" in result

    custom = ai.AIConfig(provider="custom", base_url="http://127.0.0.1:11434/v1", model="nope")
    result = ai.check_connection(custom, getter)
    assert calls[-1] == ("http://127.0.0.1:11434/v1/models", {})
    assert "nope is not offered" in result

    with pytest.raises(ai.AIError, match="API key"):
        ai.check_connection(ai.AIConfig(provider="openai"), getter)


def test_ollama_route_asks_for_room_for_the_schema(validate) -> None:
    transport = FakeTransport([VALID_REPLY], provider="openai")
    transport_calls = transport.calls

    def ollama(url, headers, payload):
        transport_calls.append((url, headers, payload))
        return {"message": {"content": VALID_REPLY}}

    config = ai.AIConfig(provider="ollama", model="gemma3:4b", base_url="http://127.0.0.1:11434")
    doc = ai.AIProvider(config, ollama).translate("resize", {}, validate)
    url, headers, payload = transport_calls[0]
    assert url == "http://127.0.0.1:11434/api/chat" and headers == {}
    assert payload["format"] == "json" and payload["options"]["num_ctx"] == ai.OLLAMA_CONTEXT
    assert payload["messages"][0]["role"] == "system"
    assert len(doc["commands"]) == 2


def test_ollama_connection_check_lists_installed_models() -> None:
    def getter(url, headers):
        assert url == "http://127.0.0.1:11434/api/tags"
        return {"models": [{"name": "gemma3:4b"}]}

    config = ai.AIConfig(provider="ollama", model="gemma3:4b")
    assert "gemma3:4b is ready" in ai.check_connection(config, getter)
