"""icdgen diff (REQ-DIFF-xxx)."""

from __future__ import annotations

import shutil
import subprocess
import textwrap

import pytest

from icdgen import parse_icd, validate
from icdgen.cli import main
from icdgen.diff import diff_icds, format_markdown

from conftest import EXAMPLE, ROOT

REV_B = ROOT / "examples" / "revisions" / "demo_avionics_2.0.0.yaml"
REPORT = ROOT / "examples" / "revisions" / "diff_1.0.0_to_2.0.0.md"

BASE = """\
icd: {name: t, version: "1.0.0"}
messages:
  - name: Msg
    id: 0x10
    size: 4
    description: A message.
    fields:
      - {name: speed, type: unsigned, bits: 12, scale: 0.5, unit: kt, min: 0, max: 2000}
      - {name: mode, type: enum, bits: 2, values: {IDLE: 0, RUN: 1}}
      - {name: valid, type: bool, description: Data valid.}
"""


def changes(new_text: str, old_text: str = BASE) -> list[tuple[str, str, str]]:
    old_icd, new_icd = parse_icd(old_text), parse_icd(new_text)
    assert validate(old_icd) == [] and validate(new_icd) == [], validate(new_icd)
    return [(c.level, c.location, c.message) for c in diff_icds(old_icd, new_icd).changes]


def test_identical_icds_have_no_changes():
    result = diff_icds(parse_icd(BASE), parse_icd(BASE))
    assert result.changes == [] and result.worst is None and result.required_bump is None


@pytest.mark.parametrize(
    "old, new, level, fragment",
    [
        ("scale: 0.5", "scale: 1", "wire", "LSB changed 0.5 -> 1"),
        ("bits: 12", "bits: 13", "wire", "moved/resized"),
        ("unit: kt", "unit: km/h", "wire", "unit changed"),
        ("max: 2000", "max: 2040", "wire", "widened"),
        ("max: 2000", "max: 1000", "wire", "narrowed"),
        ("RUN: 1", "RUN: 2", "wire", "value changed 1 -> 2"),
        ("RUN: 1}", "RUN: 1, STANDBY: 2}", "wire", "STANDBY = 2 added"),
        ("RUN: 1", "ACTIVE: 1", "api", "RUN renamed to ACTIVE"),
        ("name: speed", "name: ground_speed", "api", "renamed from 'speed'"),
        ("name: Msg", "name: Message", "api", "renamed from 'Msg'"),
        ("id: 0x10", "id: 0x11", "wire", "ID changed 0x10 -> 0x11"),
        ("size: 4", "size: 5", "wire", "size changed 4 -> 5"),
        ("Data valid.", "Data is valid.", "doc", "description changed"),
    ],
)
def test_single_change_classification(old, new, level, fragment):
    assert old in BASE
    found = changes(BASE.replace(old, new, 1))
    assert any(lvl == level and fragment in msg for lvl, _, msg in found), found


def test_field_added_in_spare_bits_is_compatible():
    new = BASE + "      - {name: heater, type: bool}\n"
    assert changes(new) == [("compatible", "Msg.heater", "field added in previously spare bit 15")]


def test_field_removed_is_wire_breaking():
    new = BASE.replace("      - {name: valid, type: bool, description: Data valid.}\n", "")
    assert changes(new) == [("wire", "Msg.valid", "field removed (bit 14)")]


def test_field_moved_into_used_bits_is_wire_breaking():
    new = BASE.replace("{name: valid, type: bool,", "{name: valid, type: bool, start_bit: 15,")
    new = new.replace("      - {name: valid", "      - {name: flag, type: bool, start_bit: 14}\n      - {name: valid")
    found = changes(new)
    assert ("wire", "Msg.valid", "moved/resized from bit 14 (1 bits) to bit 15 (1 bits)") in found
    assert any(loc == "Msg.flag" and lvl == "wire" for lvl, loc, _ in found)


def test_message_added_is_compatible_and_id_change_is_detected_by_name():
    added = BASE + textwrap.indent("- name: Other\n  id: 0x20\n  size: 1\n  fields:\n    - {name: x, type: bool}\n", "  ")
    assert changes(added) == [("compatible", "Other", "message 0x20 added (1 bytes, 1 fields)")]
    moved = BASE.replace("id: 0x10", "id: 0x99")
    assert changes(moved) == [("wire", "Msg", "ID changed 0x10 -> 0x99")]


@pytest.mark.parametrize(
    "change, new_version, required, note",
    [
        ("scale: 1", "2.0.0", "major", False),
        ("scale: 1", "1.1.0", "major", True),
        ("Data is valid.", "1.0.1", "patch", False),
        ("Data is valid.", "1.0.0", "patch", True),
    ],
)
def test_version_bump_check(change, new_version, required, note):
    old_text = "scale: 0.5" if change == "scale: 1" else "Data valid."
    new = BASE.replace(old_text, change).replace('"1.0.0"', f'"{new_version}"')
    result = diff_icds(parse_icd(BASE), parse_icd(new))
    assert result.required_bump == required
    assert (result.version_note is not None) == note


def test_example_revision_diff():
    from icdgen import load_icd

    result = diff_icds(load_icd(EXAMPLE), load_icd(REV_B))
    assert (result.count("wire"), result.count("api"), result.count("compatible"), result.count("doc")) == (3, 2, 2, 1)
    assert result.required_bump == "major" and result.version_note is None


def test_committed_example_report_is_up_to_date(tmp_path):
    out = tmp_path / "report.md"
    assert main(["diff", str(EXAMPLE), str(REV_B), "-f", "markdown", "-o", str(out)]) == 0
    assert REPORT.read_text() == out.read_text(), (
        "stale report: run `icdgen diff examples/demo_avionics.yaml "
        "examples/revisions/demo_avionics_2.0.0.yaml -f markdown -o examples/revisions/diff_1.0.0_to_2.0.0.md`"
    )


def test_cli_fail_on_and_check_version(tmp_path, capsys):
    assert main(["diff", str(EXAMPLE), str(REV_B)]) == 0
    assert main(["diff", str(EXAMPLE), str(REV_B), "--fail-on", "wire"]) == 1
    assert main(["diff", str(EXAMPLE), str(EXAMPLE), "--fail-on", "doc"]) == 0
    low_bump = tmp_path / "low_bump.yaml"
    low_bump.write_text(REV_B.read_text().replace('version: "2.0.0"', 'version: "1.1.0"'))
    assert main(["diff", str(EXAMPLE), str(low_bump), "--check-version"]) == 1
    assert "call for a major bump" in capsys.readouterr().err


def test_cli_rejects_invalid_input(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text(EXAMPLE.read_text().replace("max: 180 - 180/2**31", "max: 180"))
    assert main(["diff", str(EXAMPLE), str(bad)]) == 2


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_git_ref_input(tmp_path, monkeypatch, capsys):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    (tmp_path / "icd.yaml").write_text(BASE)
    git("add", "icd.yaml")
    git("commit", "-q", "-m", "rev A")
    (tmp_path / "icd.yaml").write_text(BASE.replace("scale: 0.5", "scale: 1"))
    monkeypatch.chdir(tmp_path)
    assert main(["diff", "main:icd.yaml", "icd.yaml", "--fail-on", "wire"]) == 1
    assert "LSB changed" in capsys.readouterr().out
    assert main(["diff", "nonexistent-ref:icd.yaml", "icd.yaml"]) == 2


def test_markdown_escapes_pipes():
    new = BASE.replace("unit: kt", "unit: 'a|b'")
    report = format_markdown(diff_icds(parse_icd(BASE), parse_icd(new)))
    assert "a\\|b" in report
