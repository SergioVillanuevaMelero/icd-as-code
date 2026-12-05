"""C <-> Python round-trip tests (REQ-GEN-004).

For every message of the example ICD, the same engineering values are packed
by the generated C code and by the generated Python module; the bytes must be
identical, and both decoders must return identical values.
"""

from __future__ import annotations

import random
import subprocess

import pytest

from icdgen.model import Field, Message

STATUS_OK, STATUS_RANGE, STATUS_ENUM = 0, -3, -4


def run(exe, *args: str) -> list[str]:
    res = subprocess.run([str(exe), *args], capture_output=True, text=True, check=True)
    return res.stdout.split()


def candidates(f: Field, rng: random.Random) -> list:
    if f.type == "bool":
        return [False, True]
    if f.type == "enum":
        return list(f.values.values())
    lo, hi = f.phys_min, f.phys_max
    if f.is_scaled:
        vals = [float(lo), float(hi), (lo + hi) / 2, f.decode(f.enc_raw_min + 1)]
        vals += [rng.uniform(lo, hi) for _ in range(4)]
        return [v for v in vals if lo <= v <= hi]
    return [int(lo), int(hi), (int(lo) + int(hi)) // 2] + [rng.randint(int(lo), int(hi)) for _ in range(4)]


def vectors(m: Message, rng: random.Random, n_random: int = 25) -> list[list]:
    cands = [candidates(f, rng) for f in m.fields]
    longest = max(len(c) for c in cands)
    vecs = [[c[(k + i) % len(c)] for i, c in enumerate(cands)] for k in range(longest)]
    vecs += [[rng.choice(c) for c in cands] for _ in range(n_random)]
    return vecs


def to_arg(f: Field, v) -> str:
    if f.type in ("bool", "enum"):
        return str(int(v))
    return repr(float(v)) if f.is_scaled else str(int(v))


def from_c(f: Field, text: str):
    if f.type == "bool":
        return text != "0"
    if f.type == "enum" or not f.is_scaled:
        return int(text)
    return float(text)


def py_message(py, m: Message, values: list):
    cls = getattr(py, m.name)
    kwargs = {}
    for f, v in zip(m.fields, values):
        if f.type == "enum":
            enum_cls = type(getattr(cls, "__dataclass_fields__")[f.name].default)
            v = enum_cls(v)
        kwargs[f.name] = v
    return cls(**kwargs)


@pytest.fixture(params=["AirData", "NavPosition", "EngineStatus"])
def message(request, example_icd) -> Message:
    return next(m for m in example_icd.messages if m.name == request.param)


def test_pack_bytes_identical_and_unpack_values_identical(generated, message):
    rng = random.Random(f"roundtrip-{message.name}")
    exe, py = generated["exe"], generated["py"]
    for values in vectors(message, rng):
        status, c_hex = run(exe, "pack", message.name, *[to_arg(f, v) for f, v in zip(message.fields, values)])
        assert int(status) == STATUS_OK, values
        py_bytes = py_message(py, message, values).pack()
        assert py_bytes.hex() == c_hex, f"C/Python byte mismatch for {values}"

        c_out = run(exe, "unpack", message.name, c_hex)
        assert int(c_out[0]) == STATUS_OK
        decoded = getattr(py, message.name).unpack(py_bytes)
        for f, text in zip(message.fields, c_out[1:]):
            assert from_c(f, text) == getattr(decoded, f.name), f.name
            # quantisation error never exceeds half an LSB
            if f.is_scaled:
                original = values[message.fields.index(f)]
                assert abs(getattr(decoded, f.name) - original) <= f.scale / 2 * (1 + 1e-9)


def test_random_bytes_decode_identically(generated, message):
    """Arbitrary input bytes (as received from a faulty LRU) decode the same way in C and Python."""
    rng = random.Random(f"fuzz-{message.name}")
    exe, py = generated["exe"], generated["py"]
    cls = getattr(py, message.name)
    for _ in range(60):
        data = bytes(rng.getrandbits(8) for _ in range(message.size))
        c_out = run(exe, "unpack", message.name, data.hex())
        c_status = int(c_out[0])
        try:
            cls.unpack(data)
            py_ok = True
        except py.IcdRangeError:
            py_ok = False
        assert (c_status == STATUS_OK) == py_ok
        assert c_status in (STATUS_OK, STATUS_RANGE, STATUS_ENUM)
        lenient = cls.unpack(data, strict=False)
        for f, text in zip(message.fields, c_out[1:]):
            assert from_c(f, text) == getattr(lenient, f.name), f.name


def test_out_of_range_is_rejected_by_both(generated, example_icd):
    exe, py = generated["exe"], generated["py"]
    msg = next(m for m in example_icd.messages if m.name == "AirData")
    base = [0.0, 100.0, 0.5, 15.0, 0, 1, 1]
    too_high = list(base)
    too_high[0] = 50000.5  # pressure_altitude max is 50000 ft
    status, _ = run(exe, "pack", "AirData", *[to_arg(f, v) for f, v in zip(msg.fields, too_high)])
    assert int(status) == STATUS_RANGE
    with pytest.raises(py.IcdRangeError):
        py_message(py, msg, too_high).pack()

    bad_enum = list(base)
    bad_enum[4] = 7  # does not fit / not declared
    status, _ = run(exe, "pack", "AirData", *[to_arg(f, v) for f, v in zip(msg.fields, bad_enum)])
    assert int(status) == STATUS_ENUM


def test_known_vector(generated):
    """A hand-checked encoding guards against both generators drifting together."""
    py = generated["py"]
    msg = py.EngineStatus(engine_index=2, n1=100.0, egt=650, oil_temp=90.0, fuel_flow=1200.0,
                          running=True, fire_warning=False)
    # engine_index=2 (2b) n1=1000 (11b) egt=650 (11b) oil=140 (8b) ff=300 (12b) run=1 fire=0 spare=00
    bits = f"{2:02b}{1000:011b}{650:011b}{140:08b}{300:012b}10" + "00"
    assert msg.pack() == int(bits, 2).to_bytes(6, "big")
    status, c_hex = run(generated["exe"], "pack", "EngineStatus", "2", "100.0", "650", "90.0", "1200.0", "1", "0")
    assert int(status) == STATUS_OK and c_hex == msg.pack().hex()
