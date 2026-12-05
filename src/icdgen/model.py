"""In-memory model of an ICD and the YAML loader.

The loader only checks *structure* (required keys, value types). Semantic rules
(overlaps, ranges, naming...) live in :mod:`icdgen.validate` so that all
problems in a file can be reported in one pass.

Bit numbering convention (v0.1): each message is a big-endian bit stream.
``start_bit`` 0 is the most significant bit of byte 0, bit 7 is the least
significant bit of byte 0, bit 8 is the MSB of byte 1, and so on. A field's
value is stored MSB first.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .errors import IcdError
from .expr import eval_number

FIELD_TYPES = ("unsigned", "signed", "bool", "enum")
MAX_SCALED_BITS = 53  # a double holds integers exactly up to 2**53


@dataclass
class Field:
    name: str
    type: str
    bits: int
    start_bit: int
    description: str = ""
    unit: str | None = None
    scale: float = 1.0
    bias: float = 0.0
    min: float | None = None
    max: float | None = None
    values: dict[str, int] = field(default_factory=dict)
    line: int | None = None

    # ---- raw (on-the-wire) properties --------------------------------------
    @property
    def end_bit(self) -> int:
        """Last bit occupied by the field (inclusive)."""
        return self.start_bit + self.bits - 1

    @property
    def is_signed(self) -> bool:
        return self.type == "signed"

    @property
    def raw_min(self) -> int:
        return -(1 << (self.bits - 1)) if self.is_signed else 0

    @property
    def raw_max(self) -> int:
        return (1 << (self.bits - 1)) - 1 if self.is_signed else (1 << self.bits) - 1

    # ---- engineering (physical) properties ----------------------------------
    @property
    def is_numeric(self) -> bool:
        return self.type in ("unsigned", "signed")

    @property
    def is_scaled(self) -> bool:
        """True when the engineering value differs from the raw integer."""
        return self.is_numeric and (self.scale != 1 or self.bias != 0)

    def encode(self, value: float) -> int:
        """Engineering value -> raw integer (round half up). Mirrors generated code."""
        if not self.is_scaled:
            return int(value)
        if self.bias:
            return math.floor((value - self.bias) / self.scale + 0.5)
        return math.floor(value / self.scale + 0.5)

    def decode(self, raw: int) -> float:
        """Raw integer -> engineering value. Mirrors generated code."""
        if not self.is_scaled:
            return raw
        return raw * self.scale + self.bias

    @property
    def phys_min(self) -> float:
        if self.min is not None:
            return self.min
        return self.decode(self.raw_min)

    @property
    def phys_max(self) -> float:
        if self.max is not None:
            return self.max
        return self.decode(self.raw_max)

    @property
    def enc_raw_min(self) -> int:
        """Smallest raw value produced when packing a value inside the declared range."""
        return self.encode(self.phys_min)

    @property
    def enc_raw_max(self) -> int:
        return self.encode(self.phys_max)


@dataclass
class Message:
    name: str
    id: int
    size: int
    fields: list[Field]
    description: str = ""
    line: int | None = None

    @property
    def size_bits(self) -> int:
        return self.size * 8


@dataclass
class Icd:
    name: str
    version: str
    messages: list[Message]
    description: str = ""
    source: str = "<string>"


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


class _LineLoader(yaml.SafeLoader):
    """SafeLoader that records the source line of every mapping as ``__line__``."""


def _construct_mapping(loader: _LineLoader, node: yaml.MappingNode) -> dict[str, Any]:
    mapping = loader.construct_mapping(node, deep=True)
    mapping["__line__"] = node.start_mark.line + 1
    return mapping


_LineLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _require(d: dict, key: str, where: str) -> Any:
    if key not in d or d[key] is None:
        raise IcdError(f"{where}: missing required key '{key}'")
    return d[key]


def _int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise IcdError(f"{where}: expected an integer, got {value!r}")
    return value


def _str(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise IcdError(f"{where}: expected a string, got {value!r}")
    return value


def _check_keys(d: dict, allowed: set[str], where: str) -> None:
    unknown = set(d) - allowed - {"__line__"}
    if unknown:
        raise IcdError(f"{where}: unknown key(s) {', '.join(sorted(unknown))}")


_FIELD_KEYS = {"name", "type", "bits", "start_bit", "description", "unit",
               "scale", "bias", "min", "max", "values"}
_MESSAGE_KEYS = {"name", "id", "size", "description", "fields"}


def _parse_field(d: Any, where: str, next_bit: int) -> Field:
    if not isinstance(d, dict):
        raise IcdError(f"{where}: a field must be a mapping")
    name = _str(_require(d, "name", where), f"{where}.name")
    where = f"{where} '{name}' (line {d['__line__']})"
    _check_keys(d, _FIELD_KEYS, where)

    ftype = _str(_require(d, "type", where), f"{where}.type")
    if ftype not in FIELD_TYPES:
        raise IcdError(f"{where}: type must be one of {', '.join(FIELD_TYPES)}, got '{ftype}'")

    if d.get("bits") is None and ftype == "bool":
        bits = 1
    else:
        bits = _int(_require(d, "bits", where), f"{where}.bits")
    start_bit = _int(d["start_bit"], f"{where}.start_bit") if "start_bit" in d else next_bit

    def num(key: str) -> float | None:
        return eval_number(d[key], f"{where}.{key}") if d.get(key) is not None else None

    values: dict[str, int] = {}
    if ftype == "enum":
        raw_values = _require(d, "values", where)
        if not isinstance(raw_values, dict) or len(raw_values) <= 1:
            raise IcdError(f"{where}: 'values' must map at least one NAME to an integer")
        for k, v in raw_values.items():
            if k == "__line__":
                continue
            if isinstance(k, bool):
                raise IcdError(f"{where}: an enumerator name was read by YAML as the boolean {k} "
                               "(YAML treats ON/OFF/YES/NO as booleans) - put it in quotes, e.g. 'ON'")
            values[_str(k, f"{where}.values")] = _int(v, f"{where}.values.{k}")
    elif "values" in d:
        raise IcdError(f"{where}: 'values' is only allowed for enum fields")

    scale = num("scale")
    bias = num("bias")
    unit = d.get("unit")
    return Field(
        name=name,
        type=ftype,
        bits=bits,
        start_bit=start_bit,
        description=str(d.get("description", "") or "").strip(),
        unit=None if unit is None else str(unit),
        scale=1.0 if scale is None else scale,
        bias=0.0 if bias is None else bias,
        min=num("min"),
        max=num("max"),
        values=values,
        line=d["__line__"],
    )


def _parse_message(d: Any, where: str) -> Message:
    if not isinstance(d, dict):
        raise IcdError(f"{where}: a message must be a mapping")
    name = _str(_require(d, "name", where), f"{where}.name")
    where = f"message '{name}' (line {d['__line__']})"
    _check_keys(d, _MESSAGE_KEYS, where)
    raw_fields = _require(d, "fields", where)
    if not isinstance(raw_fields, list) or not raw_fields:
        raise IcdError(f"{where}: 'fields' must be a non-empty list")
    fields: list[Field] = []
    next_bit = 0
    for i, fd in enumerate(raw_fields):
        f = _parse_field(fd, f"{where} field #{i + 1}", next_bit)
        fields.append(f)
        next_bit = f.start_bit + f.bits
    return Message(
        name=name,
        id=_int(_require(d, "id", where), f"{where}.id"),
        size=_int(_require(d, "size", where), f"{where}.size"),
        fields=fields,
        description=str(d.get("description", "") or "").strip(),
        line=d["__line__"],
    )


def parse_icd(text: str, source: str = "<string>") -> Icd:
    """Parse ICD YAML text into an :class:`Icd` (structure checks only)."""
    try:
        doc = yaml.load(text, Loader=_LineLoader)  # noqa: S506 - SafeLoader subclass
    except yaml.YAMLError as exc:
        raise IcdError(f"{source}: invalid YAML: {exc}") from exc
    if not isinstance(doc, dict):
        raise IcdError(f"{source}: top level must be a mapping with 'icd' and 'messages'")
    _check_keys(doc, {"icd", "messages"}, source)
    header = _require(doc, "icd", source)
    if not isinstance(header, dict):
        raise IcdError(f"{source}: 'icd' must be a mapping")
    _check_keys(header, {"name", "version", "description"}, f"{source}: icd")
    messages = _require(doc, "messages", source)
    if not isinstance(messages, list) or not messages:
        raise IcdError(f"{source}: 'messages' must be a non-empty list")
    return Icd(
        name=_str(_require(header, "name", "icd"), "icd.name"),
        version=str(_require(header, "version", "icd")),
        description=str(header.get("description", "") or "").strip(),
        messages=[_parse_message(m, f"message #{i + 1}") for i, m in enumerate(messages)],
        source=source,
    )


def load_icd(path: str | Path) -> Icd:
    """Load an ICD from a YAML file."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise IcdError(f"cannot read {path}: {exc.strerror}") from exc
    return parse_icd(text, source=path.name)
