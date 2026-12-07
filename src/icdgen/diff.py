"""Compare two revisions of an ICD and classify every change by its impact.

Impact levels, from most to least severe:

``wire``
    Wire-breaking. A sender built against one revision and a receiver built
    against the other will disagree on the bytes or on what they mean
    (field moved, LSB changed, message removed, range changed...).
``api``
    API-breaking. The bytes on the wire are unchanged, but generated code
    changes in a way that breaks code using it (renamed message, field or
    enumerator).
``compatible``
    Backward-compatible addition: new message, or new field in previously
    spare bits (old receivers ignore spare bits).
``doc``
    Documentation only (descriptions).

Messages are matched by ID (then by name, to detect ID changes); fields by
name (then by identical position and type, to detect renames).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import Field, Icd, Message

LEVELS = ("wire", "api", "compatible", "doc")
LEVEL_LABELS = {
    "wire": "BREAKING (wire)",
    "api": "BREAKING (API)",
    "compatible": "compatible",
    "doc": "documentation",
}
_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class Change:
    level: str
    location: str
    message: str

    def __str__(self) -> str:
        return f"{LEVEL_LABELS[self.level]:<16} {self.location}: {self.message}"


@dataclass
class DiffResult:
    old: Icd
    new: Icd
    changes: list[Change]

    def count(self, level: str) -> int:
        return sum(c.level == level for c in self.changes)

    @property
    def worst(self) -> str | None:
        for level in LEVELS:
            if self.count(level):
                return level
        return None

    @property
    def required_bump(self) -> str | None:
        """Semantic-version bump the changes call for: major, minor, patch or None."""
        return {"wire": "major", "api": "major", "compatible": "minor", "doc": "patch", None: None}[self.worst]

    @property
    def actual_bump(self) -> str | None:
        """Bump between the two ``icd.version`` strings, or None if not semver / unchanged."""
        a, b = _SEMVER.match(self.old.version), _SEMVER.match(self.new.version)
        if not (a and b):
            return None
        old, new = tuple(map(int, a.groups())), tuple(map(int, b.groups()))
        if new <= old:
            return "none"
        if new[0] > old[0]:
            return "major"
        if new[1] > old[1]:
            return "minor"
        return "patch"

    @property
    def version_note(self) -> str | None:
        """Human-readable warning when the version bump is smaller than required."""
        required, actual = self.required_bump, self.actual_bump
        if required is None:
            return None
        if actual is None:
            return (f"versions '{self.old.version}' -> '{self.new.version}' are not semantic versions; "
                    f"these changes call for a {required} bump")
        rank = {"none": 0, "patch": 1, "minor": 2, "major": 3}
        if rank[actual] < rank[required]:
            return (f"version {self.old.version} -> {self.new.version} is a {actual} bump, "
                    f"but these changes call for a {required} bump")
        return None


def _fmt(x: float) -> str:
    return f"{x:.10g}"


def _bits(m: Message, f: Field) -> str:
    return m.field_bits(f)


def _diff_enum(loc: str, old: Field, new: Field) -> list[Change]:
    changes: list[Change] = []
    old_by_name, new_by_name = dict(old.values), dict(new.values)
    removed = {k: v for k, v in old_by_name.items() if k not in new_by_name}
    added = {k: v for k, v in new_by_name.items() if k not in old_by_name}
    # Renames: same numeric value, different name
    for old_name, value in list(removed.items()):
        match = next((n for n, v in added.items() if v == value), None)
        if match is not None:
            changes.append(Change("api", loc, f"enumerator {old_name} renamed to {match} (value {value})"))
            del removed[old_name], added[match]
    for name in old_by_name.keys() & new_by_name.keys():
        if old_by_name[name] != new_by_name[name]:
            changes.append(Change("wire", loc, f"enumerator {name} value changed "
                                               f"{old_by_name[name]} -> {new_by_name[name]}"))
    for name, value in removed.items():
        changes.append(Change("wire", loc, f"enumerator {name} = {value} removed"))
    for name, value in added.items():
        changes.append(Change("wire", loc, f"enumerator {name} = {value} added; receivers built on the "
                                           "old revision will report it as an invalid value"))
    return changes


def _diff_field(old_msg: Message, new_msg: Message, old: Field, new: Field) -> list[Change]:
    loc = f"{new_msg.name}.{new.name}"
    changes: list[Change] = []
    if old.type != new.type:
        changes.append(Change("wire", loc, f"type changed {old.type} -> {new.type}"))
        return changes  # remaining comparisons are meaningless across types
    if (old.start_bit, old.bits) != (new.start_bit, new.bits):
        changes.append(Change("wire", loc, f"moved/resized from {_bits(old_msg, old)} ({old.bits} bits) "
                                           f"to {_bits(new_msg, new)} ({new.bits} bits)"))
    if new.type == "enum":
        changes += _diff_enum(loc, old, new)
    elif new.is_numeric:
        if old.scale != new.scale:
            changes.append(Change("wire", loc, f"LSB changed {_fmt(old.scale)} -> {_fmt(new.scale)}; "
                                               "the same raw value now decodes to a different value"))
        if old.bias != new.bias:
            changes.append(Change("wire", loc, f"bias changed {_fmt(old.bias)} -> {_fmt(new.bias)}; "
                                               "the same raw value now decodes to a different value"))
        if (old.unit or "") != (new.unit or ""):
            changes.append(Change("wire", loc, f"unit changed '{old.unit}' -> '{new.unit}'"))
        lo_old, hi_old, lo_new, hi_new = old.phys_min, old.phys_max, new.phys_min, new.phys_max
        if (lo_old, hi_old) != (lo_new, hi_new):
            wider = lo_new <= lo_old and hi_new >= hi_old
            narrower = lo_new >= lo_old and hi_new <= hi_old
            if wider:
                why = "widened; old receivers will reject the new values"
            elif narrower:
                why = "narrowed; old senders may transmit values new receivers reject"
            else:
                why = "shifted; old and new ends each reject some of the other's values"
            changes.append(Change("wire", loc, f"range {_fmt(lo_old)}..{_fmt(hi_old)} -> "
                                               f"{_fmt(lo_new)}..{_fmt(hi_new)} {why}"))
    if old.description != new.description:
        changes.append(Change("doc", loc, "description changed"))
    return changes


def _diff_fields(old_msg: Message, new_msg: Message) -> list[Change]:
    name = new_msg.name
    changes: list[Change] = []
    old_fields = {f.name: f for f in old_msg.fields}
    new_fields = {f.name: f for f in new_msg.fields}
    only_old = [f for f in old_msg.fields if f.name not in new_fields]
    only_new = [f for f in new_msg.fields if f.name not in old_fields]

    # Renames: unmatched fields with the same position, width and type
    for of in list(only_old):
        nf = next((f for f in only_new
                   if (f.start_bit, f.bits, f.type) == (of.start_bit, of.bits, of.type)), None)
        if nf is not None:
            changes.append(Change("api", f"{name}.{nf.name}", f"field renamed from '{of.name}'"))
            changes += _diff_field(old_msg, new_msg, of, nf)
            only_old.remove(of)
            only_new.remove(nf)

    for f in new_msg.fields:
        if f.name in old_fields:
            changes += _diff_field(old_msg, new_msg, old_fields[f.name], f)

    for of in only_old:
        changes.append(Change("wire", f"{name}.{of.name}", f"field removed ({_bits(old_msg, of)})"))

    old_used = set(old_msg.occupied())
    for nf in only_new:
        if old_used.isdisjoint(range(nf.start_bit, nf.end_bit + 1)):
            changes.append(Change("compatible", f"{name}.{nf.name}",
                                  f"field added in previously spare {_bits(new_msg, nf)}"))
        else:
            changes.append(Change("wire", f"{name}.{nf.name}",
                                  f"field added at {_bits(new_msg, nf)}, which were used in the old revision"))
    return changes


def _diff_message(old: Message, new: Message) -> list[Change]:
    changes: list[Change] = []
    if old.name != new.name:
        changes.append(Change("api", new.name, f"message renamed from '{old.name}'"))
    if old.byte_order != new.byte_order:
        changes.append(Change("wire", new.name, f"byte order changed {old.byte_order} -> {new.byte_order}"))
    if old.profile != new.profile:
        changes.append(Change("wire", new.name, f"profile changed {old.profile or 'none'} -> "
                                                f"{new.profile or 'none'}"))
    elif new.is_arinc429:
        if old.label != new.label:
            changes.append(Change("wire", new.name, f"ARINC label changed {old.label_octal} -> {new.label_octal}"))
        if old.label_encoding != new.label_encoding:
            changes.append(Change("wire", new.name, f"label encoding changed {old.label_encoding} -> "
                                                    f"{new.label_encoding}"))
        if old.sdi != new.sdi:
            changes.append(Change("wire", new.name, f"SDI changed {old.sdi} -> {new.sdi}"))
        if old.ssm_type != new.ssm_type:
            changes.append(Change("wire", new.name, f"SSM type changed {old.ssm_type} -> {new.ssm_type}"))
    derived_id = old.id_auto and new.id_auto and new.is_arinc429 and old.is_arinc429
    if old.id != new.id and not derived_id:
        changes.append(Change("wire", new.name, f"ID changed 0x{old.id:X} -> 0x{new.id:X}"))
    if old.size != new.size:
        changes.append(Change("wire", new.name, f"size changed {old.size} -> {new.size} bytes"))
    if old.description != new.description:
        changes.append(Change("doc", new.name, "description changed"))
    return changes + _diff_fields(old, new)


def diff_icds(old: Icd, new: Icd) -> DiffResult:
    """Compare two ICD revisions. Both should already have passed validation."""
    changes: list[Change] = []
    if old.name != new.name:
        changes.append(Change("api", "icd", f"ICD name changed '{old.name}' -> '{new.name}' "
                                            "(all generated symbols are renamed)"))
    if old.description != new.description:
        changes.append(Change("doc", "icd", "description changed"))

    new_by_id = {m.id: m for m in new.messages}
    new_by_name = {m.name: m for m in new.messages}
    matched_new: set[int] = set()
    for om in old.messages:
        nm = new_by_id.get(om.id)
        if nm is None:
            nm = new_by_name.get(om.name)
            if nm is not None and nm.id in {m.id for m in old.messages}:
                nm = None  # that name now belongs to a message whose ID existed before
        if nm is None:
            changes.append(Change("wire", om.name, f"message 0x{om.id:X} removed"))
            continue
        matched_new.add(id(nm))
        changes += _diff_message(om, nm)
    for nm in new.messages:
        if id(nm) not in matched_new:
            changes.append(Change("compatible", nm.name, f"message 0x{nm.id:X} added "
                                                         f"({nm.size} bytes, {len(nm.fields)} fields)"))

    order = {lvl: i for i, lvl in enumerate(LEVELS)}
    changes.sort(key=lambda c: order[c.level])  # stable: keeps ICD order within a level
    return DiffResult(old, new, changes)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def _summary(result: DiffResult) -> str:
    if not result.changes:
        return "no changes"
    parts = [f"{result.count(lvl)} {LEVEL_LABELS[lvl]}" for lvl in LEVELS if result.count(lvl)]
    return ", ".join(parts)


def format_text(result: DiffResult) -> str:
    o, n = result.old, result.new
    lines = [f"ICD {n.name}: {o.version} ({o.source}) -> {n.version} ({n.source})",
             f"Summary: {_summary(result)}"]
    if result.required_bump:
        lines.append(f"Required version bump: {result.required_bump}")
    if result.version_note:
        lines.append(f"WARNING: {result.version_note}")
    if result.changes:
        lines.append("")
        lines += [str(c) for c in result.changes]
    return "\n".join(lines) + "\n"


def format_markdown(result: DiffResult) -> str:
    o, n = result.old, result.new
    lines = [
        f"# ICD `{n.name}` changes: {o.version} → {n.version}",
        "",
        f"Compared `{o.source}` with `{n.source}`.",
        "",
        f"**Summary:** {_summary(result)}",
    ]
    if result.required_bump:
        lines += ["", f"**Required version bump:** {result.required_bump}"]
    if result.version_note:
        lines += ["", f"> ⚠️ **Version check:** {result.version_note}"]
    for level in LEVELS:
        items = [c for c in result.changes if c.level == level]
        if not items:
            continue
        lines += ["", f"## {LEVEL_LABELS[level][:1].upper()}{LEVEL_LABELS[level][1:]} ({len(items)})", "",
                  "| Where | Change |", "|---|---|"]
        lines += [f"| `{c.location}` | {c.message.replace('|', chr(92) + '|')} |" for c in items]
    lines += ["", "<sub>Generated by icdgen. Wire = bytes or their meaning differ between revisions; "
              "API = generated code changes, bytes unchanged.</sub>", ""]
    return "\n".join(lines)
