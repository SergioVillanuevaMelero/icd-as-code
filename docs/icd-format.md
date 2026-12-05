# ICD file format (v0.1)

```yaml
icd:
  name: my_system          # lower_snake_case, prefixes every generated symbol
  version: "1.2.0"         # free text, embedded in generated files
  description: Optional.

messages:
  - name: AirData          # CamelCase recommended
    id: 0x101              # unique, any non-negative integer (CAN ID, label, APID...)
    size: 8                # bytes
    description: Optional.
    fields:
      - name: pressure_altitude
        type: signed       # unsigned | signed | bool | enum
        bits: 18           # 1..64 (bool defaults to 1)
        start_bit: 0       # optional, defaults to right after the previous field
        scale: 0.5         # LSB value, default 1. Expressions allowed: 180/2**31
        bias: 0            # default 0
        unit: ft           # mandatory for unsigned/signed ("-" = dimensionless)
        min: -1000         # optional, defaults to the full raw range
        max: 50000
        description: Optional.

      - name: status
        type: enum
        bits: 2
        values: {NORMAL: 0, FAILURE: 3}
```

## Encoding rules

* **Bit order:** each message is a big-endian bit stream. Bit 0 is the most significant bit of
  byte 0; bit 8 is the MSB of byte 1. Field values are stored MSB first.
* **Signed fields** use two's complement.
* **Scaling:** `engineering = raw × scale + bias`.
* **Packing** rounds half up: `raw = floor((value − bias) / scale + 0.5)`.
* **Spare bits** (not covered by any field) are written as 0 and ignored on decode.

## Validation rules

| Rule | Checks |
|---|---|
| V001 | identifiers are valid and not C/Python keywords |
| V002 | no duplicate names |
| V003 | field width and placement inside the message |
| V004 | no overlapping fields |
| V005 | numeric fields have a unit |
| V006 | declared range is representable in the raw field |
| V007 | `min ≤ max`, integer limits for unscaled fields |
| V008 | enum values are unique and fit |
| V009 | message IDs are unique |
| V010 | scale is finite and > 0, scaled fields ≤ 53 bits |

## Generated API

For an ICD `my_system` with message `AirData`:

| C | Python |
|---|---|
| `my_system_air_data_t` struct | `AirData` dataclass |
| `my_system_air_data_pack(&msg, buf, len)` | `AirData(...).pack() -> bytes` |
| `my_system_air_data_unpack(buf, len, &msg)` | `AirData.unpack(data, strict=True)` |
| `MY_SYSTEM_AIR_DATA_ID`, `_SIZE` | `AirData.ID`, `AirData.SIZE` |
| status codes `MY_SYSTEM_OK`, `_ERR_RANGE`, ... | `IcdRangeError` |

Scaled fields are `double`/`float`; unscaled integers use the smallest fitting `intN_t`/`uintN_t`.
Compile C with floating-point contraction disabled (`-std=c99` or `-ffp-contract=off`) to keep
results bit-identical with Python.

## Revision comparison (`icdgen diff`)

| Change | Level |
|---|---|
| Message removed, ID or size changed | wire |
| Field removed, moved, resized or type changed | wire |
| LSB, bias or unit changed | wire |
| Range widened, narrowed or shifted | wire |
| Enumerator added, removed or value changed | wire |
| Field added in bits that were used before | wire |
| Message, field or enumerator renamed; ICD name changed | API |
| Message added; field added in previously spare bits | compatible |
| Description changed | documentation |

Adding an enumerator counts as wire-breaking because receivers generated from the old revision
report an unknown value as `ERR_ENUM`.
