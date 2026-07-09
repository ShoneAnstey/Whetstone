"""Theme sanity: every color token is a hex color and the QSS is well-formed."""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import theme  # noqa: E402


def _tokens() -> dict[str, str]:
    return {
        name: value
        for name, value in vars(theme).items()
        if name.isupper() and name != "QSS" and isinstance(value, str)
    }


def test_tokens_are_hex_colors() -> None:
    tokens = _tokens()
    assert tokens, "no color tokens exported"
    for name, value in tokens.items():
        assert re.fullmatch(r"#[0-9A-Fa-f]{6}", value), f"{name} = {value!r} is not #RRGGBB"


def test_qss_is_fully_interpolated() -> None:
    # The f-string already ran: no stray format placeholders may remain.
    assert "{" in theme.QSS and "}" in theme.QSS  # rules exist
    assert theme.QSS.count("{") == theme.QSS.count("}")
    assert not re.search(r"\{[A-Z_]+\}", theme.QSS), "uninterpolated token in QSS"


def test_qss_colors_come_from_tokens() -> None:
    token_values = {value.upper() for value in _tokens().values()}
    for color in re.findall(r"#[0-9A-Fa-f]{6}", theme.QSS):
        assert color.upper() in token_values, f"QSS hardcodes {color}, not a theme token"
