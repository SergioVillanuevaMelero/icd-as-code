"""Semantic validation of an ICD.

Every rule has a stable ID (``V0xx``) so that issues can be referenced from
requirements, tests and review records. See ``docs/requirements.md``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .model import MAX_BCD_BITS, MAX_SCALED_BITS, Field, Icd, Message
from .naming import is_identifier, is_reserved, snake

DIMENSIONLESS = "-"
_ICD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class Issue:
    rule: str
    severity: str  # "error" | "warning"
    location: str
    message: str

    def __str__(self) -> str:
        return f"{self.severity.upper()} {self.rule} {self.location}: {self.message}"


def _loc(msg: Message, f: Field | None = None) -> str:
    if f is None:
        return f"{msg.name} (line {msg.line})"
    return f"{msg.name}.{f.name} (line {f.line})"


def validate(icd: Icd) -> list[Issue]:
    """Return all issues found in ``icd``. An empty list means the ICD is valid."""
    issues: list[Issue] = []

    def err(rule: str, where: str, text: str) -> None:
        issues.append(Issue(rule, "error", where, text))

    def warn(rule: str, where: str, text: str) -> None:
        issues.append(Issue(rule, "warning", where, text))

    # V001 - ICD name usable as a C/Python prefix
    if not _ICD_NAME.match(icd.name):
        err("V001", "icd.name", f"'{icd.name}' must be lower_snake_case (it prefixes generated symbols)")

    seen_names: dict[str, str] = {}
    seen_ids: dict[int, str] = {}
    for msg in icd.messages:
        where = _loc(msg)
        # V001 - message identifiers
        if not is_identifier(msg.name) or is_reserved(msg.name):
            err("V001", where, f"message name '{msg.name}' is not a valid identifier")
        key = snake(msg.name)
        if key in seen_names:
            err("V002", where, f"message name clashes with '{seen_names[key]}' once converted to snake_case")
        seen_names[key] = msg.name
        # V009 - unique message IDs
        if msg.id < 0:
            err("V009", where, "message id must be >= 0")
        elif msg.id in seen_ids:
            err("V009", where, f"id 0x{msg.id:X} is already used by '{seen_ids[msg.id]}'")
        seen_ids[msg.id] = msg.name
        if msg.size < 1:
            err("V003", where, "size must be at least 1 byte")
        if msg.is_arinc429:
            issues.extend(_validate_arinc(msg))
        issues.extend(_validate_fields(msg))

    # V011 - ARINC 429 words that a receiver could not tell apart
    arinc = [m for m in icd.messages if m.is_arinc429 and m.label is not None]
    for i, a in enumerate(arinc):
        for b in arinc[i + 1:]:
            if a.label != b.label:
                continue
            if isinstance(a.sdi, int) and isinstance(b.sdi, int) and a.sdi != b.sdi:
                continue
            err("V011", _loc(b), f"label {b.label_octal} is also used by '{a.name}'; give both "
                                 "messages different fixed SDI values (sdi: 0..3) to tell them apart")
    return issues


def _validate_arinc(msg: Message) -> list[Issue]:
    issues: list[Issue] = []
    where = _loc(msg)
    if not 0 <= (msg.label or 0) <= 0o377:
        issues.append(Issue("V012", "error", where, f"label {msg.label_octal} is outside 000..377 (octal)"))
    if msg.size != 4:
        issues.append(Issue("V012", "error", where, "ARINC 429 words are 4 bytes; remove 'size'"))
    if isinstance(msg.sdi, int) and not 0 <= msg.sdi <= 3:
        issues.append(Issue("V012", "error", where, f"fixed SDI must be 0..3, got {msg.sdi}"))
    return issues


def _validate_fields(msg: Message) -> list[Issue]:
    issues: list[Issue] = []

    def err(rule: str, where: str, text: str) -> None:
        issues.append(Issue(rule, "error", where, text))

    seen: set[str] = set()
    occupied: dict[int, str] = {}
    for c in msg.constants:
        for b in range(c.start_bit, c.end_bit + 1):
            occupied[b] = c.name
    if msg.parity_bit is not None:
        occupied[msg.parity_bit] = "parity"
    # Profile-defined fields (ARINC SDI/SSM) claim their bits first, so that an overlap
    # is reported on the user's field.
    for f in sorted(msg.fields, key=lambda fld: fld.role == "data"):
        where = _loc(msg, f)

        # V001 / V002 - identifiers
        if not is_identifier(f.name) or is_reserved(f.name):
            err("V001", where, f"field name '{f.name}' is not a valid identifier")
        if f.name in seen:
            err("V002", where, "duplicate field name")
        seen.add(f.name)

        # V003 - width and placement
        if not 1 <= f.bits <= 64:
            err("V003", where, f"bits must be between 1 and 64, got {f.bits}")
            continue
        if f.type == "bool" and f.bits != 1:
            err("V003", where, "bool fields must be exactly 1 bit")
        if f.type == "enum" and f.bits > 31:
            err("V003", where, "enum fields are limited to 31 bits (C enums are int)")
        if f.type == "bcd" and f.bits > MAX_BCD_BITS:
            err("V003", where, f"bcd fields are limited to {MAX_BCD_BITS} bits (13 digits)")
            continue
        if f.start_bit < 0:
            err("V003", where, "start_bit must be >= 0")
            continue
        if msg.size >= 1 and f.end_bit >= msg.size_bits:
            err("V003", where,
                f"{msg.field_bits(f)} exceed the message size of {msg.size} bytes "
                f"({msg.size_bits} bits)")

        # V004 - overlaps
        clashes = sorted({occupied[b] for b in range(f.start_bit, f.end_bit + 1) if b in occupied})
        if clashes:
            err("V004", where, f"overlaps field(s) {', '.join(clashes)}")
        for b in range(f.start_bit, f.end_bit + 1):
            occupied.setdefault(b, f.name)

        if f.type == "enum":
            issues.extend(_validate_enum(msg, f))
            continue
        if f.type == "bool":
            continue
        issues.extend(_validate_numeric(msg, f))
    return issues


def _validate_enum(msg: Message, f: Field) -> list[Issue]:
    issues: list[Issue] = []
    where = _loc(msg, f)
    seen_values: dict[int, str] = {}
    for name, value in f.values.items():
        if not is_identifier(name) or is_reserved(name):
            issues.append(Issue("V008", "error", where, f"enum name '{name}' is not a valid identifier"))
        if not 0 <= value <= f.raw_max:
            issues.append(Issue("V008", "error", where,
                                f"enum value {name}={value} does not fit in {f.bits} unsigned bits"))
        if value in seen_values:
            issues.append(Issue("V008", "error", where,
                                f"enum value {value} used by both {seen_values[value]} and {name}"))
        seen_values[value] = name
    return issues


def _validate_numeric(msg: Message, f: Field) -> list[Issue]:
    issues: list[Issue] = []
    where = _loc(msg, f)

    def err(rule: str, text: str) -> None:
        issues.append(Issue(rule, "error", where, text))

    # V005 - units are mandatory for numeric data
    if not f.unit:
        err("V005", f"numeric fields need a unit (use '{DIMENSIONLESS}' for dimensionless)")

    # V010 - scaling sanity
    for label, value in (("scale", f.scale), ("bias", f.bias), ("min", f.min), ("max", f.max)):
        if value is not None and not math.isfinite(value):
            err("V010", f"{label} must be a finite number")
            return issues
    if f.scale <= 0:
        err("V010", "scale must be > 0")
        return issues
    if f.is_scaled and f.bits > MAX_SCALED_BITS:
        err("V010", f"scaled fields are limited to {MAX_SCALED_BITS} bits (double precision)")
        return issues

    # V007 - range consistency
    if f.min is not None and f.max is not None and f.min > f.max:
        err("V007", f"min ({f.min}) is greater than max ({f.max})")
        return issues
    if not f.is_scaled:
        for label, value in (("min", f.min), ("max", f.max)):
            if value is not None and value != int(value):
                err("V007", f"{label} must be an integer for unscaled fields, got {value}")
                return issues

    # V006 - declared range must be representable in the raw field
    for label, phys, raw in (("min", f.phys_min, f.enc_raw_min), ("max", f.phys_max, f.enc_raw_max)):
        if not f.raw_min <= raw <= f.raw_max:
            lo, hi = f.decode(f.raw_min), f.decode(f.raw_max)
            err("V006",
                f"{label} {phys:g} encodes to raw {raw}, outside the {f.bits}-bit {f.type} range "
                f"[{f.raw_min}, {f.raw_max}] (representable: {lo:.10g} .. {hi:.10g})")
    return issues
