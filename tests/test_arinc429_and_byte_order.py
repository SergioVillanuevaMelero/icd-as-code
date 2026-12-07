"""ARINC 429 profile, little-endian layouts and BCD (REQ-A429-xxx, REQ-LE-xxx, REQ-BCD-xxx)."""

from __future__ import annotations

import subprocess
import textwrap

import pytest

from icdgen import IcdError, parse_icd, validate
from icdgen.diff import diff_icds
from icdgen.model import bcd_max, reverse8

from conftest import ROOT

A429 = ROOT / "examples" / "demo_a429.yaml"
CAN = ROOT / "examples" / "demo_can.yaml"


def run(exe, *args: str) -> list[str]:
    return subprocess.run([str(exe), *args], capture_output=True, text=True, check=True).stdout.split()


def word_from_c(exe, message: str, *values: str) -> int:
    status, hex_bytes = run(exe, "pack", message, *values)
    assert int(status) == 0
    return int.from_bytes(bytes.fromhex(hex_bytes), "little")


def odd_parity(word31: int) -> int:
    """Add bit 32 so that the 32-bit word has an odd number of ones."""
    return word31 | ((bin(word31).count("1") % 2 == 0) << 31)


# ---------------------------------------------------------------------------
# ARINC 429 encoding, checked against words computed independently here
# ---------------------------------------------------------------------------

def test_label_is_bit_reversed_in_bits_1_to_8():
    assert reverse8(0o203) == 0xC1  # 203 octal = 1000 0011 -> 1100 0001


def test_bnr_word_known_vector(build):
    built = build(A429)
    py, exe = built["py"], built["exe"]
    msg = py.PressureAltitude(sdi=2, altitude=1000, ssm=py.PressureAltitudeSsm.NORMAL_OPERATION)
    expected = odd_parity(0xC1 | (2 << 8) | (1000 << 12) | (3 << 29))
    assert expected == 0xE03E82C1
    assert msg.to_word() == expected
    assert word_from_c(exe, "PressureAltitude", "2", "1000", "3") == expected


def test_bnr_negative_value_uses_twos_complement_up_to_bit_29(build):
    py = build(A429)["py"]
    word = py.PressureAltitude(altitude=-1000).to_word()
    field = (word >> 12) & ((1 << 17) - 1)
    assert field == (1 << 17) - 1000  # sign bit 29 set
    assert py.PressureAltitude.from_word(word).altitude == -1000


def test_bcd_word_known_vector(build):
    built = build(A429)
    py, exe = built["py"], built["exe"]
    msg = py.UtcTime(sdi=0, tenths_of_minute=7, minutes=42, hours=13, ssm=py.UtcTimeSsm.PLUS)
    data = (0x7 << 12) | (0x42 << 16) | (0x13 << 23)  # BCD digits, ARINC bits 13-16, 17-23, 24-29
    expected = odd_parity(reverse8(0o125) | data)
    assert msg.to_word() == expected
    assert word_from_c(exe, "UtcTime", "0", "7", "42", "13", "0") == expected


def test_fixed_sdi_is_written_and_checked(build):
    built = build(A429)
    py, exe = built["py"], built["exe"]
    word = py.ComputedAirspeed(cas=250.0).to_word()
    assert (word >> 8) & 0b11 == 1
    wrong_sdi = odd_parity((word & 0x7FFFFFFF) ^ (0b11 << 8))  # SDI 1 -> 2, parity kept valid
    with pytest.raises(py.IcdFrameError, match="sdi"):
        py.ComputedAirspeed.from_word(wrong_sdi)
    assert int(run(exe, "unpack", "ComputedAirspeed", wrong_sdi.to_bytes(4, "little").hex())[0]) == -5


def test_wrong_label_and_bad_parity_are_rejected(build):
    built = build(A429)
    py, exe = built["py"], built["exe"]
    word = py.TotalAirTemperature(tat=21.5).to_word()
    bad_parity = word ^ (1 << 31)
    with pytest.raises(py.IcdFrameError, match="parity"):
        py.TotalAirTemperature.from_word(bad_parity)
    assert int(run(exe, "unpack", "TotalAirTemperature", bad_parity.to_bytes(4, "little").hex())[0]) == -6
    other_label = py.PressureAltitude(altitude=0).to_word()
    with pytest.raises(py.IcdFrameError, match="label"):
        py.TotalAirTemperature.from_word(other_label)
    lenient = py.TotalAirTemperature.from_word(bad_parity, strict=False)
    assert lenient.tat == 21.5


def test_word_api_in_c(build, tmp_path):
    built = build(A429)
    src = tmp_path / "word.c"
    src.write_text(textwrap.dedent("""\
        #include <stdio.h>
        #include "demo_a429.h"
        int main(void) {
            demo_a429_pressure_altitude_t in = {0}, out;
            uint32_t word = 0u;
            in.sdi = 2u; in.altitude = 1000; in.ssm = DEMO_A429_PRESSURE_ALTITUDE_SSM_NORMAL_OPERATION;
            if (demo_a429_pressure_altitude_pack_word(&in, &word) != DEMO_A429_OK) return 1;
            if (demo_a429_pressure_altitude_unpack_word(word, &out) != DEMO_A429_OK) return 2;
            printf("%08lX %d %o\\n", (unsigned long)word, (int)out.altitude, DEMO_A429_PRESSURE_ALTITUDE_LABEL);
            return out.altitude == 1000 ? 0 : 3;
        }
        """))
    exe = tmp_path / "word"
    subprocess.run(["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", f"-I{built['dir']}", str(src),
                    str(built["dir"] / "demo_a429.c"), "-lm", "-o", str(exe)], check=True)
    assert run(exe) == ["E03E82C1", "1000", "203"]


# ---------------------------------------------------------------------------
# Little-endian layouts
# ---------------------------------------------------------------------------

def test_little_endian_known_vector(build):
    built = build(CAN)
    py, exe = built["py"], built["exe"]
    msg = py.BatteryStatus(pack_voltage=400.0, pack_current=-12.5, state_of_charge=80.0, max_cell_temp=-5,
                           contactor_closed=True, fault=py.BatteryStatusFault.OVERTEMPERATURE,
                           firmware_build=42)
    data = msg.pack()
    assert data[0:2] == (40000).to_bytes(2, "little")          # 400.00 V, LSB first
    assert data[2:4] == (-125).to_bytes(2, "little", signed=True)
    assert data[4] == 160 and data[5] == (-5) & 0xFF
    assert data[6] == 0b0000_0111                                # contactor bit 48, fault=3 in bits 49-52
    assert data[7] == 0x42                                       # BCD
    status, c_hex = run(exe, "pack", "BatteryStatus", "400.0", "-12.5", "80.0", "-5", "1", "3", "42")
    assert int(status) == 0 and c_hex == data.hex()


def test_little_endian_field_spanning_bytes():
    icd = parse_icd(textwrap.dedent("""\
        icd: {name: t, version: "1"}
        messages:
          - name: M
            id: 1
            size: 2
            byte_order: little
            fields:
              - {name: a, type: unsigned, bits: 4, unit: '-'}
              - {name: b, type: unsigned, bits: 8, unit: '-'}
        """))
    assert validate(icd) == []
    assert [f.start_bit for f in icd.messages[0].fields] == [0, 4]
    # b occupies bits 4-7 of byte 0 (its low nibble) and bits 0-3 of byte 1 (its high nibble)
    assert icd.messages[0].position(4) == (0, 4) and icd.messages[0].position(11) == (1, 3)


# ---------------------------------------------------------------------------
# Loader and validator
# ---------------------------------------------------------------------------

def a429(fields: str = "", **keys: str) -> str:
    extra = "".join(f"    {k}: {v}\n" for k, v in keys.items())
    body = textwrap.indent(textwrap.dedent(fields), "      ") if fields else ""
    return ("icd: {name: t, version: '1'}\nmessages:\n  - name: W\n    profile: arinc429\n"
            + (extra or "    label: '203'\n") + ("    fields:\n" + body if body else ""))


def rules(text: str) -> list[str]:
    return [i.rule for i in validate(parse_icd(text))]


def test_arinc_message_without_data_fields_is_valid():
    icd = parse_icd(a429())
    assert validate(icd) == []
    m = icd.messages[0]
    assert m.id == 0o203 and m.size == 4 and [f.name for f in m.fields] == ["sdi", "ssm"]


def test_arinc_fields_default_to_bit_11_and_sdi_data_frees_bits_9_10():
    assert parse_icd(a429("- {name: x, type: bool}")).messages[0].fields[1].start_bit == 10
    m = parse_icd(a429("- {name: x, type: bool}", label="'203'", sdi="data")).messages[0]
    assert [f.name for f in m.fields] == ["x", "ssm"] and m.fields[0].start_bit == 8


def test_v004_data_cannot_overlap_label_ssm_or_parity():
    issues = validate(parse_icd(a429("- {name: x, type: unsigned, arinc_bits: [25, 31], unit: '-'}")))
    assert [i.rule for i in issues] == ["V004"] and "ssm" in issues[0].message
    issues = validate(parse_icd(a429("- {name: x, type: unsigned, arinc_bits: [1, 4], unit: '-'}")))
    assert "label" in issues[0].message


def test_v011_ambiguous_labels():
    two = ("icd: {name: t, version: '1'}\nmessages:\n"
           "  - {name: A, profile: arinc429, label: '203', sdi: 1}\n"
           "  - {name: B, profile: arinc429, label: '203', sdi: %s}\n")
    assert rules(two % "2") == []
    assert "V011" in rules(two % "1")
    assert "V011" in rules(two % "field")


def test_v012_arinc_rules():
    assert "V012" in rules(a429(label="'400'"))
    assert "V012" in rules(a429(label="'203'", size="8"))
    assert "V012" in rules(a429(label="'203'", sdi="5"))


@pytest.mark.parametrize(
    "text, fragment",
    [
        (a429(label="203"), "quoted octal"),
        (a429(label="'209'"), "not an octal number"),
        (a429(label="'203'", byte_order="big"), "always little-endian"),
        (a429(label="'203'", sdi="any"), "expected 0..3"),
        (a429(label="'203'", ssm_type="bnr2"), "must be one of"),
        (a429("- {name: x, type: bool, arinc_bits: [11, 12], bits: 2}"), "not both"),
        (textwrap.dedent("""\
            icd: {name: t, version: '1'}
            messages:
              - {name: M, id: 1, size: 1, byte_order: middle, fields: [{name: a, type: bool}]}
            """), "must be one of"),
        (textwrap.dedent("""\
            icd: {name: t, version: '1'}
            messages:
              - {name: M, id: 1, size: 1, fields: [{name: a, type: bool, arinc_bits: 11}]}
            """), "unknown key"),
    ],
)
def test_structural_errors(text, fragment):
    with pytest.raises(IcdError, match=fragment):
        parse_icd(text)


@pytest.mark.parametrize("bits, expected", [(4, 9), (6, 39), (7, 79), (8, 99), (13, 1999), (16, 9999)])
def test_bcd_max(bits, expected):
    assert bcd_max(bits) == expected


def test_bcd_range_must_fit_the_digits():
    text = ("icd: {name: t, version: '1'}\nmessages:\n  - name: M\n    id: 1\n    size: 1\n    fields:\n"
            "      - {name: h, type: bcd, bits: 6, unit: h, max: %d}\n")
    assert rules(text % 39) == []
    assert rules(text % 40) == ["V006"]


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------

def test_diff_reports_label_change_without_id_noise():
    old = parse_icd(a429("- {name: x, type: bool}"))
    new = parse_icd(a429("- {name: x, type: bool}").replace("'203'", "'204'"))
    changes = [(c.level, c.message) for c in diff_icds(old, new).changes]
    assert changes == [("wire", "ARINC label changed 203 -> 204")]


def test_diff_reports_byte_order_and_arinc_bit_numbers():
    base = ("icd: {name: t, version: '1'}\nmessages:\n  - name: M\n    id: 1\n    size: 2\n"
            "    byte_order: %s\n    fields:\n      - {name: a, type: unsigned, bits: 12, unit: '-'}\n")
    changes = diff_icds(parse_icd(base % "big"), parse_icd(base % "little")).changes
    assert [c.message for c in changes] == ["byte order changed big -> little"]
    old = parse_icd(a429("- {name: x, type: bool}"))
    new = parse_icd(a429("- {name: x, type: bool}\n- {name: y, type: bool}"))
    assert [c.message for c in diff_icds(old, new).changes] == ["field added in previously spare ARINC bit 12"]
