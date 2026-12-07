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
EXAMPLES = [EXAMPLE, ROOT / "examples" / "demo_a429.yaml", ROOT / "examples" / "demo_can.yaml"]
CFLAGS = ["-std=c99", "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", "-pedantic",
          "-Wconversion", "-Wshadow"]

# (icd path, message name) for every message of every example ICD
ALL_MESSAGES = [(path, m.name) for path in EXAMPLES for m in load_icd(path).messages]


def message_id(param) -> str:
    path, name = param
    return f"{path.stem}.{name}"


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
def build(tmp_path_factory):
    """Return a function that generates C + Python for an ICD and compiles the C test harness."""
    cc = shutil.which("gcc") or shutil.which("cc")
    cache: dict[Path, dict] = {}

    def _build(path: Path = EXAMPLE) -> dict:
        if cc is None:
            pytest.skip("no C compiler available")
        if path in cache:
            return cache[path]
        icd = load_icd(path)
        out = tmp_path_factory.mktemp(icd.name)
        (out / f"{icd.name}.h").write_text(generate_header(icd))
        (out / f"{icd.name}.c").write_text(generate_source(icd))
        (out / "harness.c").write_text(generate_harness(icd))
        (out / f"{icd.name}.py").write_text(generate_python(icd))
        exe = out / "harness"
        subprocess.run(
            [cc, *CFLAGS, "-o", str(exe), str(out / "harness.c"), str(out / f"{icd.name}.c"), "-lm"],
            check=True, capture_output=True, text=True,
        )
        module = import_module_from(out / f"{icd.name}.py", f"gen_{icd.name}")
        cache[path] = {"icd": icd, "exe": exe, "py": module, "dir": out}
        return cache[path]

    return _build


@pytest.fixture(scope="session")
def generated(build):
    return build(EXAMPLE)
