"""The Whetstone command API: validation and dispatch.

Every deterministic operation in the app is a JSON command conforming to
``schema/commands.schema.json``. All entry points — UI actions, the command
palette, the AI command box, and later an MCP server — build command documents
and hand them to ``CommandBus.execute``. Nothing mutates pixels except a
registered handler, which is what makes every edit previewable, loggable, and
undoable via the operation log.

Handlers are registered per-op with ``CommandBus.register``; the bus stays
ignorant of Qt and Pillow so it can be unit-tested without a display.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable

from jsonschema import Draft202012Validator

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema", "commands.schema.json")

# Ops that the AI layer may propose but must never auto-apply without an
# explicit user confirmation in the UI.
DESTRUCTIVE_OPS = frozenset({"overwrite_original"})

Handler = Callable[[dict[str, Any]], Any]


class CommandError(Exception):
    """A command document failed validation or referenced an unknown op."""


def load_schema() -> dict[str, Any]:
    with open(SCHEMA_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def known_ops(schema: dict[str, Any] | None = None) -> frozenset[str]:
    """All op names declared in the schema's command union."""
    schema = schema or load_schema()
    refs = schema["$defs"]["command"]["oneOf"]
    return frozenset(ref["$ref"].rsplit("/", 1)[-1] for ref in refs)


class CommandBus:
    """Validates command documents against the schema and dispatches them."""

    def __init__(self) -> None:
        self._schema = load_schema()
        self._validator = Draft202012Validator(self._schema)
        self._handlers: dict[str, Handler] = {}

    def register(self, op: str, handler: Handler) -> None:
        if op not in known_ops(self._schema):
            raise CommandError(f"unknown op {op!r}: not declared in the command schema")
        self._handlers[op] = handler

    def validate(self, document: dict[str, Any]) -> None:
        """Raise CommandError describing the first schema violation, if any."""
        errors = sorted(self._validator.iter_errors(document), key=lambda e: list(e.absolute_path))
        if errors:
            first = errors[0]
            where = "/".join(str(p) for p in first.absolute_path) or "<root>"
            raise CommandError(f"invalid command document at {where}: {first.message}")

    def execute(self, document: dict[str, Any]) -> list[Any]:
        """Validate then run each command in order, returning handler results.

        Destructive ops are dispatched like any other — confirmation is the
        UI's job *before* building the document, not the bus's.
        """
        self.validate(document)
        results = []
        for command in document["commands"]:
            handler = self._handlers.get(command["op"])
            if handler is None:
                raise CommandError(f"no handler registered for op {command['op']!r}")
            results.append(handler(command))
        return results


def wrap(*commands: dict[str, Any]) -> dict[str, Any]:
    """Convenience: wrap bare command(s) in a schema-valid document envelope."""
    return {"schema_version": 1, "commands": list(commands)}
