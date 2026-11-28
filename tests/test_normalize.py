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


from eval.text_metrics import levenshtein


@pytest.mark.parametrize("a, b, d", [("", "", 0), ("abc", "abc", 0), ("abc", "", 3), ("ЖАМИ", "XAMN", 4),
                                     ("우리동네", "우리등네", 1), ("kitten", "sitting", 3)])
def test_levenshtein(a, b, d):
    assert levenshtein(a, b) == d == levenshtein(b, a)


def test_homoglyphs_are_different_characters():
    # Cyrillic А (U+0410) looks exactly like Latin A (U+0041) but is a different character.
    assert "\u0410" != "A" and levenshtein("ЖАМИ", "XAMN") == 4


from engines.base import OCRLine
from eval.text_metrics import line_cer


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def test_padded_detector_box_still_matches_tight_label():
    # Regression test: a 47x29 detector box around a 37x16 label box (real case, image 036).
    label = [{"text": "3.51", "poly": _box(579, 260, 616, 276)}]
    pred = [OCRLine(text="3.51", poly=_box(573, 252, 620, 281), score=1.0)]
    assert line_cer(label, pred)["cer"] == 0.0


def test_split_detection_is_joined_left_to_right():
    label = [{"text": "Sana: 09.09.2026", "poly": _box(0, 0, 200, 20)}]
    pred = [OCRLine("09.09.2026", _box(80, 0, 200, 20), 1.0), OCRLine("Sana:", _box(0, 0, 70, 20), 1.0)]
    assert line_cer(label, pred)["cer"] == 0.0


from eval.text_metrics import substring_distance


@pytest.mark.parametrize("pattern, text, d", [("keks", "1 keks pishiriq 32000", 0), ("keks", "1 kеks", 1),
                                              ("abc", "", 3), ("non", "NON", 3), ("latte", "latle 300ml", 1)])
def test_substring_distance(pattern, text, d):
    assert substring_distance(pattern, text) == d
