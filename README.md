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

## Repository layout

```
src/icdgen/          the tool: model, validator, generators, CLI
examples/            demo ICD, its generated output, and a C usage example
docs/                format reference and requirements with traceability
tests/               validator tests, C <-> Python round-trip and fuzz tests
```

## Roadmap

- [x] **v0.1:** YAML format, validator, C / Python / Markdown generators, round-trip tests, CI
- [ ] **v0.2:** ICD diff (`icdgen diff rev_b.yaml rev_c.yaml`): what changed between revisions and whether it breaks compatibility
- [ ] **v0.3:** ARINC 429 label profile (label, SDI, SSM, parity), little-endian layouts
- [ ] **v0.4:** Wireshark Lua dissector generator, CSV/telemetry decoding helper
- [ ] HTML export and ICD-wide consistency report

## License

Apache-2.0. The demo ICD and its scalings are fictional and for illustration only.
