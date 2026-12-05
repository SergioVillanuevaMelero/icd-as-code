"""Safe evaluation of numeric expressions used in ICD files.

Avionics scalings are often written as fractions of powers of two, e.g. a BNR
latitude LSB of ``180/2**31`` degrees. ICD authors may write such values as
strings; they are evaluated here with a tiny whitelist-based evaluator
(no names, no calls, no attribute access).
"""

from __future__ import annotations

import ast
import operator

from .errors import IcdError

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_MAX_EXPONENT = 128


def _eval(node: ast.AST, where: str) -> int | float:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval(node.left, where)
        right = _eval(node.right, where)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise IcdError(f"{where}: exponent {right} is too large")
        if isinstance(node.op, ast.Div) and right == 0:
            raise IcdError(f"{where}: division by zero")
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval(node.operand, where))
    raise IcdError(f"{where}: only numbers and + - * / ** are allowed in expressions")


def eval_number(value: object, where: str) -> int | float:
    """Return ``value`` as a number, evaluating it if it is an expression string."""
    if isinstance(value, bool):
        raise IcdError(f"{where}: expected a number, got a boolean")
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            tree = ast.parse(value.strip(), mode="eval")
        except SyntaxError as exc:
            raise IcdError(f"{where}: invalid expression {value!r}") from exc
        return _eval(tree.body, where)
    raise IcdError(f"{where}: expected a number or expression, got {type(value).__name__}")
