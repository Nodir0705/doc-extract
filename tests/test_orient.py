"""Post-OCR orientation check: mirrored layout = amounts left of their labels."""

from engines.base import OCRLine
from engines.layout import group_rows
from engines.orient import looks_upside_down, row_balance


def rows(*texts: str):
    lines = []
    for r, row in enumerate(texts):
        for c, cell in enumerate(row.split(" | ")):
            x, y = 300 * c, 30 * r
            lines.append(OCRLine(cell, [[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], 1.0))
    return group_rows(lines)


def test_upside_down_page_is_caught():
    r = rows("0000 | 40,500 | :yseD", "6 | 59,500 | Total:", "5,409", "Discount:", "63,636",
             "S656- | CP 360 Club Card", "63,636")
    assert row_balance(r) == (3, 0) and looks_upside_down(r)


def test_upright_page_with_one_currency_row_is_left_alone():
    r = rows("Non | 4 000.00", "Suv | 3 400.00", "32 000.00 | UZS", "Jami | 32 000.00", "Naqd | 32 000.00")
    assert not looks_upside_down(r)


def test_upright_cord_page_is_left_alone():
    r = rows("A.MINERAL EOTO | 8.000 | 8.000", "NIOL | 51.,636", "TAX 10.00 % | 5,164", "MIOL ONO | 56,800",
             "IANLL | 110.000", "53200 | AFUNG")
    assert row_balance(r) == (1, 4) and not looks_upside_down(r)
