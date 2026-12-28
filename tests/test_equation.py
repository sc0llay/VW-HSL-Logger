import csv
import glob
import math
import os
import random
import time

import pytest

from backend.equation import evaluate

CONFIGS = os.path.join(os.path.dirname(__file__), "..", "configs", "*.csv")
NAMES = ["x", "map", "amb_press", "air", "rpm", "stft", "ltft", "tq", "hp"]


def shipped_equations():
    found = set()
    for path in glob.glob(CONFIGS):
        with open(path, encoding="utf-8") as f:
            found |= {row["Equation"].strip().lower() for row in csv.DictReader(f)}
    return sorted(found)


def outcome(function, equation, names):
    try:
        return repr(round(function(equation, dict(names)), 2))
    except Exception:
        return "error"


EXTRA = [
    "-x ** 2",
    "x // 7 % 3",
    "x if x > 5 else 0",
    "min(x, rpm, 3)",
    "abs(-x) + round(1.26, 1)",
    "x > 1 and rpm < 5",
    "not x",
    "0 < x < 9",
    "int(x) ^ 3",
    "true",
    "missing + 1",
    "x +",
]


@pytest.mark.parametrize("equation", shipped_equations() + EXTRA)
def test_matches_python(equation):
    rng = random.Random(equation)
    for _ in range(300):
        integer, number = rng.randint(-(2**31), 2**32), rng.uniform(-1e6, 1e6)
        choices = [0, 1, -1, integer, number, math.nan, math.inf]
        names = {n: rng.choice(choices) for n in NAMES}
        assert outcome(evaluate, equation, names) == outcome(eval, equation, names)


@pytest.mark.parametrize(
    "equation",
    [
        "__import__('os').system('true')",
        "x.__class__",
        "(lambda: 1)()",
        "[i for i in (1, 2)]",
        "'a' * 3",
        "print(1)",
        "min(*[1, 2])",
        "x[0]",
        "9 ** 9 ** 9",
        "((9 ** 1000) ** 1000) ** 1000",
        "pow(9 ** 999, 999)",
        "1 << 10 ** 9",
    ],
)
def test_rejects_code_and_huge_powers(equation):
    started = time.monotonic()
    with pytest.raises(Exception):  # noqa: B017
        evaluate(equation, {"x": 1})
    assert time.monotonic() - started < 1
