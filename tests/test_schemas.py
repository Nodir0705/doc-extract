from decimal import Decimal

import pytest
from pydantic import ValidationError

from schemas.checks import check_document
from schemas.documents import Invoice, LineItem, Party, Receipt


def make_receipt(**overrides) -> Receipt:
    data = dict(
        merchant_name="Korzinka",
        date="2026-11-28",
        items=[
            {"name": "Non", "quantity": 2, "unit_price": "4000", "total_price": "8000"},
            {"name": "Sut 1L", "quantity": 1, "unit_price": "12500", "total_price": "12500"},
        ],
        total="20500",
        currency="UZS",
    )
    data.update(overrides)
    return Receipt.model_validate(data)


# ---- Schema validation: wrong SHAPE -> error ----

def test_valid_receipt_parses_and_converts_types():
    r = make_receipt()
    assert r.total == Decimal("20500")         # string "20500" became Decimal
    assert r.date.isoformat() == "2026-11-28"  # string became a date object


def test_missing_total_is_rejected():
    with pytest.raises(ValidationError):
        Receipt.model_validate({"merchant_name": "Korzinka"})


def test_unknown_currency_is_rejected():
    with pytest.raises(ValidationError):
        make_receipt(currency="so'm")


def test_decimal_avoids_float_error():
    assert 0.1 + 0.2 != 0.3                                  # float is inexact
    assert Decimal("0.1") + Decimal("0.2") == Decimal("0.3")  # Decimal is exact


# ---- Business checks: wrong VALUES -> warning, not error ----

def test_consistent_receipt_has_no_warnings():
    assert check_document(make_receipt()) == []


def test_wrong_total_gives_warning():
    warnings = check_document(make_receipt(total="99000"))
    assert any("items sum" in w for w in warnings)


def test_wrong_line_math_gives_warning():
    r = make_receipt(items=[{"name": "Non", "quantity": 2, "unit_price": "4000", "total_price": "9000"}],
                     total="9000")
    assert any("quantity x unit_price" in w for w in check_document(r))


def test_tax_included_in_total_is_accepted():
    # Common in UZ/KR: total already contains VAT, receipt just shows the VAT part.
    r = make_receipt(subtotal="20500", tax="2196", total="20500")
    assert check_document(r) == []


def test_invalid_tax_id_gives_warning():
    inv = Invoice(
        invoice_number="INV-1",
        seller=Party(name="Seller MChJ", tax_id="12345"),
        buyer=Party(name="Buyer MChJ", tax_id="305123456"),
        items=[LineItem(name="Service", total_price=Decimal("100"))],
        total=Decimal("100"),
    )
    warnings = check_document(inv)
    assert len(warnings) == 1 and "seller.tax_id" in warnings[0]
