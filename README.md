# icd-as-code

[![CI](https://github.com/SergioVillanuevaMelero/icd-as-code/actions/workflows/ci.yml/badge.svg)](https://github.com/SergioVillanuevaMelero/icd-as-code/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**Interface Control Documents as code.** Define the messages exchanged between systems once,
in a YAML file under version control, and let `icdgen` validate it and generate everything
else from it: C structs with pack/unpack functions, a Python decoder, and the human-readable ICD.

## Why

In avionics and embedded systems integration, the ICD is the contract between teams. Too often
it lives in a Word or Excel file, and every team hand-codes its own encoder and decoder from it.
The result: scaling typos, swapped bit positions, off-by-one LSBs and ranges that cannot actually
be transmitted. These problems tend to show up late, on the integration rig.

`icdgen` makes the ICD the **single source of truth**:

```
                      ┌──► C99 header + source   (embedded side)
 demo_avionics.yaml ──┼──► Python module          (test benches, ground tools, analysis)
   (reviewed in PRs)  └──► Markdown ICD           (the document people read)
```

* **Validation before code generation.** Overlapping fields, ranges that don't fit the
  raw bits, missing units, duplicate IDs: [10 rules](docs/icd-format.md#validation-rules),
  each with a stable ID.
* **Identical behaviour in C and Python.** The test suite packs the same values with both
  generated implementations and requires byte-for-byte identical output. It also fuzzes both
  decoders with random frames.
* **Embedded-friendly C.** C99, no dynamic memory, no dependencies beyond the standard
  library. Range-checked on pack, and decode errors are reported on unpack. Compiles cleanly
  with `-Wall -Wextra -Wconversion -Werror` on gcc and clang.
* **Revision control for interfaces.** `icdgen diff` compares two ICD revisions, sorts every
  change into wire-breaking, API-breaking, compatible or documentation-only, and checks that the
  version bump matches. It can run as a gate on pull requests.
* **Traceable.** Every requirement in [docs/requirements.md](docs/requirements.md) maps to
  its implementation and to the tests that verify it.

## Quick start

```bash
pip install -e ".[dev]"

icdgen validate examples/demo_avionics.yaml
icdgen generate examples/demo_avionics.yaml -o out/
pytest
```

## Example

```yaml
icd:
  name: demo_avionics
  version: "1.0.0"

messages:
  - name: NavPosition
    id: 0x102
    size: 12
    fields:
      - name: latitude
        type: signed
        bits: 32
        scale: 180/2**31      # BNR-style LSB, expressions allowed
        unit: deg
        min: -90
        max: 90
      - name: nav_mode
        type: enum
        bits: 3
        values: {NONE: 0, GPS: 1, IRS: 2, GPS_IRS: 3}
      - name: position_valid
        type: bool
```

If you set `max: 180` on a longitude with that scaling, validation fails before any code exists:

```
ERROR V006 NavPosition.longitude (line 76): max 180 encodes to raw 2147483648, outside the
32-bit signed range [-2147483648, 2147483647] (representable: -180 .. 179.9999999)
```

Generated C:

```c
demo_avionics_nav_position_t pos = { .latitude = 40.4168, .longitude = -3.7038,
                                     .nav_mode = DEMO_AVIONICS_NAV_POSITION_NAV_MODE_GPS };
uint8_t frame[DEMO_AVIONICS_NAV_POSITION_SIZE];
if (demo_avionics_nav_position_pack(&pos, frame, sizeof frame) != DEMO_AVIONICS_OK) { /* ... */ }
```

Generated Python:

```python
from demo_avionics import NavPosition
msg = NavPosition.unpack(frame)
print(msg.latitude, msg.nav_mode.name)
```

The full output for the demo ICD is committed in [`examples/generated/`](examples/generated/).
The [rendered ICD](examples/generated/docs/demo_avionics.md) shows the generated document.

## Comparing revisions: `icdgen diff`

ICDs change all the time during development, and the question integrators keep asking is: *does
this change break the other side?* `icdgen diff` answers it:

```bash
icdgen diff examples/demo_avionics.yaml examples/revisions/demo_avionics_2.0.0.yaml
```

```
ICD demo_avionics: 1.0.0 (demo_avionics.yaml) -> 2.0.0 (demo_avionics_2.0.0.yaml)
Summary: 3 BREAKING (wire), 2 BREAKING (API), 2 compatible, 1 documentation
Required version bump: major

BREAKING (wire)  AirData.mach: range 0..1 -> 0..1.2 widened; old receivers will reject the new values
BREAKING (wire)  NavPosition.ground_speed: LSB changed 0.5 -> 1; the same raw value now decodes to a different value
BREAKING (wire)  NavPosition.nav_mode: enumerator SBAS = 5 added; receivers built on the old revision will report it as an invalid value
BREAKING (API)   AirData.status: enumerator FUNCTIONAL_TEST renamed to TEST (value 2)
BREAKING (API)   EngineStatus.exhaust_gas_temp: field renamed from 'egt'
compatible       AirData.pitot_heat_on: field added in previously spare bit 58
compatible       FuelQuantity: message 0x220 added (4 bytes, 3 fields)
documentation    EngineStatus.n1: description changed
```

| Level | Meaning | Version bump |
|---|---|---|
| **wire** | A sender on one revision and a receiver on the other disagree on the bytes or their meaning | major |
| **API** | Bytes unchanged, but generated code is renamed (fields, messages, enumerators) | major |
| **compatible** | New messages, or new fields in previously spare bits | minor |
| **documentation** | Descriptions only | patch |

Useful options:

* `-f markdown -o report.md`: a report ready for a pull request, a release note or a
  change board ([example](examples/revisions/diff_1.0.0_to_2.0.0.md)).
* `--fail-on wire`: exit with status 1 if anything wire-breaking changed.
* `--check-version`: exit with status 1 if the `icd.version` bump is too small for the changes.
* Either argument can be a git reference: `icdgen diff v1.0.0:icd/system.yaml icd/system.yaml`.

The [ICD review workflow](.github/workflows/icd-review.yml) runs this on every pull request
that touches the ICD and publishes the report in the job summary.

## Repository layout

```
src/icdgen/          the tool: model, validator, generators, CLI
examples/            demo ICD, its generated output, a C usage example and a 2.0.0 revision
docs/                format reference and requirements with traceability
tests/               validator tests, C <-> Python round-trip and fuzz tests
```

## Roadmap

- [x] **v0.1:** YAML format, validator, C / Python / Markdown generators, round-trip tests, CI
- [x] **v0.2:** `icdgen diff`: classified change reports, semantic-version check, git references, PR workflow
- [ ] **v0.3:** ARINC 429 label profile (label, SDI, SSM, parity), little-endian layouts
- [ ] **v0.4:** Wireshark Lua dissector generator, CSV/telemetry decoding helper
- [ ] HTML export and ICD-wide consistency report

## License

Apache-2.0. The demo ICD and its scalings are fictional and for illustration only.
