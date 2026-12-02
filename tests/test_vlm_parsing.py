"""Parsing VLM output (no model needed)."""

from decimal import Decimal

from engines.extract_rules import extract
from engines.vlm import kie_to_receipt, spotting_to_lines, text_to_lines


def test_spotting_output_becomes_rows_for_the_rules():
    raw = ("Jami<|LOC_200|><|LOC_500|><|LOC_260|><|LOC_500|><|LOC_260|><|LOC_515|><|LOC_200|><|LOC_515|>\n"
           "20 500.00<|LOC_600|><|LOC_501|><|LOC_700|><|LOC_501|><|LOC_700|><|LOC_516|><|LOC_600|><|LOC_516|>\n"
           "garbage line without boxes")
    lines = spotting_to_lines(raw)
    assert [l.text for l in lines] == ["Jami", "20 500.00"]
    assert lines[0].poly == [[200, 500], [260, 500], [260, 515], [200, 515]]
    assert extract(lines).total == Decimal("20500")


def test_kie_json_to_receipt():
    raw = """Here it is:
{"seller_name": "MR. D.I.Y. (M) SDN BHD", "seller_tax_id": "", "receipt_number": "", "date": "2018-06-17",
 "time": "12:56", "items": [{"name": "PLASTIC BAGS", "quantity": "1", "price": "0.19", "total": "0.19"}],
 "total_amount": "RM 8.10", "total_tax": "0.00", "payment_method": "CASH", "fiscal_sign": ""}"""
    r = kie_to_receipt(raw)
    assert r.total == Decimal("8.10") and str(r.date) == "2018-06-17" and r.payment_method.value == "cash"
    assert [(i.name, i.total_price) for i in r.items] == [("PLASTIC BAGS", Decimal("0.19"))]
    assert kie_to_receipt("not json at all").total == 0


def test_plain_text_lines_stack_as_rows():
    assert extract(text_to_lines("Suv 3 400.00\nJAMI 3 400.00\n")).total == Decimal("3400")


def test_schema_hint_copied_back_is_not_a_value():
    r = kie_to_receipt('{"seller_name": "KFC", "seller_tax_id": "seller tax number: STIR, INN, JSHSHR, TIN or GST ID", '
                       '"total_amount": "29 000.00", "date": "date as printed"}')
    assert r.merchant_tax_id is None and r.date is None and r.total == Decimal("29000")


def test_v3_keys_with_hints_and_paid_amounts():
    r = kie_to_receipt('{"seller_tax_id (STIR / INN / JSHSHR / GST ID)": "301234567", "total_amount": "100",'
                       ' "paid_cash (Naqd / Наличные / Cash)": "0.00", "paid_card (Naqdsiz / Karta / Card)": "100.00",'
                       ' "vat_amount (QQS / НДС / VAT / GST / Tax)": "10.71"}')
    assert r.merchant_tax_id == "301234567" and r.payment_method.value == "card" and r.tax == Decimal("10.71")


def test_hybrid_keeps_rules_and_fills_only_gaps():
    from engines.vlm import fill_missing
    from schemas.documents import Receipt
    rules = Receipt(merchant_name="ERA", total=Decimal("100"), receipt_number=None)
    vlm = Receipt(merchant_name="Tinda", total=Decimal("90"), receipt_number="36785")
    h = fill_missing(rules, vlm)
    assert (h.merchant_name, h.total, h.receipt_number) == ("ERA", Decimal("100"), "36785")


def test_mangled_v3_keys_still_read():
    r = kie_to_receipt('{"seller_tax_id (STIR / INN / JSHSHR / GST ID)": "301234567", "total_amount": "26 000.00",'
                       ' "paid_cad (Naqd / / Cash)": "0.00", "paid_card (Naqdsiz / Karta / Turi)": "UZCARD",'
                       ' "vat_amount (QQS / / GST)": "0.00"}')
    assert r.payment_method.value == "card" and r.tax == 0
    r = kie_to_receipt('{"total_amount": "5", "paid_cash (Naqd / Karta)": "5.00", "paid_card (Naqdsiz / Karta)": "0.00"}')
    assert r.payment_method.value == "cash"


def test_cut_off_json_still_gives_the_fields_before_the_cut():
    raw = ('{"seller_name": "KFC", "total_amount": "88 000.00", "vat_amount (QQS / НДС / VAT / GST / Tax)": "9428.57",'
           ' "items": [{"name": "LANCH BOX", "quantity": "1", "price": "44000", "total": "44000"},'
           ' {"name": "LANCH BOX", "quantity": "1", "price": "44000", "total": "44000"}, {"name": "LAN')
    r = kie_to_receipt(raw)
    assert r.total == Decimal("88000") and r.tax == Decimal("9428.57") and len(r.items) == 2


def test_v4_schema_puts_items_last():
    from engines.vlm import KIE4_SCHEMA
    assert list(KIE4_SCHEMA)[-1] == "items" and len(KIE4_SCHEMA) == 11


def test_total_copied_into_cash_and_card_is_not_mixed():
    r = kie_to_receipt('{"total_amount": "8933,33", "paid_baff (Naqd /  | Cash)": "8933,33",'
                       ' "paid_card (Naqdsiz / Karta / Card)": "8933,33"}')
    assert r.payment_method.value == "card"
    r = kie_to_receipt('{"total_amount": "100", "paid_cash (Naqd)": "40", "paid_card (Naqdsiz)": "60"}')
    assert r.payment_method.value == "mixed"
