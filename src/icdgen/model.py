"""In-memory model of an ICD and the YAML loader.

The loader only checks *structure* (required keys, value types). Semantic rules
(overlaps, ranges, naming...) live in :mod:`icdgen.validate` so that all
problems in a file can be reported in one pass.

Bit numbering depends on the message ``byte_order``:

``big`` (default)
    The message is a big-endian bit stream. ``start_bit`` is the position of
    the field's most significant bit: bit 0 is the MSB of byte 0, bit 7 the
    LSB of byte 0, bit 8 the MSB of byte 1... Values are stored MSB first.
``little``
    Intel / CAN-DBC style. ``start_bit`` is the position of the field's least
    significant bit: bit 0 is the LSB of byte 0, bit 7 the MSB of byte 0,
    bit 8 the LSB of byte 1... Values are stored LSB first.

In both cases a field occupies stream bits ``start_bit .. start_bit+bits-1``.

``profile: arinc429`` describes one 32-bit ARINC 429 word. It implies a
little-endian 4-byte layout in which stream bit ``k`` is ARINC bit ``k+1``
(so the word, read as a little-endian uint32, has ARINC bit n at bit n-1).
The profile adds the label (bits 1-8), the SDI (bits 9-10), the SSM
(bits 30-31) and odd parity (bit 32) automatically.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .errors import IcdError
from .expr import eval_number

FIELD_TYPES = ("unsigned", "signed", "bool", "enum", "bcd")
BYTE_ORDERS = ("big", "little")
PROFILES = ("arinc429",)
MAX_SCALED_BITS = 53  # a double holds integers exactly up to 2**53
MAX_BCD_BITS = 52     # 13 BCD digits, below 2**53

# ARINC 429 Sign/Status Matrix encodings (bits 31-30 read as a 2-bit number).
SSM_VALUES: dict[str, dict[str, int]] = {
    "bnr": {"FAILURE_WARNING": 0, "NO_COMPUTED_DATA": 1, "FUNCTIONAL_TEST": 2, "NORMAL_OPERATION": 3},
    "bcd": {"PLUS": 0, "NO_COMPUTED_DATA": 1, "FUNCTIONAL_TEST": 2, "MINUS": 3},
    "discrete": {"NORMAL_OPERATION": 0, "NO_COMPUTED_DATA": 1, "FUNCTIONAL_TEST": 2, "FAILURE_WARNING": 3},
}
ARINC_SDI_START, ARINC_SSM_START, ARINC_PARITY_BIT = 8, 29, 31


def reverse8(value: int) -> int:
    return int(f"{value & 0xFF:08b}"[::-1], 2)


def bcd_max(bits: int) -> int:
    """Largest integer a ``bits``-wide BCD field can hold (top digit may be narrower)."""
    digits, rem = divmod(bits, 4)
    full = 10**digits - 1
    if rem == 0:
        return full
    return min((1 << rem) - 1, 9) * 10**digits + full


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
    role: str = "data"  # "data", or "sdi"/"ssm" for fields added by the ARINC 429 profile

    # ---- raw (on-the-wire) properties --------------------------------------
    @property
    def end_bit(self) -> int:
        """Last stream bit occupied by the field (inclusive)."""
        return self.start_bit + self.bits - 1

    @property
    def is_signed(self) -> bool:
        return self.type == "signed"

    @property
    def bcd_digits(self) -> int:
        return math.ceil(self.bits / 4)

    @property
    def raw_min(self) -> int:
        return -(1 << (self.bits - 1)) if self.is_signed else 0

    @property
    def raw_max(self) -> int:
        if self.type == "bcd":
            return bcd_max(self.bits)
        return (1 << (self.bits - 1)) - 1 if self.is_signed else (1 << self.bits) - 1

    # ---- engineering (physical) properties ----------------------------------
    @property
    def is_numeric(self) -> bool:
        return self.type in ("unsigned", "signed", "bcd")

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
class Constant:
    """Bits with a fixed value: written on pack, checked on unpack (ARINC label, fixed SDI)."""

    name: str
    start_bit: int
    bits: int
    value: int
    description: str = ""

    @property
    def end_bit(self) -> int:
        return self.start_bit + self.bits - 1


@dataclass
class Message:
    name: str
    id: int
    size: int
    fields: list[Field]
    description: str = ""
    line: int | None = None
    byte_order: str = "big"
    profile: str | None = None
    # ARINC 429 profile
    label: int | None = None          # numeric label value (e.g. 0o203)
    label_encoding: str = "reversed"  # "reversed": ARINC bit 1 = label MSB (as transmitted)
    sdi: int | str | None = None      # fixed 0..3, "field" or "data"
    ssm_type: str | None = None       # "bnr", "bcd" or "discrete"
    constants: list[Constant] = field(default_factory=list)
    parity_bit: int | None = None     # stream bit holding odd parity over the whole message
    id_auto: bool = False

    @property
    def size_bits(self) -> int:
        return self.size * 8

    @property
    def is_arinc429(self) -> bool:
        return self.profile == "arinc429"

    @property
    def label_octal(self) -> str:
        return f"{self.label:03o}" if self.label is not None else ""

    def bit_label(self, start: int, end: int) -> str:
        """Human-readable position of stream bits ``start..end``."""
        if self.is_arinc429:
            a, b = start + 1, end + 1
            return f"ARINC bit {a}" if a == b else f"ARINC bits {a}..{b}"
        return f"bit {start}" if start == end else f"bits {start}..{end}"

    def field_bits(self, f: Field) -> str:
        return self.bit_label(f.start_bit, f.end_bit)

    def position(self, stream_bit: int) -> tuple[int, int]:
        """Stream bit -> (byte index, bit within byte, 7 = MSB .. 0 = LSB)."""
        byte, offset = divmod(stream_bit, 8)
        return (byte, offset) if self.byte_order == "little" else (byte, 7 - offset)

    def occupied(self) -> dict[int, str]:
        """Stream bit -> owner name, for every bit used by a field, constant or parity."""
        owner: dict[int, str] = {}
        for c in self.constants:
            for b in range(c.start_bit, c.end_bit + 1):
                owner[b] = c.name
        if self.parity_bit is not None:
            owner[self.parity_bit] = "parity"
        for f in self.fields:
            for b in range(f.start_bit, f.end_bit + 1):
                owner.setdefault(b, f.name)
        return owner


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


def _choice(value: Any, choices: tuple[str, ...], where: str) -> str:
    if value not in choices:
        raise IcdError(f"{where}: must be one of {', '.join(choices)}, got {value!r}")
    return value


def _check_keys(d: dict, allowed: set[str], where: str) -> None:
    unknown = set(d) - allowed - {"__line__"}
    if unknown:
        raise IcdError(f"{where}: unknown key(s) {', '.join(sorted(unknown))}")


_FIELD_KEYS = {"name", "type", "bits", "start_bit", "description", "unit",
               "scale", "bias", "min", "max", "values"}
_ARINC_FIELD_KEYS = {"arinc_bits"}
_MESSAGE_KEYS = {"name", "id", "size", "description", "fields", "byte_order", "profile"}
_ARINC_MESSAGE_KEYS = {"label", "label_encoding", "sdi", "ssm_type"}


def _parse_field(d: Any, where: str, next_bit: int, arinc: bool) -> Field:
    if not isinstance(d, dict):
        raise IcdError(f"{where}: a field must be a mapping")
    name = _str(_require(d, "name", where), f"{where}.name")
    where = f"{where} '{name}' (line {d['__line__']})"
    _check_keys(d, _FIELD_KEYS | (_ARINC_FIELD_KEYS if arinc else set()), where)

    ftype = _str(_require(d, "type", where), f"{where}.type")
    if ftype not in FIELD_TYPES:
        raise IcdError(f"{where}: type must be one of {', '.join(FIELD_TYPES)}, got '{ftype}'")

    if "arinc_bits" in d:
        if "bits" in d or "start_bit" in d:
            raise IcdError(f"{where}: use either 'arinc_bits' or 'bits'/'start_bit', not both")
        span = d["arinc_bits"]
        if isinstance(span, int) and not isinstance(span, bool):
            span = [span, span]
        if not (isinstance(span, list) and len(span) == 2):
            raise IcdError(f"{where}.arinc_bits: expected [first, last] ARINC bit numbers, e.g. [11, 28]")
        lo, hi = (_int(v, f"{where}.arinc_bits") for v in span)
        start_bit, bits = min(lo, hi) - 1, abs(hi - lo) + 1
    else:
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


def _parse_label(value: Any, where: str) -> int:
    if not isinstance(value, str):
        raise IcdError(f"{where}.label: write ARINC labels as quoted octal strings, e.g. label: \"203\" "
                       f"(got {value!r})")
    text = value.strip().removeprefix("0o")
    try:
        return int(text, 8)
    except ValueError as exc:
        raise IcdError(f"{where}.label: '{value}' is not an octal number") from exc


def _apply_arinc_profile(d: dict, where: str, msg: Message) -> None:
    msg.byte_order = "little"
    msg.label = _parse_label(_require(d, "label", where), where)
    msg.label_encoding = _choice(d.get("label_encoding", "reversed"), ("reversed", "direct"),
                                 f"{where}.label_encoding")
    sdi = d.get("sdi", "field")
    if isinstance(sdi, bool) or not (isinstance(sdi, int) or sdi in ("field", "data")):
        raise IcdError(f"{where}.sdi: expected 0..3 (fixed), 'field' or 'data', got {sdi!r}")
    msg.sdi = sdi
    msg.ssm_type = _choice(d.get("ssm_type", "bnr"), tuple(SSM_VALUES), f"{where}.ssm_type")

    label_bits = reverse8(msg.label) if msg.label_encoding == "reversed" else msg.label
    msg.constants.append(Constant("label", 0, 8, label_bits, f"label {msg.label_octal} (octal)"))
    if isinstance(sdi, int):
        msg.constants.append(Constant("sdi", ARINC_SDI_START, 2, sdi, f"SDI fixed to {sdi}"))
    elif sdi == "field":
        msg.fields.insert(0, Field(
            name="sdi", type="unsigned", bits=2, start_bit=ARINC_SDI_START, unit="-",
            description="Source/Destination Identifier.", role="sdi", line=msg.line))
    msg.fields.append(Field(
        name="ssm", type="enum", bits=2, start_bit=ARINC_SSM_START,
        values=dict(SSM_VALUES[msg.ssm_type]),
        description=f"Sign/Status Matrix ({msg.ssm_type.upper()}).", role="ssm",
        line=msg.line))
    msg.parity_bit = ARINC_PARITY_BIT
    if msg.id is None:
        msg.id = msg.label + ((sdi << 8) if isinstance(sdi, int) else 0)
        msg.id_auto = True


def _parse_message(d: Any, where: str) -> Message:
    if not isinstance(d, dict):
        raise IcdError(f"{where}: a message must be a mapping")
    name = _str(_require(d, "name", where), f"{where}.name")
    where = f"message '{name}' (line {d['__line__']})"
    profile = d.get("profile")
    if profile is not None:
        _choice(profile, PROFILES, f"{where}.profile")
    arinc = profile == "arinc429"
    _check_keys(d, _MESSAGE_KEYS | (_ARINC_MESSAGE_KEYS if arinc else set()), where)

    byte_order = _choice(d.get("byte_order", "little" if arinc else "big"), BYTE_ORDERS,
                         f"{where}.byte_order")
    if arinc and byte_order != "little":
        raise IcdError(f"{where}: ARINC 429 words are always little-endian; remove 'byte_order'")

    raw_fields = d.get("fields") if arinc else _require(d, "fields", where)
    raw_fields = raw_fields or []
    if not isinstance(raw_fields, list) or (not raw_fields and not arinc):
        raise IcdError(f"{where}: 'fields' must be a non-empty list")
    fields: list[Field] = []
    next_bit = 10 if arinc and d.get("sdi", "field") != "data" else (8 if arinc else 0)
    for i, fd in enumerate(raw_fields):
        f = _parse_field(fd, f"{where} field #{i + 1}", next_bit, arinc)
        fields.append(f)
        next_bit = f.start_bit + f.bits

    msg = Message(
        name=name,
        id=_int(d["id"], f"{where}.id") if d.get("id") is not None else None,  # type: ignore[arg-type]
        size=_int(d["size"], f"{where}.size") if d.get("size") is not None else (4 if arinc else None),
        fields=fields,
        description=str(d.get("description", "") or "").strip(),
        line=d["__line__"],
        byte_order=byte_order,
        profile=profile,
    )
    if arinc:
        _apply_arinc_profile(d, where, msg)
    if msg.id is None:
        raise IcdError(f"{where}: missing required key 'id'")
    if msg.size is None:
        raise IcdError(f"{where}: missing required key 'size'")
    return msg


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
