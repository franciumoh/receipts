"""How numbers and time spans are written in bot messages.

A line-by-line port of webapp/js/fmt.js, so the chat and the mini app write every
figure the same way. JavaScript rounds in two different ways, and both are copied:
toFixed() and Math.round() round the exact binary value of the number, while
toLocaleString() (Intl.NumberFormat) rounds its shortest decimal form, so 1.005
becomes "1.00" with toFixed(2) and "1.01" with toLocaleString. Ties go away from zero.
"""
import math
from decimal import ROUND_HALF_UP, Decimal

MINUS = "−"


def _round(x: float, digits: int) -> Decimal:
    """Number.prototype.toFixed: rounds the exact binary value."""
    return Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def js_round(x: float) -> int:
    """Math.round for x >= 0."""
    return int(_round(x, 0))


def _group(n: float, digits: int) -> str:
    """toLocaleString("en-US", {minimum/maximumFractionDigits: digits}): rounds the shortest decimal form."""
    d = Decimal(n) if isinstance(n, int) else Decimal(repr(float(n)))
    return f"{d.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP):,.{digits}f}"


def _strip(s: str) -> str:
    return s.rstrip("0").rstrip(".") if "." in s else s


def _trim(v: float, d: int) -> str:
    return _strip(f"{_round(v, d):f}")


def _missing(n) -> bool:
    if n is None:
        return True
    try:
        return math.isnan(float(n))
    except (TypeError, ValueError):
        return True


def usd(n) -> str:
    """Money a person holds: "$1,032", "$412", "$19.07", "$0.02". Cents only below $100."""
    if _missing(n):
        return "—"
    v = float(n)
    a = abs(v)
    sign = MINUS if v < 0 else ""
    if a >= 100:
        return sign + "$" + _group(js_round(a), 0)
    return sign + "$" + _group(a, 2)


def usd_round(n) -> str:
    """Large round sums in sentences: "$91,000", "$1.6 million"."""
    if n is None:
        return "—"
    v = float(n)
    if v >= 1e9:
        return "$" + _trim(v / 1e9, 1) + " billion"
    if v >= 1e6:
        return "$" + _trim(v / 1e6, 1) + " million"
    if v >= 10000:
        return "$" + _group(js_round(v / 1000) * 1000, 0)
    if v >= 1000:
        return "$" + _group(js_round(v / 100) * 100, 0)
    if v >= 100:
        return "$" + _group(js_round(v / 10) * 10, 0)
    return usd(v)


def price(n) -> str:
    """Price of one token, three meaningful digits written out in full: "$0.00000081"."""
    if _missing(n):
        return "—"
    v = float(n)
    if v == 0:
        return "$0"
    if v >= 1000:
        return "$" + _group(v, 0)
    if v >= 1:
        return "$" + _group(v, 2)
    lead = max(0, -math.floor(math.log10(v)) - 1)
    digits = min(12, lead + 3)
    return "$" + _strip(f"{_round(v, digits):f}")


def pct(n) -> str:
    """Change in percent: "+12%", "−54%", "−99.98%", "+1,240%"."""
    if _missing(n):
        return "—"
    v = float(n)
    a = abs(v)
    if 99.5 <= a < 100:
        s = "99.99" if a >= 99.995 else f"{_round(a, 2):f}"
    elif a >= 10:
        s = _group(js_round(a), 0)
    else:
        s = _trim(a, 1)
    if float(s.replace(",", "")) == 0:
        return "0%"
    return ("+" if v > 0 else MINUS) + s + "%"


def count(n) -> str:
    return _group(float(n), 0)


def plural(n, one: str, many: str) -> str:
    return count(n) + " " + (one if float(n) == 1 else many)


def span(sec: float) -> str:
    """"3 hours", "2 days", "5 weeks": a span of time in words."""
    s = js_round(max(0.0, float(sec)))
    if s < 90:
        return "a minute"
    if s < 3600 * 1.5:
        return plural(js_round(s / 60), "minute", "minutes")
    if s < 86400 * 1.5:
        return plural(js_round(s / 3600), "hour", "hours")
    if s < 86400 * 21:
        return plural(js_round(s / 86400), "day", "days")
    if s < 86400 * 75:
        return plural(js_round(s / (86400 * 7)), "week", "weeks")
    if s < 86400 * 365 * 1.5:
        return plural(js_round(s / (86400 * 30.4)), "month", "months")
    return plural(js_round(s / (86400 * 365)), "year", "years")


def ago(ts: float, now: float) -> str:
    return span(now - ts) + " ago"
