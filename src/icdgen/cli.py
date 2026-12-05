"""Command line interface: ``icdgen validate`` and ``icdgen generate``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .errors import IcdError
from .gen_c import generate_header, generate_source
from .gen_docs import generate_markdown
from .gen_python import generate_python
from .model import Icd, load_icd
from .validate import validate


def _load_valid(path: str) -> Icd | None:
    try:
        icd = load_icd(path)
    except IcdError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return None
    issues = validate(icd)
    for issue in issues:
        print(issue, file=sys.stderr)
    if any(i.severity == "error" for i in issues):
        n = sum(i.severity == "error" for i in issues)
        print(f"{path}: {n} error(s)", file=sys.stderr)
        return None
    return icd


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {path}")


def cmd_validate(args: argparse.Namespace) -> int:
    status = 0
    for path in args.files:
        icd = _load_valid(path)
        if icd is None:
            status = 1
        else:
            fields = sum(len(m.fields) for m in icd.messages)
            print(f"{path}: OK ({len(icd.messages)} messages, {fields} fields)")
    return status


def cmd_generate(args: argparse.Namespace) -> int:
    c_dir = args.c or (Path(args.out) / "c" if args.out else None)
    py_dir = args.python or (Path(args.out) / "python" if args.out else None)
    docs_dir = args.docs or (Path(args.out) / "docs" if args.out else None)
    if not (c_dir or py_dir or docs_dir):
        print("nothing to generate: pass --out, --c, --python and/or --docs", file=sys.stderr)
        return 2
    icd = _load_valid(args.file)
    if icd is None:
        return 1
    if c_dir:
        _write(Path(c_dir) / f"{icd.name}.h", generate_header(icd))
        _write(Path(c_dir) / f"{icd.name}.c", generate_source(icd))
    if py_dir:
        _write(Path(py_dir) / f"{icd.name}.py", generate_python(icd))
    if docs_dir:
        _write(Path(docs_dir) / f"{icd.name}.md", generate_markdown(icd))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="icdgen", description="Interface Control Documents as code.")
    parser.add_argument("--version", action="version", version=f"icdgen {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="check one or more ICD files")
    p_val.add_argument("files", nargs="+", metavar="ICD.yaml")
    p_val.set_defaults(func=cmd_validate)

    p_gen = sub.add_parser("generate", help="generate C, Python and Markdown from an ICD")
    p_gen.add_argument("file", metavar="ICD.yaml")
    p_gen.add_argument("-o", "--out", help="output root (creates c/, python/ and docs/ inside)")
    p_gen.add_argument("--c", help="directory for the C header and source")
    p_gen.add_argument("--python", help="directory for the Python module")
    p_gen.add_argument("--docs", help="directory for the Markdown document")
    p_gen.set_defaults(func=cmd_generate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
