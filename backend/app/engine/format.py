"""Money, number and percent formatting (mirrors frontend/src/agent/format.ts)."""

from datetime import datetime

from app.engine.numbers import intl_decimal, is_negative, js_round, to_fixed

FX: dict[str, float] = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27}
CURRENCY_SYMBOL: dict[str, str] = {"USD": "$", "EUR": "€", "GBP": "£"}

HOUR = 3_600_000  # milliseconds, like the frontend's timestamps
DAY = 24 * HOUR

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def to_usd(amount: float, currency: str) -> float:
    return amount * FX[currency]


def fmt_money(amount: float, currency: str = "USD", no_cents: bool = False) -> str:
    digits = 0 if no_cents else 2
    sign = "-" if is_negative(amount) else ""
    return f"{sign}{CURRENCY_SYMBOL[currency]}{intl_decimal(amount, digits, digits)}"


def fmt_unit(amount: float, currency: str) -> str:
    """Unit prices: 3 decimals when the price has fractions of a cent, otherwise 2."""
    digits = 3 if abs(amount * 100 - js_round(amount * 100)) > 1e-6 else 2
    sign = "-" if is_negative(amount) else ""
    return f"{sign}{CURRENCY_SYMBOL[currency]}{intl_decimal(amount, 2, digits)}"


def fmt_num(n: float, digits: int = 0) -> str:
    sign = "-" if is_negative(n) else ""
    return sign + intl_decimal(n, digits, digits)


def fmt_pct(n: float, digits: int = 1, signed: bool = True) -> str:
    return f"{'+' if signed and n > 0 else ''}{to_fixed(n, digits)}%"


def fmt_date(ts: float) -> str:
    """'Dec 8, 2026' in the server's local time zone (like the browser's toLocaleDateString)."""
    d = datetime.fromtimestamp(ts / 1000)
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}"
