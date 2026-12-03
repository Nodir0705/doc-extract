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


def test_a_total_printed_twice_beats_one_printed_once():
    # the rules took an item price after a misread total word; the VLM total is on the total AND payment rows
    ocr = lines("Бизнес | 419.00*1 =419.00", "НТОГ | =19.95", "Итог | =419.00", "БЕЗНАЛИЧНЫМИ | =419.00")
    rules = Receipt(merchant_name="", total=Decimal("19.95"))
    assert combine(rules, Receipt(merchant_name="", total=Decimal("419.00")), ocr, rm).total == Decimal("419.00")


def test_totals_within_rounding_keep_the_rules():
    ocr = lines("Total Amt Incl GST @ 6% | 7.42", "Total Amt Payable | 7.40", "Paper | 7.42")
    rules = Receipt(merchant_name="", total=Decimal("7.40"))
    assert combine(rules, Receipt(merchant_name="", total=Decimal("7.42")), ocr, rm).total == Decimal("7.40")


def test_when_neither_item_list_adds_up_the_closer_one_wins():
    ocr = lines("Total | 100.00")
    rules = Receipt(merchant_name="", total=Decimal("100.00"), items=[LineItem(name="A", total_price=Decimal("40.00"))])
    vlm = Receipt(merchant_name="", total=Decimal("100.00"), items=[
        LineItem(name="A", total_price=Decimal("40.00")), LineItem(name="B", total_price=Decimal("50.00"))])
    assert [i.name for i in combine(rules, vlm, ocr, rm).items] == ["A", "B"]      # 90 is closer to 100 than 40


def test_confidence_high_when_readings_agree_or_the_receipt_proves_it():
    import datetime as dt
    from engines.fiscal_qr import parse_url
    from engines.hybrid import confidence, needs_review
    ocr = lines("Non | 5 000.00", "JAMI | 5 000.00", "Naqd | 5 000.00")
    rules = Receipt(merchant_name="ABC MCHJ", total=Decimal("5000"), date=dt.date(2025, 10, 17))
    vlm = Receipt(merchant_name="ABC MCHJ", total=Decimal("5000"), date=dt.date(2015, 10, 17))   # wrong year
    out = combine(rules, vlm, ocr, rm)
    conf = confidence(rules, vlm, out, ocr, rm)
    assert conf["total"] and conf["date"] and conf["merchant_name"] and not needs_review(conf)
    other = Receipt(merchant_name="", total=Decimal("7000"), date=dt.date(2025, 3, 1))
    conf = confidence(rules, other, combine(rules, other, ocr, rm), ocr, rm)
    assert not conf["date"] and needs_review(conf)
    qr = parse_url("https://ofd.soliq.uz/check?t=XX000000000000&r=1234&c=20251017120000&s=123456789012")
    conf = confidence(rules, other, combine(rules, other, ocr, rm), ocr, rm, qr)
    assert conf["date"] and conf["receipt_number"] and conf["fiscal_sign"]


def test_a_third_reading_breaks_a_tie_of_evidence():
    ocr = lines("Total | 18,99", "Cash | 18,999")                        # both totals printed once: a tie
    rules = Receipt(merchant_name="", total=Decimal("18.99"))
    vlm = Receipt(merchant_name="", total=Decimal("18999"))
    assert combine(rules, vlm, ocr, rm).total == Decimal("18.99")                  # tie keeps the rules
    third = Receipt(merchant_name="", total=Decimal("18999"))
    assert combine(rules, vlm, ocr, rm, third).total == Decimal("18999")           # 2 of 3 readings
