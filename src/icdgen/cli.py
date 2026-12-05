"""Command line interface: ``icdgen validate`` and ``icdgen generate``."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from . import __version__
from .diff import LEVELS, diff_icds, format_markdown, format_text
from .errors import IcdError
from .gen_c import generate_header, generate_source
from .gen_docs import generate_markdown
from .gen_python import generate_python
from .model import Icd, load_icd, parse_icd
from .validate import validate


def load_spec(spec: str) -> Icd:
    """Load an ICD from a file path or from git as ``REF:PATH`` (e.g. ``main:icd.yaml``)."""
    if Path(spec).exists() or ":" not in spec:
        return load_icd(spec)
    ref, path = spec.split(":", 1)
    try:
        res = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True,
                             encoding="utf-8", check=False)
    except OSError as exc:
        raise IcdError(f"cannot run git to read {spec}: {exc}") from exc
    if res.returncode != 0:
        raise IcdError(f"cannot read {spec} from git: {res.stderr.strip()}")
    return parse_icd(res.stdout, source=spec)


def _load_valid(path: str) -> Icd | None:
    try:
        icd = load_spec(path)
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


def cmd_diff(args: argparse.Namespace) -> int:
    old, new = _load_valid(args.old), _load_valid(args.new)
    if old is None or new is None:
        return 2
    result = diff_icds(old, new)
    report = format_markdown(result) if args.format == "markdown" else format_text(result)
    if args.output:
        _write(Path(args.output), report)
    else:
        sys.stdout.write(report)
    status = 0
    if args.fail_on != "never" and result.worst is not None:
        if LEVELS.index(result.worst) <= LEVELS.index(args.fail_on):
            print(f"failing: found changes at level '{result.worst}' (--fail-on {args.fail_on})",
                  file=sys.stderr)
            status = 1
    if args.check_version and result.version_note:
        print(f"failing: {result.version_note}", file=sys.stderr)
        status = 1
    return status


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

    p_diff = sub.add_parser(
        "diff",
        help="compare two ICD revisions and classify the changes",
        description="Compare two ICD revisions. Each argument is a file or a git REF:PATH "
                    "(e.g. main:icd/system.yaml or v1.0.0:icd/system.yaml).",
    )
    p_diff.add_argument("old", metavar="OLD")
    p_diff.add_argument("new", metavar="NEW")
    p_diff.add_argument("-f", "--format", choices=("text", "markdown"), default="text")
    p_diff.add_argument("-o", "--output", help="write the report to a file instead of stdout")
    p_diff.add_argument("--fail-on", choices=(*LEVELS, "never"), default="never",
                        help="exit with status 1 if there are changes at this level or worse "
                             "(wire > api > compatible > doc)")
    p_diff.add_argument("--check-version", action="store_true",
                        help="exit with status 1 if the version bump is smaller than the changes require")
    p_diff.set_defaults(func=cmd_diff)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
