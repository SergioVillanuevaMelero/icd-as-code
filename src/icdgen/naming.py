"""Identifier helpers shared by the generators."""

from __future__ import annotations

import keyword
import re

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

C_KEYWORDS = frozenset(
    """auto break case char const continue default do double else enum extern
    float for goto if inline int long register restrict return short signed
    sizeof static struct switch typedef union unsigned void volatile while
    _Bool _Complex _Imaginary bool true false""".split()
)


def is_identifier(name: str) -> bool:
    return bool(_IDENT.match(name))


def is_reserved(name: str) -> bool:
    return name in C_KEYWORDS or keyword.iskeyword(name)


def snake(name: str) -> str:
    """``AirData`` -> ``air_data``, ``ADCStatus`` -> ``adc_status``."""
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    return s.lower()


def camel(name: str) -> str:
    """``air_data`` -> ``AirData`` (already-Camel names are kept)."""
    if "_" not in name and name[:1].isupper():
        return name
    return "".join(part[:1].upper() + part[1:] for part in name.split("_") if part)
