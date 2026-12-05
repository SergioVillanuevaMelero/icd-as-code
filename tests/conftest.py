from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from icdgen import load_icd
from icdgen.gen_c import generate_header, generate_source
from icdgen.gen_python import generate_python

from harness import generate_harness

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "demo_avionics.yaml"
CFLAGS = ["-std=c99", "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", "-pedantic",
          "-Wconversion", "-Wshadow"]


@pytest.fixture(scope="session")
def example_icd():
    return load_icd(EXAMPLE)


def import_module_from(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def generated(example_icd, tmp_path_factory):
    """Generate C + Python for the example ICD; compile the C test harness."""
    cc = shutil.which("gcc") or shutil.which("cc")
    if cc is None:
        pytest.skip("no C compiler available")
    out = tmp_path_factory.mktemp("gen")
    (out / f"{example_icd.name}.h").write_text(generate_header(example_icd))
    (out / f"{example_icd.name}.c").write_text(generate_source(example_icd))
    (out / "harness.c").write_text(generate_harness(example_icd))
    (out / f"{example_icd.name}.py").write_text(generate_python(example_icd))
    exe = out / "harness"
    subprocess.run(
        [cc, *CFLAGS, "-o", str(exe), str(out / "harness.c"), str(out / f"{example_icd.name}.c"), "-lm"],
        check=True, capture_output=True, text=True,
    )
    module = import_module_from(out / f"{example_icd.name}.py", f"gen_{example_icd.name}")
    return {"exe": exe, "py": module, "dir": out}
