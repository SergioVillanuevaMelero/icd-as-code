# Changelog

## [0.3.0] — 2026-12-07

### Added
- **ARINC 429 profile** (`profile: arinc429`): label (octal, bit-reversed by default), SDI as a
  field / fixed value / data bits, SSM enum for BNR, BCD or discrete words, odd parity.
  Fields can be placed with ARINC bit numbers (`arinc_bits: [13, 29]`).
  - C: `_pack_word` / `_unpack_word`, new status codes `ERR_LABEL` and `ERR_PARITY`.
  - Python: `to_word()` / `from_word()`, `IcdFrameError` (and the common base `IcdValueError`).
  - Docs: word layout table with ARINC bit numbers.
- **Little-endian layouts** (`byte_order: little`, Intel / CAN DBC convention).
- **BCD fields** (`type: bcd`), with invalid-digit detection on decode.
- Validation rules V011 (ambiguous ARINC labels) and V012 (ARINC word rules).
- `icdgen diff` reports byte order, profile, label, SDI and SSM type changes.
- Example ICDs `demo_a429.yaml` and `demo_can.yaml`; round-trip and fuzz tests now cover
  every message of every example.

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
