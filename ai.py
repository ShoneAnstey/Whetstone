"""The AI command layer: natural language in, schema-valid commands out.

Pure Python (no Qt) so it is unit-testable with a fake transport. The model
never touches pixels: it translates a request like "make this 1200 wide and
under 500 KB as webp" into a command document that the same CommandBus the
menus use validates and executes — after the user previews it.

Providers: Anthropic (Messages API), OpenAI, and any OpenAI-compatible
endpoint (which covers local Ollama/vLLM — fully offline AI if you want).
All calls are plain HTTPS via urllib; the only state sent is the user's text
plus image *metadata* (name, dimensions, format, size) — never the pixels.

API keys live in the OS keychain via ``keyring`` when available.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from commands import SCHEMA_PATH, CommandError

KEYRING_SERVICE = "Whetstone"

PROVIDERS = {
    "anthropic": {"label": "Anthropic", "default_model": "claude-opus-5-5", "base_url": "https://api.anthropic.com"},
    "openai": {"label": "OpenAI", "default_model": "gpt-4o", "base_url": "https://api.openai.com/v1"},
    "ollama": {
        "label": "Ollama (local, no key)",
        "default_model": "",
        "base_url": "http://127.0.0.1:11434",
    },
    "custom": {
        "label": "OpenAI-compatible (e.g. local Ollama)",
        "default_model": "",
        "base_url": "http://localhost:11434/v1",
    },
}

# Models that take the server-side refusal fallback ("fallbacks": "default").
ANTHROPIC_FALLBACK_MODELS = frozenset(
    {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
)
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"
ANTHROPIC_VERSION = "2023-06-01"
# Current Claude models think before answering and that counts against
# max_tokens, so leave room for the JSON after it.
MAX_TOKENS = 16000
# OpenAI-style and local servers answer without hidden thinking; a command
# document is short. Small local context windows (often 16k) need the room.
OPENAI_MAX_TOKENS = 4096
# The instructions embed the command schema (about 7,000 tokens), more than
# Ollama's default context window holds, so local requests ask for this much.
OLLAMA_CONTEXT = 16384

# Ops the model may propose but the app must never auto-apply from an AI plan
# without its own explicit confirmation step.
RISKY_OPS = frozenset({"overwrite_original", "delete_file", "move_file", "rename_file"})


class AIError(Exception):
    """The provider call or response parsing failed; message is user-facing."""


@dataclass
class AIConfig:
    provider: str = "anthropic"
    model: str = ""
    base_url: str = ""
    api_key: str = ""

    def resolved_model(self) -> str:
        return self.model or PROVIDERS[self.provider]["default_model"]

    def resolved_base_url(self) -> str:
        return (self.base_url or PROVIDERS[self.provider]["base_url"]).rstrip("/")


# ---- prompts ---------------------------------------------------------------


def _schema_text() -> str:
    with open(SCHEMA_PATH, encoding="utf-8") as handle:
        return handle.read()


def system_prompt() -> str:
    return (
        "You translate user requests into JSON commands for Whetstone, an image viewer and quick editor.\n"
        'Reply with ONLY a JSON document of the form {"schema_version": 1, "commands": [...]} — no prose,\n'
        "no markdown fences. Every command must validate against this JSON Schema:\n\n"
        f"{_schema_text()}\n\n"
        "Rules:\n"
        "- Coordinates are integer pixels with origin at the image's top-left.\n"
        "- Use the fewest commands that satisfy the request, in execution order.\n"
        "- You only know the image's metadata, not its pixels — do not guess coordinates for objects you\n"
        "  cannot see. If a request needs you to see the image (e.g. 'blur the email address'), return an\n"
        "  empty commands list.\n"
        "- Never use overwrite_original, delete_file, move_file, or rename_file unless the user explicitly\n"
        "  asked for that exact action.\n"
        "- For 'compress under X KB' use export with max_kb; prefer webp unless the user names a format.\n"
        '- If the request is unrelated to image editing, return {"schema_version": 1, "commands": []}.'
    )


def user_prompt(request: str, context: dict[str, Any]) -> str:
    lines = []
    if context:
        name = context.get("name") or "untitled"
        dims = f"{context.get('width', '?')}x{context.get('height', '?')}"
        details = f"Current image: {name}, {dims}, {context.get('format', 'unknown format')}"
        if context.get("file_size"):
            details += f", {context['file_size']} bytes on disk"
        if context.get("folder"):
            details += f", in folder {context['folder']}"
        lines.append(details)
    else:
        lines.append("No image is open.")
    lines.append(f"Request: {request}")
    return "\n".join(lines)


# ---- response parsing -------------------------------------------------------


def extract_document(text: str) -> dict[str, Any]:
    """Pull the JSON command document out of a model reply (fences tolerated)."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        raise AIError("the model did not return a JSON command document")
    try:
        document = json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise AIError(f"the model returned malformed JSON: {error}") from error
    if not isinstance(document, dict):
        raise AIError("the model returned JSON that is not a command document")
    return document


# ---- transport --------------------------------------------------------------


def _post(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: int = 90) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 — https APIs
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            body = json.loads(error.read().decode())
            detail = body.get("error", {}).get("message", "") or str(body)[:200]
        except Exception:
            pass
        raise AIError(f"{error.code} from {url.split('/')[2]}: {detail or error.reason}") from error
    except urllib.error.URLError as error:
        raise AIError(f"cannot reach {url.split('/')[2]}: {error.reason}") from error


Transport = Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]]


class AIProvider:
    """Builds provider-specific requests and parses their responses."""

    def __init__(self, config: AIConfig, transport: Transport = _post) -> None:
        self.config = config
        self._transport = transport

    def translate(
        self,
        request: str,
        context: dict[str, Any],
        validate: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any]:
        """Natural language -> validated command document, with one repair retry."""
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt(request, context)}]
        reply, turn = self._complete(messages)
        try:
            document = extract_document(reply)
            validate(document)
            return document
        except (AIError, CommandError) as error:
            # The reply goes back exactly as received: current Claude models
            # check that earlier turns, thinking included, are unchanged.
            messages.append(turn)
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"That document failed validation: {error}\n"
                        "Reply with ONLY the corrected JSON command document."
                    ),
                }
            )
            reply, _turn = self._complete(messages)
            document = extract_document(reply)
            validate(document)
            return document

    def _complete(self, messages: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        """Return the reply text and the assistant turn to append for a follow-up."""
        if self.config.provider == "anthropic":
            return self._complete_anthropic(messages)
        if self.config.provider == "ollama":
            return self._complete_ollama(messages)
        return self._complete_openai(messages)

    def _complete_ollama(self, messages: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        model = self.config.resolved_model()
        if not model:
            raise AIError("no model chosen — pick an installed Ollama model")
        body = self._transport(
            f"{self.config.resolved_base_url()}/api/chat",
            {},
            {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt()}, *messages],
                "stream": False,
                "format": "json",
                "options": {"num_ctx": OLLAMA_CONTEXT, "num_predict": 2048, "temperature": 0},
                "keep_alive": "2m",
            },
        )
        text = (body.get("message") or {}).get("content", "")
        if not text:
            raise AIError("the model returned an empty response")
        return text, {"role": "assistant", "content": text}

    def _complete_anthropic(self, messages: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        if not self.config.api_key:
            raise AIError("no API key configured — set one in AI settings")
        model = self.config.resolved_model()
        headers = {"x-api-key": self.config.api_key, "anthropic-version": ANTHROPIC_VERSION}
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "system": system_prompt(),
            "messages": messages,
        }
        if model in ANTHROPIC_FALLBACK_MODELS:
            # If a safety check declines, the server retries on a suitable
            # model instead of returning a refusal.
            headers["anthropic-beta"] = ANTHROPIC_FALLBACK_BETA
            payload["fallbacks"] = "default"
        body = self._transport(f"{self.config.resolved_base_url()}/v1/messages", headers, payload)
        if body.get("stop_reason") == "refusal":
            raise AIError("the model declined this request")
        if body.get("stop_reason") == "max_tokens":
            raise AIError("the model's answer was cut off; try a shorter request")
        content = body.get("content", [])
        text = "".join(block.get("text", "") for block in content if block.get("type") == "text")
        if not text:
            raise AIError("the model returned an empty response")
        return text, {"role": "assistant", "content": content}

    def _complete_openai(self, messages: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        headers = {}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        elif self.config.provider == "openai":
            raise AIError("no API key configured — set one in AI settings")
        model = self.config.resolved_model()
        if not model:
            raise AIError("no model configured — set one in AI settings (e.g. an Ollama model name)")
        body = self._transport(
            f"{self.config.resolved_base_url()}/chat/completions",
            headers,
            {
                "model": model,
                "max_tokens": OPENAI_MAX_TOKENS,
                "messages": [{"role": "system", "content": system_prompt()}, *messages],
            },
        )
        choices = body.get("choices") or []
        text = (choices[0].get("message") or {}).get("content", "") if choices else ""
        if not text:
            raise AIError("the model returned an empty response")
        return text, {"role": "assistant", "content": text}


def _get(url: str, headers: dict[str, str], timeout: int = 15) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 — https APIs
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise AIError("the key was refused; check that it is copied whole and still active") from error
        raise AIError(f"{error.code} from {url.split('/')[2]}: {error.reason}") from error
    except urllib.error.URLError as error:
        raise AIError(f"cannot reach {url.split('/')[2]}: {error.reason}") from error


def check_connection(config: AIConfig, getter: Callable[..., dict[str, Any]] = _get) -> str:
    """Check the key and address by listing models. Free: no prompt is sent.

    Returns a one-line result for the settings dialog; raises AIError.
    """
    base = config.resolved_base_url()
    if config.provider == "anthropic":
        if not config.api_key:
            raise AIError("enter an API key first")
        body = getter(f"{base}/v1/models", {"x-api-key": config.api_key, "anthropic-version": ANTHROPIC_VERSION})
    elif config.provider == "ollama":
        body = getter(f"{base}/api/tags", {})
        body = {"data": [{"id": item.get("name", "")} for item in body.get("models", []) if isinstance(item, dict)]}
    else:
        if config.provider == "openai" and not config.api_key:
            raise AIError("enter an API key first")
        headers = {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}
        body = getter(f"{base}/models", headers)
    ids = [str(item.get("id", "")) for item in body.get("data", []) if isinstance(item, dict)]
    model = config.resolved_model()
    if model and ids and model not in ids:
        return f"Connected, but {model} is not offered here. Pick one of: " + ", ".join(ids[:6])
    return f"Connected. {len(ids)} models available" + (f"; {model} is ready." if model else ".")


# ---- key storage ------------------------------------------------------------


def save_api_key(provider: str, key: str) -> bool:
    """Store in the OS keychain. False if no keychain backend is available."""
    try:
        import keyring

        keyring.set_password(KEYRING_SERVICE, provider, key)
        return True
    except Exception:
        return False


def load_api_key(provider: str) -> str:
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, provider) or ""
    except Exception:
        return ""


# ---- human-readable plan ------------------------------------------------------


def describe_command(command: dict[str, Any]) -> str:
    """One plain-English line for the preview list."""
    op = command["op"]
    if op == "crop":
        r = command["rect"]
        return f"Crop to {r['width']}x{r['height']} at ({r['x']}, {r['y']})"
    if op == "resize_image":
        parts = [f"width {command['width']} px" if "width" in command else ""]
        parts += [f"height {command['height']} px" if "height" in command else ""]
        parts += [f"scale x{command['scale']}" if "scale" in command else ""]
        return "Resize image to " + ", ".join(p for p in parts if p)
    if op == "resize_canvas":
        return f"Resize canvas to {command['width']}x{command['height']} ({command.get('anchor', 'center')})"
    if op == "rotate":
        return f"Rotate {command['degrees']}°"
    if op == "flip":
        return f"Flip {command['direction']}"
    if op == "adjust":
        parts = [
            f"{key} x{command[key]:g}"
            for key in ("brightness", "contrast", "saturation", "sharpness")
            if key in command
        ]
        return "Adjust " + ", ".join(parts)
    if op == "auto_fix":
        return "One-step photo fix"
    if op == "auto_contrast":
        return "Auto contrast"
    if op == "white_balance":
        return "White balance"
    if op == "grayscale":
        return "Convert to grayscale"
    if op == "invert":
        return "Invert colors"
    if op == "annotate":
        return f"Add {command['shape']['kind']} annotation"
    if op == "blur_region":
        r = command["rect"]
        return f"Blur {r['width']}x{r['height']} region at ({r['x']}, {r['y']})"
    if op == "redact_region":
        r = command["rect"]
        style = command.get("style", "solid")
        return f"Redact ({style}) {r['width']}x{r['height']} region at ({r['x']}, {r['y']})"
    if op == "export":
        suffix = f" under {command['max_kb']} KB" if "max_kb" in command else ""
        return f"Export {command['format'].upper()}{suffix} to {os.path.basename(command['path'])}"
    if op == "export_preset":
        return f"Write {command['preset']} assets to {command['output_dir']}"
    if op == "new_image":
        return f"New {command['width']}x{command['height']} image"
    if op == "save":
        return "Save edited copy"
    if op == "save_as":
        return f"Save as {os.path.basename(command['path'])}"
    if op == "overwrite_original":
        return "⚠ Overwrite the original file"
    if op == "delete_file":
        return "⚠ Delete the file" + (" permanently" if command.get("permanent") else " (to trash)")
    if op == "rename_file":
        return f"⚠ Rename file to {command['new_name']}"
    if op == "move_file":
        return f"⚠ Move file to {command['destination_dir']}"
    if op == "undo":
        return f"Undo {command.get('steps', 1)} step(s)"
    if op == "redo":
        return f"Redo {command.get('steps', 1)} step(s)"
    if op == "paste":
        return "Paste from clipboard" + (" as new image" if command.get("mode", "new_image") == "new_image" else "")
    if op in (
        "zoom",
        "navigate",
        "fullscreen",
        "set_background",
        "compare",
        "copy_image",
        "copy_path",
        "open",
        "open_containing_folder",
    ):
        return {
            "zoom": "Zoom",
            "navigate": f"Go to {command.get('direction', '')} image",
            "fullscreen": "Toggle fullscreen",
            "set_background": f"Set {command.get('style', '')} background",
            "compare": "Compare with original",
            "copy_image": "Copy image to clipboard",
            "copy_path": "Copy file path",
            "open": f"Open {os.path.basename(command.get('path', ''))}",
            "open_containing_folder": "Open containing folder",
        }[op]
    return json.dumps(command)


def proposal_rects(document: dict[str, Any]) -> list[dict[str, int]]:
    """Rects the plan touches, for drawing the preview overlay."""
    rects = []
    for command in document.get("commands", []):
        if "rect" in command:
            rects.append(command["rect"])
        elif command.get("op") == "annotate" and "rect" in command.get("shape", {}):
            rects.append(command["shape"]["rect"])
    return rects
