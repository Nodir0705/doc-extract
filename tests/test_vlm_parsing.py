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
