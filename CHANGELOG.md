# Changelog

## [0.2.0] — 2026-12-05

### Added
- `icdgen diff OLD NEW`: compares two ICD revisions and classifies each change as wire-breaking,
  API-breaking, compatible or documentation-only.
  - Detects renamed messages, fields and enumerators, and changed message IDs.
  - Explains range changes (widened / narrowed / shifted) in terms of sender/receiver impact.
  - Works out the required semantic-version bump; `--check-version` fails if the bump is too small.
  - Text and Markdown reports; `--fail-on LEVEL` for CI gating.
  - Inputs can be files or git references (`main:icd.yaml`).
- Example revision `examples/revisions/demo_avionics_2.0.0.yaml` with its committed diff report.
- "ICD review" GitHub Actions workflow that publishes the diff report on pull requests.

### Changed
- A clear error when YAML reads an unquoted enumerator such as `ON`/`OFF` as a boolean.

## [0.1.0] — 2026-12-05

### Added
- YAML ICD format with unsigned, signed, bool and enum fields, scaling, bias, ranges and units.
- Arithmetic expressions for scalings (e.g. `180/2**31`).
- Validator with rules V001–V010.
- Generators: C99 header + source, self-contained Python module, Markdown documentation.
- C ↔ Python round-trip and fuzz tests; GitHub Actions CI on Python 3.10–3.13 with gcc/clang.
