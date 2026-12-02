"""Rules + VLM combination (no model needed)."""

from decimal import Decimal

import engines.extract_rules as rm
from engines.base import OCRLine
from engines.hybrid import combine
from schemas.documents import LineItem, Receipt


def lines(*rows: str):
    out = []
    for r, row in enumerate(rows):
        for c, cell in enumerate(row.split(" | ")):
            x, y = 300 * c, 30 * r
            out.append(OCRLine(cell, [[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], 1.0))
    return out


def test_disagreeing_totals_go_to_the_one_the_receipt_supports():
    ocr = lines("Cha Keaw | 60,000", "TOTAL | 60.00", "CASH | 100,000", "CHANGE | 40,000")
    rules = Receipt(merchant_name="", total=Decimal("60.00"))
    vlm = Receipt(merchant_name="", total=Decimal("60000"), items=[LineItem(name="Cha Keaw", total_price=Decimal("60000"))])
    out = combine(rules, vlm, ocr, rm)
    assert out.total == Decimal("60000") and [i.name for i in out.items] == ["Cha Keaw"]


def test_agreeing_or_unsupported_vlm_total_keeps_the_rules():
    ocr = lines("Suv | 3 400.00", "JAMI | 3 400.00")
    rules = Receipt(merchant_name="", total=Decimal("3400"))
    assert combine(rules, Receipt(merchant_name="", total=Decimal("3900")), ocr, rm).total == Decimal("3400")
