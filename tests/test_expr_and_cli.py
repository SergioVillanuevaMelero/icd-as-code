from __future__ import annotations

from pathlib import Path

import pytest

from icdgen import IcdError
from icdgen.cli import main
from icdgen.expr import eval_number

from conftest import EXAMPLE, EXAMPLES, ROOT


@pytest.mark.parametrize(
    "expr, expected",
    [("180/2**31", 180 / 2**31), ("360 - 360/2**12", 360 - 360 / 4096), ("-0.25", -0.25), (3, 3)],
)
def test_expressions(expr, expected):
    assert eval_number(expr, "x") == expected


@pytest.mark.parametrize("expr", ["abs(-1)", "2**1000", "1/0", "x + 1", "[1]"])
def test_rejected_expressions(expr):
    with pytest.raises(IcdError):
        eval_number(expr, "x")


def test_cli_validate_ok(capsys):
    assert main(["validate", str(EXAMPLE)]) == 0
    assert "OK (3 messages" in capsys.readouterr().out


def test_cli_validate_reports_errors(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    # +180 deg longitude does not fit a signed 32-bit field with a 180/2**31 LSB
    bad.write_text(EXAMPLE.read_text().replace("max: 180 - 180/2**31", "max: 180"))
    assert main(["validate", str(bad)]) == 1
    assert "V006" in capsys.readouterr().err


def test_cli_generate_all(tmp_path):
    assert main(["generate", str(EXAMPLE), "-o", str(tmp_path)]) == 0
    for rel in ("c/demo_avionics.h", "c/demo_avionics.c", "python/demo_avionics.py", "docs/demo_avionics.md"):
        assert (tmp_path / rel).is_file(), rel


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.stem)
def test_committed_example_output_is_up_to_date(tmp_path, example):
    """examples/generated must match what the current generator produces (REQ-GEN-005)."""
    assert main(["generate", str(example), "-o", str(tmp_path)]) == 0
    committed = ROOT / "examples" / "generated"
    for new in tmp_path.rglob("*.*"):
        rel = new.relative_to(tmp_path)
        old = committed / rel
        assert old.is_file(), f"missing {rel}: run `icdgen generate {example.relative_to(ROOT)} -o examples/generated`"
        assert old.read_text() == new.read_text(), (
            f"{rel} is stale: run `icdgen generate {example.relative_to(ROOT)} -o examples/generated`"
        )
