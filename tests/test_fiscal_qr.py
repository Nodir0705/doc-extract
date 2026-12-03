"""Fiscal QR code: link parsing, field override, and decoding a rendered code. All values are made up."""

import datetime as dt
from decimal import Decimal

import numpy as np
import pytest
from PIL import Image

from engines import fiscal_qr
from schemas.documents import Currency, FiscalInfo, Receipt

URL = "https://ofd.soliq.uz/check?t=XX000000000000&r=1234&c=20261203141500&s=123456789012"


def _receipt(**kw) -> Receipt:
    base = dict(merchant_name="TEST MCHJ", total=Decimal("1000"), currency=Currency.UZS)
    return Receipt(**{**base, **kw})


def test_parse_url_reads_the_four_fields():
    qr = fiscal_qr.parse_url(URL)
    assert qr.fiscal_module == "XX000000000000"
    assert qr.receipt_number == "1234"
    assert qr.when == dt.datetime(2026, 12, 3, 14, 15, 0)
    assert qr.fiscal_sign == "123456789012"


@pytest.mark.parametrize("text", ["https://example.com/check?r=1&s=2", "hello", "https://ofd.soliq.uz/check"])
def test_parse_url_rejects_other_content(text):
    assert fiscal_qr.parse_url(text) is None


def test_parse_url_tolerates_a_bad_datetime():
    qr = fiscal_qr.parse_url("https://ofd.soliq.uz/epi?t=XX1&r=55&c=20261399999999&s=999999999999")
    assert qr.receipt_number == "55" and qr.when is None


def test_apply_overrides_the_printed_fiscal_fields():
    printed = _receipt(receipt_number="1284", date=dt.date(2016, 12, 3),
                       fiscal=FiscalInfo(fiscal_module="XX000000000000", fiscal_sign="123456789612"))
    out = fiscal_qr.apply(printed, fiscal_qr.parse_url(URL))
    assert out.receipt_number == "1234"
    assert out.date == dt.date(2026, 12, 3) and out.time == dt.time(14, 15)
    assert out.fiscal.fiscal_sign == "123456789012" and out.fiscal.qr_url == URL
    assert out.total == printed.total                      # the link has no amounts: nothing else changes
    assert printed.receipt_number == "1284"                # the input receipt is not modified


def test_apply_without_a_code_returns_the_receipt():
    r = _receipt(receipt_number="7")
    assert fiscal_qr.apply(r, None) is r


def test_decode_reads_a_rendered_code(tmp_path):
    import zxingcpp
    code = np.array(zxingcpp.write_barcode_to_image(zxingcpp.create_barcode(URL, zxingcpp.BarcodeFormat.QRCode), scale=5))
    page = Image.new("L", (code.shape[1] + 300, code.shape[0] + 600), 255)   # a white "receipt" around the code
    page.paste(Image.fromarray(code), (150, 400))
    path = tmp_path / "receipt.png"
    page.save(path)
    qr = fiscal_qr.decode(path)
    assert qr is not None and qr.receipt_number == "1234" and qr.fiscal_sign == "123456789012"
