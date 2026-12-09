"""JavaScript-compatible number helpers.

The rule engine was first written in TypeScript and its texts (diagnoses, reasoning, drafts) must read the same
in Python. JavaScript rounds in two different ways, and both are reproduced here exactly:

- ``Number.prototype.toFixed`` rounds the exact binary value, half away from zero: ``(1.005).toFixed(2) == "1.00"``.
- ``Intl.NumberFormat`` rounds the shortest decimal form of the number, half away from zero:
  ``1.005`` formats as ``1.01``. A negative number that rounds to zero keeps its sign (``-0``).
"""

import math
from decimal import ROUND_HALF_UP, Decimal

EPS = 1e-9


def js_round(x: float) -> int:
    """``Math.round``: halves round towards +infinity (``Math.round(-2.5) == -2``)."""
    r = math.floor(x)
    return r + 1 if x - r >= 0.5 else r


def round2(n: float) -> float:
    """``Math.round(n * 100) / 100``."""
    return js_round(n * 100) / 100


def js_div(a: float, b: float) -> float:
    """Division with JavaScript semantics for a zero divisor (Infinity or NaN instead of an exception)."""
    if b == 0:
        if a == 0 or math.isnan(a):
            return math.nan
        return math.inf if (a > 0) == (math.copysign(1.0, b) > 0) else -math.inf
    return a / b


def is_negative(x: float) -> bool:
    """True for negative numbers and for negative zero."""
    return x < 0 or (x == 0 and math.copysign(1.0, x) < 0)


def to_fixed(x: float, digits: int) -> str:
    """``Number.prototype.toFixed``."""
    sign = "-" if x < 0 else ""  # toFixed prints -0 as "0"
    q = Decimal(abs(x)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return sign + format(q, "f")


def intl_decimal(x: float, min_frac: int, max_frac: int, grouping: bool = True) -> str:
    """Digits as ``Intl.NumberFormat('en-US')`` prints them (without the sign)."""
    q = Decimal(repr(abs(x))).quantize(Decimal(1).scaleb(-max_frac), rounding=ROUND_HALF_UP)
    whole, _, frac = format(q, "f").partition(".")
    while len(frac) > min_frac and frac.endswith("0"):
        frac = frac[:-1]
    whole = f"{int(whole):,}" if grouping else str(int(whole))
    return f"{whole}.{frac}" if frac else whole


def js_str(x: float | int) -> str:
    """``String(number)`` for the values the engine prints (settings, counts, percentages)."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x.is_integer() and abs(x) < 1e21:
        return str(int(x))
    r = repr(x)
    if "e" in r:
        mantissa, exp = r.split("e")
        e = int(exp)
        return f"{mantissa}e{'+' if e > 0 else '-'}{abs(e)}"
    return r
