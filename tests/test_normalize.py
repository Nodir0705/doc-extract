import datetime as dt
from decimal import Decimal

import pytest

from schemas.normalize import digits_only, parse_amount, parse_date


@pytest.mark.parametrize("text, expected", [
    ("20 500", "20500"),            # UZ/RU thousands with space
    ("20,500", "20500"),            # thousands with comma
    ("20 500,00", "20500.00"),      # UZ/RU with decimal comma
    ("20500.00", "20500.00"),
    ("3 214,29", "3214.29"),        # real Uzbek VAT line
    ("50.000", "50000"),            # Indonesian (CORD) thousands with dot
    ("1.234.567", "1234567"),
    ("1,234.56", "1234.56"),        # US
    ("1.234,56", "1234.56"),        # EU
    ("$3.49", "3.49"),
    ("Rp 50.000", "50000"),
    ("30 000 so'm", "30000"),
    ("-5,000", "-5000"),
    ("26,400원", "26400"),
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", [None, "", "abc", "---"])
def test_parse_amount_returns_none_for_garbage(text):
    assert parse_amount(text) is None


def test_digits_only():
    assert digits_only("123-45-67890") == "1234567890"
    assert digits_only("STIR: 200 992 329") == "200992329"
    assert digits_only("none") is None


@pytest.mark.parametrize("text, expected", [
    ("28/11/2026", "2026-11-28"),
    ("28-11-26", "2026-11-28"),
    ("28.11.2026", "2026-11-28"),
    ("2026-11-28", "2026-11-28"),
    ("2026.11.28", "2026-11-28"),         # Korean style
    ("22 MAR 2018", "2018-03-22"),
    ("22-Mar-2018", "2018-03-22"),
    ("Mar 22, 2018", "2018-03-22"),
    ("03/04/2026", "2026-04-03"),         # ambiguous -> day first
    ("11/28/2026", "2026-11-28"),         # day-first impossible (month 28) -> month first
    ("(15/01/2019)", "2019-01-15"),
    ("Sana: 04.11.2026 13:47", "2026-11-04"),
    ("CHEK: 670128/96890 2026-11-16 16:19:46", "2026-11-16"),
    ("28112026", "2026-11-28"),
    ("20261128", "2026-11-28"),
])
def test_parse_date(text, expected):
    assert parse_date(text) == dt.date.fromisoformat(expected)


def test_parse_date_monthfirst():
    assert parse_date("03/04/2026", dayfirst=False) == dt.date(2026, 3, 4)


@pytest.mark.parametrize("text", [None, "", "no date here", "99/99/2026"])
def test_parse_date_garbage(text):
    assert parse_date(text) is None
