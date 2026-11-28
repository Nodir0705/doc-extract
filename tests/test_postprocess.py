import pytest

from engines.postprocess import fix_mixed_script


@pytest.mark.parametrize("raw, fixed", [
    ("KFC Фaйз", "KFC Файз"),              # real OCR output from receipt r30_a (Latin a inside Cyrillic)
    ("Moлоко 1л", "Молоко 1л"),            # Latin M, o in a Cyrillic word
    ("Sut 1L", "Sut 1L"),                  # pure Latin: untouched
    ("ИТОГО 20 500", "ИТОГО 20 500"),      # pure Cyrillic: untouched
    ("Kaтик", "Катик"),                    # 3 Cyrillic vs 2 Latin -> Cyrillic
    ("ab", "ab"),
    ("ИHH:601868160", "ИНН:601868160"),    # real synthetic failure: И has no Latin twin -> Cyrillic
    ("Сахар 1кr", "Сахар 1кг"),            # tie inside "1кr", line is Cyrillic -> г
    ("1кr", "1кr"),                        # same tie with no context: leave alone
    ("aе", "aе"),                          # tie, both letters have twins: ambiguous, leave alone
])
def test_fix_mixed_script(raw, fixed):
    assert fix_mixed_script(raw) == fixed


def test_fixed_word_is_pure_cyrillic():
    out = fix_mixed_script("Фaйз")
    assert all("Ѐ" <= ch <= "ӿ" for ch in out)


import math

from engines.base import OCRLine
from engines.layout import group_rows


def _line(text, x0, y0, w, h, angle_deg):
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    pts = [(0, 0), (w, 0), (w, h), (0, h)]
    return OCRLine(text, [[x0 + c * x - s * y, y0 + s * x + c * y] for x, y in pts], 1.0)


def test_rows_survive_a_5_degree_tilt():
    # At 5 deg, a price 450 px to the right sits ~39 px lower: more than one 25 px line.
    tilt = 5
    lines = []
    for i, (name, price) in enumerate([("Non", "7 000"), ("Sut 1L", "13 500"), ("JAMI", "20 500")]):
        y = 30 * i
        lines.append(_line(name, 0, y, 120, 22, tilt))
        dx = 450
        lines.append(_line(price, dx, y + dx * math.tan(math.radians(tilt)), 80, 22, tilt))
    rows = group_rows(lines)
    assert [r.text for r in rows] == ["Non 7 000", "Sut 1L 13 500", "JAMI 20 500"]
