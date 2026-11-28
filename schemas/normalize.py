"""Turn printed strings into clean values. Shared by dataset loaders AND OCR engines.

The hard case is the decimal separator: "1.500" is 1500 in Indonesia/Russia/Uzbekistan
but 1.5 in the US. Rule used here (works for money on receipts):
    - the LAST separator followed by exactly 1-2 digits is the decimal point  -> "3 214,29" = 3214.29
    - a separator followed by exactly 3 digits is a thousands separator        -> "50.000" = 50000
"""

import re
from decimal import Decimal, InvalidOperation

_SEPARATORS = ".,'   "     # dot, comma, apostrophe, space, no-break spaces


def parse_amount(text: str | None) -> Decimal | None:
    if text is None:
        return None
    s = text.strip()
    negative = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    # Keep only digits and separators ("Rp 50.000", "$3.49", "30 000 so'm" -> "50.000", "3.49", "30 000").
    s = "".join(ch for ch in s if ch.isdigit() or ch in _SEPARATORS).strip(_SEPARATORS)
    if not s or not any(ch.isdigit() for ch in s):
        return None

    m = re.search(r"[.,]([0-9]{1,2})$", s)            # decimal part: ",29" / ".5"
    if m:
        integer, fraction = s[: m.start()], m.group(1)
    else:
        integer, fraction = s, ""
    integer = "".join(ch for ch in integer if ch.isdigit())   # drop all thousands separators
    try:
        value = Decimal(f"{integer or '0'}.{fraction}" if fraction else integer)
    except InvalidOperation:
        return None
    return -value if negative else value


def digits_only(text: str | None) -> str | None:
    """'123-45-67890' -> '1234567890' (tax IDs, receipt numbers)."""
    if text is None:
        return None
    d = re.sub(r"\D", "", text)
    return d or None


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _make_date(y: int, m: int, d: int):
    import datetime as dt
    if y < 100:
        y += 2000                                    # receipts: '18 -> 2018
    try:
        return dt.date(y, m, d)
    except ValueError:                               # e.g. month 13 -> not a valid reading
        return None


def parse_date(text: str | None, dayfirst: bool = True):
    """Find a date inside printed text and return datetime.date (or None).

    Ambiguity: '03/04/2026' is 3 April (day first: UZ, RU, MY, EU) or March 4 (US).
    We default to day-first because our receipts come from those regions; if the
    day-first reading is impossible (month > 12), we fall back to month-first.
    """
    if not text:
        return None
    s = text.lower()

    # 2026-11-28, 2026/11/28, 2026.11.28 (year first: ISO, Korea)
    if m := re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", s):
        return _make_date(int(m[1]), int(m[2]), int(m[3]))

    # 28 nov 2026, 28-nov-26, 28/nov/2026, nov 28, 2026
    if m := re.search(r"\b(\d{1,2})[ \-/]([a-z]{3})[a-z]*[ \-/,]+(\d{2,4})\b", s):
        if m[2] in _MONTHS:
            return _make_date(int(m[3]), _MONTHS[m[2]], int(m[1]))
    if m := re.search(r"\b([a-z]{3})[a-z]* (\d{1,2}),? (\d{4})\b", s):
        if m[1] in _MONTHS:
            return _make_date(int(m[3]), _MONTHS[m[1]], int(m[2]))

    # 28/11/2026, 28-11-26, 28.11.2026 (ambiguous: day or month first)
    # the year may be glued to a time: "25/11/202620:38:51" (no space) -> year 2026, then "20:38"
    if m := re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?:\b|(?=\d{1,2}[:.]\d{2}))", s):
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        first, second = (_make_date(y, b, a), _make_date(y, a, b)) if dayfirst else \
                        (_make_date(y, a, b), _make_date(y, b, a))
        return first or second

    # 28112026 or 20261128 (no separators)
    if m := re.search(r"\b(\d{8})\b", s):
        d = m[1]
        if d[:2] in ("19", "20"):
            return _make_date(int(d[:4]), int(d[4:6]), int(d[6:])) or _make_date(int(d[4:]), int(d[2:4]), int(d[:2]))
        return _make_date(int(d[4:]), int(d[2:4]), int(d[:2]))
    return None
