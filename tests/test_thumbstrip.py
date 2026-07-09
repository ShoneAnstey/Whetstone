"""Thumbnail loader bookkeeping: stale generations must be dropped."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from panels.thumbstrip import GenerationGate  # noqa: E402


def test_new_generation_invalidates_old() -> None:
    gate = GenerationGate()
    first = gate.bump()
    assert gate.is_live(first)
    second = gate.bump()
    assert not gate.is_live(first)
    assert gate.is_live(second)


def test_generations_are_unique_and_increasing() -> None:
    gate = GenerationGate()
    generations = [gate.bump() for _ in range(5)]
    assert generations == sorted(set(generations))
    assert gate.is_live(generations[-1])
    assert all(not gate.is_live(g) for g in generations[:-1])
