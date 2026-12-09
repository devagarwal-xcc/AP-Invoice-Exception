"""Number/date formatting that matches the web app's JavaScript output (Intl, toFixed, Math.round),
so messages and drafts generated on the server read exactly as the prototype's did."""
import math
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

FX = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27}
SYMBOL = {"USD": "$", "EUR": "€", "GBP": "£"}
HOUR = 3_600_000
DAY = 24 * HOUR


def js_round(x: float) -> int:
    return math.floor(x + 0.5)


def round2(n: float) -> float:
    return js_round(n * 100) / 100


def to_usd(amount: float, currency: str) -> float:
    return amount * FX[currency]


def to_fixed(x: float, digits: int) -> str:
    """JavaScript Number.prototype.toFixed (round half up on the exact binary value)."""
    if math.isinf(x) or math.isnan(x):
        return "Infinity" if x > 0 else ("-Infinity" if x < 0 else "NaN")
    d = Decimal(abs(x)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return ("-" if x < 0 else "") + f"{d:f}"


def _group(s: str) -> str:
    neg = s.startswith("-")
    whole, _, frac = s.lstrip("-").partition(".")
    whole = f"{int(whole):,}"
    return ("-" if neg else "") + whole + ("." + frac if frac else "")


def fmt_money(amount: float, currency: str = "USD", no_cents: bool = False) -> str:
    digits = 0 if no_cents else 2
    s = _group(to_fixed(abs(amount), digits))
    return ("-" if amount < 0 and float(s.replace(",", "")) != 0 else "") + SYMBOL[currency] + s


def fmt_unit(amount: float, currency: str) -> str:
    digits = 3 if abs(amount * 100 - js_round(amount * 100)) > 1e-6 else 2
    s = to_fixed(abs(amount), digits)
    if digits == 3 and s.endswith("0"):
        s = s[:-1]
    return ("-" if amount < 0 else "") + SYMBOL[currency] + _group(s)


def fmt_num(n: float, digits: int = 0) -> str:
    return _group(to_fixed(n, digits))


def fmt_pct(n: float, digits: int = 1, signed: bool = True) -> str:
    return f"{'+' if signed and n > 0 else ''}{to_fixed(n, digits)}%"


def fmt_date(ts: float) -> str:
    d = datetime.fromtimestamp(ts / 1000, timezone.utc)
    return f"{d:%b} {d.day}, {d.year}"
