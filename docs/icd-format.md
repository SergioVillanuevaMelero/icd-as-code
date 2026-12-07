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
    byte_order: big        # big (default, MSB first) | little (Intel / CAN DBC)
    description: Optional.
    fields:
      - name: pressure_altitude
        type: signed       # unsigned | signed | bool | enum | bcd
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

## ARINC 429 words

```yaml
  - name: ComputedAirspeed
    profile: arinc429
    label: "206"            # octal, quoted (YAML would otherwise read 0206 oddly)
    label_encoding: reversed  # default: ARINC bit 1 = label MSB, as transmitted; "direct" = as-is
    sdi: 1                  # 0..3 fixed (written and checked) | field (default) | data
    ssm_type: bnr           # bnr (default) | bcd | discrete
    # id defaults to the label (+ fixed SDI << 8); size is always 4
    fields:
      - name: cas
        type: signed
        arinc_bits: [15, 29]  # ARINC bit numbers 1..32 (or start_bit/bits on the stream)
        scale: 0.0625
        unit: kt
```

* The word is a little-endian stream in which stream bit k is ARINC bit k+1. Read as a
  little-endian `uint32`, ARINC bit n is bit n-1 of the word.
* The profile adds the label (bits 1–8), the SDI (9–10) as a field or a fixed value, an `ssm`
  enum field (30–31) and odd parity (32). Data fields start at ARINC bit 11 by default
  (bit 9 with `sdi: data`).
* BNR data: declare a `signed` field ending at ARINC bit 29, the sign bit.
* SSM enumerators: BNR `FAILURE_WARNING=0, NO_COMPUTED_DATA=1, FUNCTIONAL_TEST=2,
  NORMAL_OPERATION=3`; BCD `PLUS=0, ..., MINUS=3`; discrete `NORMAL_OPERATION=0, ...,
  FAILURE_WARNING=3`.
* Decoding reports a wrong label or fixed SDI (`ERR_LABEL` / `IcdFrameError`) and parity
  errors (`ERR_PARITY` / `IcdFrameError`). The C code also gets `_pack_word` /
  `_unpack_word`, and Python gets `to_word()` / `from_word()`.

## BCD fields

`type: bcd` stores the (scaled) value as decimal digits, 4 bits each, least significant digit
in the lowest bits. The top digit may be narrower: a 6-bit BCD field holds 0..39. Invalid
digits (> 9) are reported on decode.

## Encoding rules

* **Bit order, big-endian (default):** bit 0 is the most significant bit of byte 0 and bit 8
  is the MSB of byte 1. `start_bit` is the field's MSB, and values are stored MSB first.
* **Bit order, little-endian:** bit 0 is the least significant bit of byte 0 and bit 8 is the
  LSB of byte 1. `start_bit` is the field's LSB, and values are stored LSB first (Intel / CAN DBC).
* In both, a field occupies stream bits `start_bit .. start_bit + bits - 1`, and fields
  without `start_bit` follow the previous field.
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
| V011 | ARINC 429 words sharing a label have fixed, distinct SDIs |
| V012 | ARINC 429 label within 000–377 octal, size 4, fixed SDI 0–3 |

## Generated API

For an ICD `my_system` with message `AirData`:

| C | Python |
|---|---|
| `my_system_air_data_t` struct | `AirData` dataclass |
| `my_system_air_data_pack(&msg, buf, len)` | `AirData(...).pack() -> bytes` |
| `my_system_air_data_unpack(buf, len, &msg)` | `AirData.unpack(data, strict=True)` |
| `MY_SYSTEM_AIR_DATA_ID`, `_SIZE` | `AirData.ID`, `AirData.SIZE` |
| status codes `MY_SYSTEM_OK`, `_ERR_RANGE`, `_ERR_ENUM`, `_ERR_LABEL`, `_ERR_PARITY` | `IcdRangeError`, `IcdFrameError` (both `IcdValueError`) |
| ARINC 429: `..._pack_word(&msg, &word)`, `..._unpack_word(word, &msg)` | `to_word()`, `from_word(word)` |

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
| Byte order, profile, ARINC label, label encoding, SDI or SSM type changed | wire |
| Message, field or enumerator renamed; ICD name changed | API |
| Message added; field added in previously spare bits | compatible |
| Description changed | documentation |

Adding an enumerator counts as wire-breaking because receivers generated from the old revision
report an unknown value as `ERR_ENUM`.
