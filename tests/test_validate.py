"""Validator rules V001-V010 (REQ-VAL-xxx)."""

from __future__ import annotations

import textwrap

import pytest

from icdgen import IcdError, parse_icd, validate


def icd_with(fields: str, size: int = 4, extra_messages: str = "") -> str:
    return textwrap.dedent(
        """\
        icd: {{name: test_icd, version: "0.1"}}
        messages:
          - name: Msg
            id: 1
            size: {size}
            fields:
        {fields}
        {extra}
        """
    ).format(size=size, fields=textwrap.indent(textwrap.dedent(fields), "      "), extra=extra_messages)


def rules(text: str) -> list[str]:
    return [i.rule for i in validate(parse_icd(text))]


def test_example_is_valid(example_icd):
    assert validate(example_icd) == []


def test_v001_bad_identifiers():
    assert "V001" in rules(icd_with("- {name: int, type: bool}"))
    assert "V001" in rules(icd_with("- {name: 2fast, type: bool}"))
    bad_icd_name = icd_with("- {name: a, type: bool}").replace("test_icd", "TestIcd")
    assert rules(bad_icd_name) == ["V001"]


def test_v002_duplicate_field():
    assert "V002" in rules(icd_with("- {name: a, type: bool}\n- {name: a, type: bool}"))


def test_v003_field_beyond_message_size():
    assert "V003" in rules(icd_with("- {name: a, type: unsigned, bits: 33, unit: '-'}"))


def test_v003_bad_widths():
    assert "V003" in rules(icd_with("- {name: a, type: bool, bits: 2}"))
    assert "V003" in rules(icd_with("- {name: a, type: unsigned, bits: 0, unit: '-'}"))
    assert "V003" in rules(icd_with("- {name: a, type: unsigned, bits: 65, unit: '-'}", size=16))


def test_v004_overlap():
    text = icd_with("""\
        - {name: a, type: unsigned, bits: 8, unit: '-'}
        - {name: b, type: unsigned, bits: 8, start_bit: 4, unit: '-'}
        """)
    issues = validate(parse_icd(text))
    assert [i.rule for i in issues] == ["V004"]
    assert "a" in issues[0].message


def test_fields_are_placed_sequentially_by_default():
    icd = parse_icd(icd_with("""\
        - {name: a, type: unsigned, bits: 5, unit: '-'}
        - {name: b, type: bool}
        - {name: c, type: unsigned, bits: 3, unit: '-', start_bit: 10}
        - {name: d, type: bool}
        """))
    assert [f.start_bit for f in icd.messages[0].fields] == [0, 5, 10, 13]


def test_v005_missing_unit():
    assert rules(icd_with("- {name: a, type: unsigned, bits: 8}")) == ["V005"]


def test_v006_range_not_representable():
    # +180 deg needs raw 2**31, one more than a signed 32-bit field can hold
    text = icd_with("- {name: lon, type: signed, bits: 32, scale: 180/2**31, unit: deg, min: -180, max: 180}")
    issues = validate(parse_icd(text))
    assert [i.rule for i in issues] == ["V006"]
    assert "max 180" in issues[0].message


def test_v006_unsigned_negative_min():
    assert "V006" in rules(icd_with("- {name: a, type: unsigned, bits: 8, unit: '-', min: -1}"))


def test_v007_min_greater_than_max():
    assert rules(icd_with("- {name: a, type: unsigned, bits: 8, unit: '-', min: 10, max: 5}")) == ["V007"]


def test_v007_unscaled_needs_integer_limits():
    assert rules(icd_with("- {name: a, type: unsigned, bits: 8, unit: '-', max: 10.5}")) == ["V007"]


def test_v008_enum_problems():
    assert "V008" in rules(icd_with("- {name: e, type: enum, bits: 2, values: {A: 0, B: 4}}"))
    assert "V008" in rules(icd_with("- {name: e, type: enum, bits: 2, values: {A: 1, B: 1}}"))


def test_v009_duplicate_message_id():
    extra = textwrap.indent(textwrap.dedent("""\
        - name: Other
          id: 1
          size: 1
          fields:
            - {name: x, type: bool}
        """), "  ")
    assert "V009" in rules(icd_with("- {name: a, type: bool}", extra_messages=extra))


def test_v010_bad_scale():
    assert "V010" in rules(icd_with("- {name: a, type: unsigned, bits: 8, unit: '-', scale: 0}"))
    assert "V010" in rules(icd_with("- {name: a, type: unsigned, bits: 54, unit: '-', scale: 0.5}", size=8))


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("not: [valid", "invalid YAML"),
        ("icd: {name: x, version: '1'}\nmessages: []", "non-empty list"),
        (icd_with("- {name: a, type: float, bits: 32}"), "type must be one of"),
        (icd_with("- {name: a, type: unsigned, bits: 8, unit: '-', colour: red}"), "unknown key"),
        (icd_with("- {name: a, type: unsigned, bits: 8, unit: '-', scale: __import__}"), "only numbers"),
    ],
)
def test_structural_errors_raise(text, fragment):
    with pytest.raises(IcdError, match=fragment):
        parse_icd(text)


def test_yaml_boolean_enumerator_gets_a_helpful_error():
    with pytest.raises(IcdError, match="put it in quotes"):
        parse_icd(icd_with("- {name: e, type: enum, bits: 1, values: {OFF: 0, ON: 1}}"))
