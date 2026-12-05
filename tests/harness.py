"""Generates a small C program used by the round-trip tests.

Usage of the compiled program:
    harness pack   <Message> <value> <value> ...   -> prints "<status> <hex>"
    harness unpack <Message> <hex>                  -> prints "<status>" then one value per line
Values are given and printed in field order. Doubles are printed with %.17g,
which round-trips IEEE-754 doubles exactly.
"""

from __future__ import annotations

from icdgen.gen_c import _c_int_type, _Names
from icdgen.model import Field, Icd, Message


def _assign(n: _Names, m: Message, f: Field, arg: str) -> str:
    target = f"m.{f.name}"
    if f.type == "bool":
        return f"{target} = (strtol({arg}, NULL, 10) != 0);"
    if f.type == "enum":
        return f"{target} = ({n.enum_type(m, f)})strtol({arg}, NULL, 10);"
    if f.is_scaled:
        return f"{target} = strtod({arg}, NULL);"
    if f.is_signed:
        return f"{target} = ({_c_int_type(f)})strtoll({arg}, NULL, 10);"
    return f"{target} = ({_c_int_type(f)})strtoull({arg}, NULL, 10);"


def _print(f: Field) -> str:
    v = f"m.{f.name}"
    if f.type in ("bool", "enum"):
        return f'printf("%d\\n", (int){v});'
    if f.is_scaled:
        return f'printf("%.17g\\n", {v});'
    if f.is_signed:
        return f'printf("%lld\\n", (long long){v});'
    return f'printf("%llu\\n", (unsigned long long){v});'


def generate_harness(icd: Icd) -> str:
    n = _Names(icd)
    out = [
        "#include <stdio.h>",
        "#include <stdlib.h>",
        "#include <string.h>",
        f'#include "{icd.name}.h"',
        "",
        "static int hex_to_bytes(const char *hex, uint8_t *buf, size_t len)",
        "{",
        "    size_t i;",
        "    if (strlen(hex) != 2u * len) { return -1; }",
        "    for (i = 0u; i < len; ++i) {",
        "        unsigned int byte;",
        '        if (sscanf(hex + 2u * i, "%2x", &byte) != 1) { return -1; }',
        "        buf[i] = (uint8_t)byte;",
        "    }",
        "    return 0;",
        "}",
        "",
        "int main(int argc, char **argv)",
        "{",
        "    if (argc < 3) { return 2; }",
    ]
    for m in icd.messages:
        name, mm = n.msg(m), n.msg_macro(m)
        out += [
            f'    if (strcmp(argv[2], "{m.name}") == 0) {{',
            f"        {name}_t m;",
            f"        uint8_t buf[{mm}_SIZE];",
            "        int st;",
            "        memset(&m, 0, sizeof m);",
            '        if (strcmp(argv[1], "pack") == 0) {',
            "            size_t i;",
            f"            if (argc != {3 + len(m.fields)}) {{ return 2; }}",
        ]
        out += [f"            {_assign(n, m, f, f'argv[{3 + i}]')}" for i, f in enumerate(m.fields)]
        out += [
            f"            st = (int){name}_pack(&m, buf, sizeof buf);",
            '            printf("%d ", st);',
            '            for (i = 0u; i < sizeof buf; ++i) { printf("%02x", buf[i]); }',
            '            printf("\\n");',
            "            return 0;",
            "        }",
            "        if (argc != 4 || hex_to_bytes(argv[3], buf, sizeof buf) != 0) { return 2; }",
            f"        st = (int){name}_unpack(buf, sizeof buf, &m);",
            '        printf("%d\\n", st);',
        ]
        out += [f"        {_print(f)}" for f in m.fields]
        out += ["        return 0;", "    }"]
    out += ["    return 2;", "}", ""]
    return "\n".join(out)
