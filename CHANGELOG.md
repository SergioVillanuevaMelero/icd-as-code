# Changelog

## [0.1.0] — 2026-12-05

### Added
- YAML ICD format with unsigned, signed, bool and enum fields, scaling, bias, ranges and units.
- Arithmetic expressions for scalings (e.g. `180/2**31`).
- Validator with rules V001–V010.
- Generators: C99 header + source, self-contained Python module, Markdown documentation.
- C ↔ Python round-trip and fuzz tests; GitHub Actions CI on Python 3.10–3.13 with gcc/clang.
