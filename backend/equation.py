"""
Safe evaluator for the parameter CSVs' "Equation" column.

Parameter CSVs get shared between users, so an equation must never be able to
run code. This walks the parsed expression and only allows arithmetic,
comparisons and a few numeric functions. Results, including int/float types,
match what Python's eval() gives for the same arithmetic.
"""

import ast
import operator
from functools import lru_cache

MAX_EXPONENT = 1000
MAX_BITS = 100_000


def _limited_pow(base, exponent):
    # Exact integer powers grow without limit and could freeze the app
    if abs(exponent) > MAX_EXPONENT or (
        isinstance(base, int) and base.bit_length() * abs(exponent) > MAX_BITS
    ):
        raise ValueError("power too large")
    return operator.pow(base, exponent)


_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: _limited_pow,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
}
_UNARY = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
    ast.Invert: operator.invert,
}
_COMPARE = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "pow": _limited_pow,
    "int": int,
    "float": float,
}


@lru_cache(maxsize=1024)
def _parse(equation):
    return ast.parse(equation, mode="eval").body


def evaluate(equation, names):
    """Evaluate an arithmetic equation using the values in names.

    Raises an exception for anything that is not plain arithmetic.
    """
    return _eval(_parse(equation), names)


def _eval(node, names):
    kind = type(node)
    if kind is ast.Constant and type(node.value) in (int, float):
        return node.value
    if kind is ast.Name:
        return names[node.id]
    if kind is ast.BinOp:
        left, right = _eval(node.left, names), _eval(node.right, names)
        if type(node.op) is ast.LShift and right > MAX_EXPONENT:
            raise ValueError("shift too large")
        return _BINARY[type(node.op)](left, right)
    if kind is ast.UnaryOp:
        return _UNARY[type(node.op)](_eval(node.operand, names))
    if kind is ast.IfExp:
        return _eval(node.body if _eval(node.test, names) else node.orelse, names)
    if kind is ast.BoolOp:
        stop_on = isinstance(node.op, ast.Or)
        for operand in node.values:
            result = _eval(operand, names)
            if bool(result) is stop_on:
                break
        return result
    if kind is ast.Compare:
        left = _eval(node.left, names)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval(comparator, names)
            result = _COMPARE[type(op)](left, right)
            if not result:
                break
            left = right
        return result
    if kind is ast.Call and type(node.func) is ast.Name and not node.keywords:
        function = _FUNCTIONS[node.func.id]
        return function(*(_eval(arg, names) for arg in node.args))
    raise ValueError("unsupported expression in equation")
