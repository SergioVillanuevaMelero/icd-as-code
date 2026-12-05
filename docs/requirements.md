# icdgen — Software Requirements (v0.1)

Each requirement has a stable ID and traces to the code and to the tests that verify it.
Validation rule IDs (`V0xx`) appear in every validator message, so a review finding can be
linked back to the rule that raised it.

## Input format

| ID | Requirement | Implementation | Verification |
|---|---|---|---|
| REQ-FMT-001 | The tool shall read an ICD from a YAML file with an `icd` header (name, version) and a non-empty list of `messages`. | `model.parse_icd` | `test_validate.py::test_structural_errors_raise` |
| REQ-FMT-002 | Each field shall have a type (`unsigned`, `signed`, `bool`, `enum`) and a width in bits; `start_bit` is optional and defaults to the bit after the previous field. | `model._parse_field` | `test_fields_are_placed_sequentially_by_default` |
| REQ-FMT-003 | Numeric parameters may be written as arithmetic expressions (`180/2**31`). Only numbers and `+ - * / **` are accepted. | `expr.eval_number` | `test_expr_and_cli.py::test_expressions`, `test_rejected_expressions` |
| REQ-FMT-004 | Unknown keys shall be rejected so that typos are not silently ignored. | `model._check_keys` | `test_structural_errors_raise[...unknown key]` |

## Validation

| ID | Rule | Requirement | Verification |
|---|---|---|---|
| REQ-VAL-001 | V001 | ICD, message, field and enumerator names shall be valid C/Python identifiers and not reserved words. | `test_v001_bad_identifiers` |
| REQ-VAL-002 | V002 | Field names shall be unique within a message; message names shall be unique once converted to snake_case. | `test_v002_duplicate_field` |
| REQ-VAL-003 | V003 | Fields shall be 1–64 bits (bool: 1, enum: ≤ 31) and lie entirely inside the message. | `test_v003_*` |
| REQ-VAL-004 | V004 | Fields shall not overlap. | `test_v004_overlap` |
| REQ-VAL-005 | V005 | Every numeric field shall declare a unit (`-` for dimensionless). | `test_v005_missing_unit` |
| REQ-VAL-006 | V006 | The declared engineering range shall be representable in the raw field after scaling and rounding. | `test_v006_*` |
| REQ-VAL-007 | V007 | `min` shall not exceed `max`; unscaled fields shall have integer limits. | `test_v007_*` |
| REQ-VAL-008 | V008 | Enumerator values shall be unique and fit in the field width. | `test_v008_enum_problems` |
| REQ-VAL-009 | V009 | Message IDs shall be unique and non-negative. | `test_v009_duplicate_message_id` |
| REQ-VAL-010 | V010 | Scale shall be finite and > 0; scaled fields shall not exceed 53 bits. | `test_v010_bad_scale` |
| REQ-VAL-011 | — | Code generation shall be refused for an ICD with validation errors. | `test_cli_validate_reports_errors` |

## Code generation

| ID | Requirement | Implementation | Verification |
|---|---|---|---|
| REQ-GEN-001 | The tool shall generate a C99 header and source per ICD, with no dynamic memory and no dependencies beyond the C standard library. | `gen_c` | CI strict compile (gcc, clang, g++ header check) |
| REQ-GEN-002 | Generated pack functions shall reject values outside the declared range or not declared as enumerators, and shall write spare bits as 0. | `gen_c`, `gen_python` | `test_out_of_range_is_rejected_by_both`, `test_known_vector` |
| REQ-GEN-003 | Generated unpack functions shall decode every field and report out-of-range or undeclared enum values. | `gen_c`, `gen_python` | `test_random_bytes_decode_identically` |
| REQ-GEN-004 | Generated C and Python shall produce identical bytes for identical engineering values and decode identically. | both generators | `test_pack_bytes_identical_and_unpack_values_identical` |
| REQ-GEN-005 | The tool shall generate a Markdown description of every message, including scaling, ranges and a bit layout. | `gen_docs` | `test_committed_example_output_is_up_to_date` |
| REQ-GEN-006 | Quantisation error introduced by pack/unpack shall not exceed half an LSB. | round-half-up encoding | `test_pack_bytes_identical_and_unpack_values_identical` |
