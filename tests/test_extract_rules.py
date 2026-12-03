"""Rule tests built from REAL rows seen on Uzbek receipts (see the error analysis)."""

import datetime as dt
from decimal import Decimal

from engines.base import OCRLine
from engines.extract_rules import amounts_in, extract


def receipt(*rows: str):
    """Build OCR lines from rows like 'Chek | 36785' (cells split by ' | ')."""
    lines = []
    for r, row in enumerate(rows):
        for c, cell in enumerate(row.split(" | ")):
            x, y = 300 * c, 30 * r
            lines.append(OCRLine(cell, [[x, y], [x + 200, y], [x + 200, y + 20], [x, y + 20]], 1.0))
    return extract(lines)


def test_amounts_skip_percent_and_ids():
    assert amounts_in("sh.j. QQS 12% 3 214,29") == [Decimal("3214.29")]
    assert amounts_in("RRN 600000000001") == []


def test_total_on_next_row_and_ocr_typo():
    r = receipt("1 Ikkinchi navli un", "1.000 Kg × 15 700.00 | 15 700.00", "Jami", "Javob kodi: 000",
                "To'lov uchun jani", "15 700.00 | UZS")
    assert r.total == Decimal("15700")


def test_total_falls_back_to_payment():
    r = receipt("Chizburger | 1 x 44000 | 44000", "BANKCARD (HUMO - VISA) | 44000.00")
    assert r.total == Decimal("44000")


def test_fiscal_sign_with_ocr_confusion():
    r = receipt("Jami | 6 900", "FIskal beIgI: 012345678901 | Serlya raqami: 100075")
    assert r.fiscal.fiscal_sign == "012345678901"


def test_receipt_number_prefers_raqami_and_skips_shop_counter():
    r = receipt("savdo ChekI: 309 | 20-11-2026 | 13:56", "Jami | 6 900", "Chek raqami: 289471")
    assert r.receipt_number == "289471"


def test_receipt_number_not_a_date_fragment():
    r = receipt("Sana va vaqt | 04-11-2026 13:47", "Chek | 04-11-2026", "Jami | 100")
    assert r.receipt_number is None


def test_price_times_qty_equals_total():
    r = receipt("1.SUV GAZLANMAGAN 1,5L ZAMIN", "BC:4700000000001 | Narxi: 3'400.00*1Wt.=3'400.00s0'm",
                "BANK CARD =3'400.00")
    assert [(i.name, i.total_price) for i in r.items] == [("SUV GAZLANMAGAN 1,5L ZAMIN", Decimal("3400"))]


def test_sale_total_row_is_not_an_item():
    r = receipt("2. Аллохол таб №50", "(10/50)× 18000 | = 3 600", "Savdo: | 3600", "To'landi: | 3600")
    assert [i.name for i in r.items] == ["Аллохол таб №50"]


def test_clean_name_keeps_decimal_numbers():
    from engines.extract_rules import _clean_name
    assert _clean_name("1.SUV GAZLANMAGAN") == "SUV GAZLANMAGAN"
    assert _clean_name("2. Аллохол таб") == "Аллохол таб"
    assert _clean_name("1.5L Water") == "1.5L Water"


def test_number_finder_separators():
    assert amounts_in("Narxi: 20'350.00") == [Decimal("20350.00")]        # apostrophe thousands
    assert amounts_in("QQS s12 0") == [Decimal("12"), Decimal("0")]       # space + 1 digit = two numbers
    assert amounts_in("JAMI 20 500") == [Decimal("20500")]                # space + 3 digits = one number
    assert amounts_in("dona 1,00 x 44578,31 =") == [Decimal("1.00"), Decimal("44578.31")]


def test_vat_first_amount_after_keyword_and_without_vat():
    r = receipt("Suv | 3'400.00", "QQS JAMI 12.0%=739.29 | 00.006.9= IW", "JAMI =6'900.00")
    assert r.tax == Decimal("739.29") and r.total == Decimal("6900")
    assert receipt("Un | 15 700.00", "QQS s12 | 0", "Jami | 15 700.00").tax == Decimal(0)


def test_tax_id_not_merged_with_next_number():
    assert receipt("STIR: 201234567 NKM S/R: 10003547", "Jami | 100").merchant_tax_id == "201234567"


def test_total_cell_next_to_vat_cell():
    r = receipt("Suv | 1*20'400.00=20'400.00", "QQS JAMI 12.0%=2'185.72 | JAMI =20'400.00", "CASHLESS =20'400.00")
    assert r.total == Decimal("20400") and r.payment_method.value == "card"


def test_russian_total_and_declined_card_word():
    r = receipt("Hydrolife suv 1,5 л | 1*6,000=6,000", "ОБЩИЙ | 6,000", "Тип банковской карты | Личная | 6,000")
    assert r.total == Decimal("6000") and r.payment_method.value == "card"


def test_repeated_amount_fallback():
    r = receipt("Pizza | 65 000 so'm", ":IWr | 65 000 so'm", "Terminal | 65 000 s0'm")
    assert r.total == Decimal("65000")


def test_kfc_combo_total_with_unlabeled_vat_and_surcharges():
    r = receipt("ЧИЗБУРГЕР ЛАНЧ БОКС | 44000.00", "12% | 4714.29", "COCA-COLA 0.4 | +8800.00",
                "Umumiy to'lov: | 4714.29 | 44000.00")
    assert r.total == Decimal("44000")
    assert [(i.name, i.total_price) for i in r.items] == [("ЧИЗБУРГЕР ЛАНЧ БОКС", Decimal("44000"))]


def test_pharmacy_name_skips_garbled_manufacturer_line():
    r = receipt("1. Шприц 5мл Хелф Лайн", "Иsпlab chigarиvchi Хелф лайн", "MK 0108908001750981",
                "(1/1)×500 | =500", "To'landi: | 500")
    assert [i.name for i in r.items] == ["Шприц 5мл Хелф Лайн"]


def test_date_glued_to_time_and_serial_number_ignored():
    r = receipt("STIR: 209876543 | S/N:STS-20221117-001018", "SAVDO CHEKI N 292 | 25/11/202620:38:51", "JAMI | 3590")
    assert str(r.date) == "2026-11-25" and str(r.time) == "20:38:51"


def test_registration_date_is_not_the_receipt_date():
    r = receipt("RO'YXATDAN O'TGAN SANASI: | 19-12-2022", "CHEK VAQTI: | 16-10-2026/07:26", "JAMI | 100")
    assert str(r.date) == "2026-10-16"


def test_fiscal_number_beats_shop_counter():
    r = receipt("RM | AKMAL FARM", "Sana:03.11.2026 17:16 | Chek:165", "To'landi: | 8933,33", "RS:28616")
    assert r.receipt_number == "28616"


def test_brand_and_legal_name_are_separate():
    r = receipt("BURGER KING", "FAST FOOD SYSTEM MCHJ | uzbkr6-chimgan", "STIR: 301122334", "JAMI : | 74000,00")
    assert r.merchant_brand == "BURGER KING"
    assert r.merchant_name.startswith("FAST FOOD SYSTEM MCHJ")


def test_ocr_damaged_date_separators():
    assert str(receipt("Sana 03 11.2026 17.18 | Chek 166", "Jami | 100").date) == "2026-11-03"
    assert str(receipt("Invoice No | 0412/2018", "Date | :06-05~2018 12:43:19", "Total | 9.00").date) == "2018-05-06"
    assert str(receipt("RECEIPT #: CS00033890 DATE: 2504/2017", "SALESPERSON : | TIME: 07:53:00").date) == "2017-04-25"
    assert str(receipt("Date: 25/042017", "Total | 9.00").date) == "2017-04-25"


def test_ocr_date_reader_stays_out_of_numbers():
    assert receipt("Sana 03 11 2026 | 14:35", "Jami | 100").date is None          # both separators spaces
    assert receipt("Vaqt 12:30 | 3 214,29", "Jami | 100").date is None
    assert receipt("Tel: +998 90 123 45 67 | 10:15", "Jami | 100").date is None


def test_clean_date_wins_over_ocr_tolerant_reader():
    r = receipt("Sana: 28.11.2026 14:35", "Chek 03 11.2025 | 10:00", "Jami | 100")
    assert str(r.date) == "2026-11-28"


def test_total_takes_the_amount_after_the_keyword():
    r = receipt("Nasi Goreng | 20.000", "1 Total | 20.000", "Cash | 50.000", "Change | 30.000")
    assert r.total == Decimal("20000")
    assert receipt("Suv | 3 400.00", "JAMI: 3 400.00").total == Decimal("3400")


def test_english_tax_rows_and_spaced_percent():
    r = receipt("TAX INVOICE", "Sub Total | Rp 36.000", "Tax (10.0%) | Rp 3.600", "Total incl. tax | Rp 39.600")
    assert r.tax == Decimal("3600")
    r = receipt("A.MINERAL | 8.000 | 8.000", "TAX 10.00 % | 5,164", "TOTAL | 56,800")
    assert r.tax == Decimal("5164")


def test_ocr_variants_of_qqs():
    r = receipt("1× 500 | =500", "sh.J QQS (12%) | 53,57", "1× 3700 | = 3 700", "sn J. QQS (12%) | 396.43",
                "1× 200 | = 200", "sh.J QQ5 (12%) | 21.43", "Savdo: | 4400,00", "sh.j. QOS: | 471,43",
                "To'landi: | 4400,00")
    assert r.tax == Decimal("471.43")


def test_tax_found_by_subtotal_arithmetic():
    r = receipt("SUBTTL | 243,000", "SUC CHG 6% | 14,580", "PB1 10% | 25,758", "TOTAL | 283,338", "UISA | 283,338")
    assert r.tax == Decimal("25758")
    r = receipt("SUBTOTAL | 56.364", "PB1 | 5,636", "OTAL | 62.000", "CASH | 100,000", "Change | 38,000")
    assert r.tax == Decimal("5636")
    assert receipt("Subtotal | 100,000", "Service | 5,000", "Total | 105,000").tax is None


def test_legal_suffix_forms_cut_after_the_suffix():
    r = receipt("Thank You. Please come again.", "Goods Sold.Are Not Returnable.", "011-3194 0284",
                "Segi Cash & Carry Sdn.Bhd", "(317041-W)", "PT17920, SEKSYEN U9,")
    assert r.merchant_name == "Segi Cash & Carry Sdn.Bhd"
    r = receipt("KING'S CONFECTIONERY S/B 273500-U (GKJ}", "LOT NO. G23, GIANT KELANA JAYA", "TEL NO: 03 - 7803 0974")
    assert r.merchant_name == "KING'S CONFECTIONERY S/B"
    assert receipt("MYNEWS RETAIL SB(306295-X) FKA BISON STORES SB", "Total | 9.00").merchant_name == "MYNEWS RETAIL SB"


def test_legal_name_after_owned_by_cue():
    r = receipt("TAX INVOICE", "DOMINO'S PIZZA", "D-08, M Avenue , Jln 1", "38A", "Grand Total | 33.00",
                "Owned by", "Dommal Food Services Sdn Bhd", "Co. No. 419060-A | 1")
    assert r.merchant_name == "Dommal Food Services Sdn Bhd"


def test_item_line_starting_with_s_b_is_not_a_legal_name():
    r = receipt("MR. D.I.Y.", "S/B HEAVY DUTY SCOURPAD 5S 8315 | 3.90", "Total | 3.90")
    assert r.merchant_name == "MR. D.I.Y."


def test_brand_skips_photo_background_rows():
    r = receipt("esc", "show | as icons", "switch to previous | application | qu", "ERA", "Tinda",
                "Manzil | Fargona", "POS versiyasi | Era POS v1 9 1")
    assert r.merchant_brand == "ERA"

def test_brand_after_document_title():
    r = receipt("CHEK-INVOYS, KFC Файз", "Telefon9988 129-7000, ISGA AKLF QILAI!", "NAVBATDAGI BUYURTMA")
    assert r.merchant_brand == "KFC Файз"
    assert receipt("TAX INVOICE", "DOMINO'S PIZZA", "GST REF NO : 001234567890").merchant_brand == "DOMINO'S PIZZA"


def _items_of(r):
    return [(i.name, i.total_price) for i in r.items]


def test_compact_rows_with_quantity_and_unit_price():
    r = receipt("1 REAL GANACHE | 16,500", "EGG TART | 13,000", "PIZZA TOAST | 16,000", "TOTAL | 45,500",
                "CASH | 50,000", "CHANGE | 4,500")
    assert _items_of(r) == [("REAL GANACHE", 16500), ("EGG TART", 13000), ("PIZZA TOAST", 16000)]
    r = receipt("2 | Serbu 1 | 40.000", "2 | Choco Peanut Bread | 20.000", "TOTAL | 60.00", "CASH | 60.000",
                "CHANGED | 0")
    assert _items_of(r) == [("Serbu 1", 40000), ("Choco Peanut Bread", 20000)]


def test_labels_and_rows_below_subtotal_are_not_items():
    r = receipt("1 S-Ovaltine | 20,000 | 20,000", "50%", "PB1: | 1,818", "Subtotal: | 18,181", "Total: | 20,000",
                "Cash: | 100,000", "CHANGE: | 80,000", "10% Tax Included")
    assert _items_of(r) == [("S-Ovaltine", 20000)]
    r = receipt("BOPNGA", "1 MINERAL 600 ML | 7,727", "1 BULGOGI RICE R | 33,636", "Subtotal | 41,364",
                "Tax | 4,136", "Total | 45,500", "CASH | 50,000", "Cash CHANGE | -4,500")
    assert _items_of(r) == [("MINERAL 600 ML", 7727), ("BULGOGI RICE R", 33636)]


def test_quantity_subtotal_tax_and_excl_lines_do_not_vote_for_the_total():
    r = receipt("Total Qty: | 2 | 101.76", "Total Sales (Excluding GST) : | 96.00", "Total GST : | 5.76",
                "Rounding : | -0.01", "Total Sales (Inclusive of GST) : | 101.75", "CASH : | 101.75")
    assert r.total == Decimal("101.75")
    r = receipt("SUB-TOTAL(EX) | 144.68", "TOTAL TAX | 8.68", "TOTAL | 153.35", "CASH | 153.35")
    assert r.total == Decimal("153.35")


def test_rounded_total_after_the_unrounded_one():
    r = receipt("TOTAL INCL. GST | RM 8.11", "ROUNDING ADJUSTMENT | -RM 0.01", "TOTAL ROUNDED | RM 8.10",
                "CASH | RM 50.00", "CHANGE | RM 41.90")
    assert r.total == Decimal("8.10")


def test_gst_summary_after_change_does_not_vote():
    r = receipt("Total Sales (Inclusive of GST) : | 63.60", "CASH : | 63.60", "Change : | 0.00",
                "GST SUMMARY", "Total: | 60.00 | 3.60", "Total : | 60.00")
    assert r.total == Decimal("63.60")


def test_tendered_minus_change_settles_the_total():
    r = receipt("Total Excl. of GST | 139.62", "Total Incl. of GST | 48.00", "Subtotal : | 148.00",
                "Payment : | 148.00", "Change Due : | 0.00")
    assert r.total == Decimal("148.00")
    r = receipt("SUB TOTAL | 10.00", "GRAND TOTAL | 1000", "CASH 20.00 MYR | 20.00", "CHANGE DUE | 10.00")
    assert r.total == Decimal("10.00")
    r = receipt("SUBTOTAL | 56.364", "PB1 | 5,636", "OTAL | 62.000", "CASH | 100,000", "Change | 38,000")
    assert r.total == Decimal("62000")          # no total keyword read: tendered - change, not the cash


def test_amount_noise_repair():
    from engines.extract_rules import _STYLE
    assert amounts_in("GRAND TOTAL. | 54.,600") == [Decimal("54600")]
    assert amounts_in("Total Incl. of GST | ↑48.00") == [Decimal("148.00")]
    assert amounts_in("TOTAL | 1.2,00") == [Decimal("12.00")]
    assert amounts_in("Total | .00") == []
    from engines.extract_rules import _repair_amounts
    for keep in ("13:47:26", "04-11-2026", "12.05.18", "No.5", "TOTAL", "1,234.56", "20'350.00"):
        assert _repair_amounts(keep) == keep
    tok = _STYLE.set("int3")
    try:
        assert amounts_in("TOTAL | 60.00") == [Decimal("60000")]
        assert amounts_in("Total | 66,5000") == [Decimal("66500")]
        assert amounts_in("TAX 10.00 %") == []
    finally:
        _STYLE.reset(tok)


def test_int3_receipt_repairs_a_short_zero_run():
    r = receipt("2 | Serbu 1 | 40.000", "2 | Choco Peanut Bread | 20.000", "TOTAL | 60.00", "CASH | 60.000",
                "CHANGED | 0")
    assert r.total == Decimal("60000")


def test_zero_vat_receipts():
    r = receipt("1 Ikkinchi navli un", "1.000 Kg X 24 000.00", "Narx | 24 000.00", "QQS s1z | 8",
                "MXIK | 01234567890123456", "To'lov uchun jami", "24 000.00 | UZS", "Jami QQS | 0.60")
    assert r.tax == Decimal(0)
    r = receipt("Hydrolife suv 1,5 л | 1*6,000=6,000", "В том числе НДС 0%", "ШК/А.л | 4780000000001/11144",
                "ОБЩИЙ | 6,000", "UzCard | В ТОМ ЧИСЛЕ НДС | D")
    assert r.tax == Decimal(0)
    r = receipt("1.000 dona X 10 000.00", "QQS siz | 0", "1.000 dona X 11 200.00", "QQS 12% | 1 200.00",
                "To'lov uchun jami | 21 200.00", "Jami QQS | 1 200.00")
    assert r.tax == Decimal("1200.00")


def test_receipt_vat_is_the_sum_of_per_item_lines():
    r = receipt("BC:4700000000001 | Narx1: 9'900.00*1Wr.=9'900.00s0'm", "MXIK: 01234567890 | sh.J. QQs 12,00%=1'060.71",
                "2.SHOK, BATON. KARAMEL 72GR TWIX XTRA.", "BC:4700000000002 | Narx: 12'500.00*1Wr.=12'500.00s0'm",
                "MXIK: 01234567891 | sh.J. QQs 12.00%=1'339.29", "CASHLESS =22'400.00", "JAMI =22'400.00")
    assert r.tax == Decimal("2400.00")
    r = receipt("1× 200 | = 200", "sh.J QQS (12%) | 21.43", "1× 300 | = 300", "sh.J QQS (12%) | 32.14",
                "Savdo: | 500,00", "sh.j. QQS: | 53,57", "To'landi: | 500,00")
    assert r.tax == Decimal("53.57")


def test_fiscal_sign_label_variants_and_drifted_value():
    assert receipt("FM ID | LG420230000001", "Fiskal imza | 431234567890", "Siz").fiscal.fiscal_sign == "431234567890"
    r = receipt("FM raqami: | LG420230000001 | 100060", "Virtual kassa S/R | 431234567890",
                "Fiskal belgi: | Shaxsiy karta", "Karta turi:")
    assert r.fiscal.fiscal_sign == "431234567890"
    r = receipt("RRN | 600000000001", "Fiskal belgi:", "Jami | 100")
    assert r.fiscal is None


def test_receipt_number_label_with_q_read_as_g():
    r = receipt("ana ragami: 1824 | Kassa raqami: 2", "Savdo ChekT: 152 | 23-11-2026 | 21:12",
                "FM raqani : LG420230000001 | Chek ragami: 66550")
    assert r.receipt_number == "66550"
    assert receipt("Chek ragami: 113691 K versiyai Pos V5.0", "Jami | 100").receipt_number == "113691"


def test_bare_chek_label_takes_the_drifted_number():
    r = receipt("STIR/JSHSHR | FARG'ONA SHAHRI | 301234567", "Sana va vaqt | Chek | 04-11-2026 13:47:26 | 36785",
                "Savdo raqami | 12345678901234")
    assert r.receipt_number == "36785"
    r = receipt("STIR/JSHSHR | ko'chasi, 1-uy | 301234567", "Sana va vaqt | Chek | 24-11-2026 20:24:10",
                "Savdo raqami | 12345678901234 | 22028", "Savdo")
    assert r.receipt_number == "22028"
    assert receipt("Sana | 03.11.2026 17:16", "Chek", "Operatsiya raqami | 21134").receipt_number is None


def test_masked_card_number_is_not_a_payment_or_an_item():
    r = receipt("1.000 Kg X 24 000.00 | 24 000.00", "Jami | 24 000.00", "Naqd | 0.00", "Naqdsiz | 24 000.00",
                "Karta | 860012******3456", "Turi | UZCARD")
    assert r.payment_method.value == "card"
    assert [i.total_price for i in r.items] == [Decimal("24000")]


def test_compact_items_need_a_clean_money_cell():
    r = receipt("1 Keks pishiriq", "1.000 Kg X 32 000.00 | Narx | 32 000.00", "QQS s1Z | 0",
                "Naqdsiz | 32 000.00", "Avtorizatsiya kodi | 735142", "TVR:0000000000 | AIP:0060", "Jami | 32 000.00")
    assert [(i.name, i.total_price) for i in r.items] == [("Keks pishiriq", Decimal("32000"))]
    r = receipt("anzil | Farg ona shahar, 64.", "Barkaol MFY Yangi asr | ko'chas1 130-uy", "Jami | 5 000.00")
    assert r.items == []


def test_two_line_items_name_above_numbers():
    r = receipt("ELEPHANT READ BEAN", "12,000 | 12,000", "chapsal twister donnut", "10,000 | 10,000",
                "2 | TOTAL | 22,000", "CASH | 22,000", "CHANGE | 0")
    assert [(i.name, i.total_price) for i in r.items] == [("ELEPHANT READ BEAN", 12000), ("chapsal twister donnut", 10000)]
    r = receipt("Arem Arem", "2 | 12.000 | 24.000", "Pepenero Pastel", "2 | 15.000 | 30.000", "Subtotal | Rp 54.000",
                "Tax (10.0%) | Rp 5.400", "Total | Rp 59.400", "Cash | Rp 100.000", "Change | Rp 40.600")
    assert [(i.name, i.total_price, i.quantity) for i in r.items] == [("Arem Arem", 24000, 2), ("Pepenero Pastel", 30000, 2)]


def test_total_word_misread_by_one_letter():
    r = receipt("Item 2 | SubTotal Incl GST | 41.20", "Tota | 41.20", "Cash | 512.00", "Change | 470.80")
    assert r.total == Decimal("41.20")
    assert receipt("SUBTOTAL | 56.364", "PB1 | 5,636", "OTAL | 62.000", "CASH | 100,000").total == Decimal("62000")


def test_shop_name_wrapped_over_two_rows():
    r = receipt("HOME MASTER HARDWARE &", "ELECTRICAL", "NO.113G & 115G, JALAN GETIA GEMEILANG",
                "Company Reg No. :SA03711551-P")
    assert r.merchant_name == "HOME MASTER HARDWARE & ELECTRICAL"
    r = receipt("LIAN CHI PU TIAN VEGETARIAN", "RESTAURANT SDN BHD", "1095514-X", "54,JALAN SS23/11.")
    assert r.merchant_name == "LIAN CHI PU TIAN VEGETARIAN RESTAURANT SDN BHD"
    r = receipt("PREMIO", "PREMIO STATIONERY SDN BHD", "(Co. No.: 123769-W)")
    assert r.merchant_name == "PREMIO STATIONERY SDN BHD"


def test_due_and_payable_are_total_words():
    r = receipt("201026 SCONE - M | 7.50 | 0 | 7.50 S", "Rounding Adj | 0.00", "Due | 7.50", "Change | 12.50",
                "(Total Included 6ST & 6% : 0.42)")
    assert r.total == Decimal("7.50")
    r = receipt("Total : | 25.44", "Rounding Adjustment: | 0.01", "Amount To Be Paid : | 25.45",
                "Cash Received : | 25.50", "Change : | 0.05")
    assert r.total == Decimal("25.45")


def test_integer_glued_to_letters_is_not_money():
    assert amounts_in("Total Incl, 6ST@6% | RM 3.30") == [Decimal("3.30")]
    assert amounts_in("65000so'm") == [Decimal("65000")]
    assert receipt("9068739 | 1 X 3.30 | 3.30", "Total Incl, 6ST@6% | RM 3.30", "CASH | RM 3.30").total == Decimal("3.30")


def test_space_before_decimal_point():
    assert amounts_in("8 | TOTAL | 26 .50") == [Decimal("8"), Decimal("26.50")]
    assert receipt("Grand Total | RM8 .35", "Cash | RM10.50", "Change | RM2.15").total == Decimal("8.35")


def test_vat_rate_consistency():
    r = receipt("1 S-Ovaltine | 20,000 | 20,000", "PB1: | 1,818", "Subtotal: | 18,181", "Total: | 20,000",
                "Cash: | 100,000", "CHANGE: | 80,000", "10% Tax Included")
    assert r.tax == Decimal("1818")
    r = receipt("ЧИЗБУРГЕР ЛАНЧ БОКС | 88000.00", "Umumiy to'lov: | 9428.57 | 88000.00",
                "Sh. J. QQS: 12% | 88000.00", "BANKCARD | 88000.00")
    assert r.tax == Decimal("9428.57")


def test_subttl_ends_the_item_region():
    r = receipt("GRILLED BABY POTATO (R | 50,500", "TRUFFLE CREAM | 76,000", "SUBTTL | 126,500", "SUC CHG 6% | 7,590",
                "PB1 10% | 13,409", "TOTAL | 147,499")
    assert [i.name for i in r.items] == ["GRILLED BABY POTATO (R", "TRUFFLE CREAM"]


def test_printed_zero_price_modifier_is_an_item():
    r = receipt("Seaweed Chicken | 42,000", "- Sedang | 0", "Total | 42,000", "Cash | 50,000", "Change | 8,000")
    assert [(i.name, i.total_price) for i in r.items] == [("Seaweed Chicken", 42000), ("- Sedang", 0)]


def test_item_name_not_a_unit_and_from_the_left_cell():
    r = receipt("Продавец", "Hydrolife suv 1,5 л | 1*6,000=6,000", "ОБЩИЙ | 6,000")
    assert [i.name for i in r.items] == ["Hydrolife suv 1,5 л"]
    r = receipt("Лонг Чикен", "dona 1,00 x 35208,33 = | 35208,33", "Jami | 35208,33")
    assert [i.name for i in r.items] == ["Лонг Чикен"]


def test_shop_name_suffix_split_or_alone_and_boilerplate_skipped():
    assert receipt("SIMPLIFIED TAX INVOICE", "AA PHARMACY", "SUBANG HEALTHCARE SDN | BHD",
                   "1118258-K").merchant_name == "SUBANG HEALTHCARE SDN BHD"
    assert receipt("Nandos.", "PERi-PERI CHICKEN", "Nando's Chickenland Malaysia", "Sdn Bhd",
                   "Nando's 1 Mont Kiara").merchant_name == "Nando's Chickenland Malaysia Sdn Bhd"
    r = receipt("A0315", "TQ FOR SHOPPING WITH myNEWS.com", "PAGOH REST AND SERVICE AREA", "LOT R1, KWS REHAT")
    assert r.merchant_name == "PAGOH REST AND SERVICE AREA"
    assert receipt("Cele | R", "MBB | 264100", "KEDAI PAPAN YEW CHUAN", "(0005583085-K)").merchant_name == \
        "KEDAI PAPAN YEW CHUAN"


def test_russian_inn_check_digits_and_ocr_label():
    from engines.extract_rules import _ru_inn
    assert _ru_inn("1234567894") and _ru_inn("123456789047")           # made-up, valid check digits
    assert not _ru_inn("1234567890") and not _ru_inn("123456789040")
    # "ИНН" read as Latin "MHH"; the cash register number on the same row is not the INN
    r = receipt("ООО \"РОМАШКА\"", "PH KKT 0000000000000000 MHH 1234567894", "ИТОГ | 100.00")
    assert r.merchant_tax_id == "1234567894"
    assert receipt("ИНН 1234567890", "ИТОГ | 100.00").merchant_tax_id is None   # wrong check digit


def test_russian_legal_name_below_the_register_header():
    rows = ["ОНЛАЙН-КАССА", "КАССОВЫЙ ЧЕК", "ПРИХОД", "Смена 12", "Кассир 1", "Хлеб | 50.00", "Молоко | 50.00",
            "ИТОГ | 100.00", "000 \"РОМАШКА\"", "MHH 1234567894"]
    assert receipt(*rows).merchant_name == "ООО \"РОМАШКА\""          # zeros read for "ООО" become "ООО"
    assert receipt("АО \"ТОРГОВЫЙ ДОМ\"", "ИТОГ | 10.00").merchant_name == "АО \"ТОРГОВЫЙ ДОМ\""


def test_date_joined_to_time_by_underscore():
    assert receipt("АВТОМАТ: 0000000000000000 17.10.25_11:21", "ИТОГ | 10.00").date == dt.date(2025, 10, 17)


def test_dot_leaders_before_an_amount_and_misread_itog():
    assert amounts_in("ИТОГ: ..39.99") == [Decimal("39.99")]
    assert amounts_in("ВКЛЮЧАЯ НАЛОГИ .202.69") == [Decimal("202.69")]
    assert amounts_in("Total .00") == []                       # a lone ".00" is still a misread
    assert receipt("Хлеб | 1.000*39.99 =39.99", "НТОГ =39.99").total == Decimal("39.99")   # "ИТОГ" read as "НТОГ"


def test_russian_inn_label_misreads_and_split_digits():
    assert receipt("HHH 123456789047", "ИТОГ | 100.00").merchant_tax_id == "123456789047"    # "ИНН" read as "HHH"
    assert receipt("ИНН: 1234567 894", "ИТОГ | 100.00").merchant_tax_id == "1234567894"     # printed with a space


def test_item_split_over_cells_and_name_on_the_same_line():
    r = receipt("ООО \"РОМАШКА\"", "ПИРОЖОК С КАПУСТОЙ 1/80 | 79.00 | *2 =158.00",
                "Хлеб HAC 10% 50.00*1 ШТ. =50.00", "ИТОГ | =208.00")
    assert [(i.name, i.quantity, i.total_price) for i in r.items] == [
        ("ПИРОЖОК С КАПУСТОЙ 1/80", Decimal(2), Decimal("158.00")), ("Хлеб", Decimal(1), Decimal("50.00"))]
    # a price label before the numbers is no name: the name is the row above
    r = receipt("Sut 1L", "Narxi: 3400.00*1Wt.=3400.00", "Jami | 3400.00")
    assert [i.name for i in r.items] == ["Sut 1L"]


def test_total_before_discount_dates_and_document_numbers_are_not_the_total():
    r = receipt("Хлеб | 338.00", "Итого без скидки | 507.00", "Скидка | 169.00", "ИТОГ | 338.00")
    assert r.total == Decimal("338.00")
    assert Decimal("2025") not in amounts_in("Дата изготовления: 05/10/2025 13:31")
    assert amounts_in("Продажа №1949") == []


def test_paid_amount_beats_a_misread_total_when_the_items_add_up_to_it():
    r = receipt("Хлеб | 1*385.00 =385.00", "Молоко | 1*400.00 =400.00", "НТОГ | =78.00", "БЕЗНАЛИЧНЫМИ | =785.00")
    assert r.total == Decimal("785.00")
    # with change given, the paid amount is the tendered cash, not the total
    r = receipt("Хлеб | 1*385.00 =385.00", "ИТОГ | =385.00", "НАЛИЧНЫМИ | =500.00", "СДАЧА | =115.00")
    assert r.total == Decimal("385.00")


def test_bank_and_fiscal_operator_are_not_the_seller_and_a_form_alone_takes_the_next_row():
    assert receipt("ПАО СБЕРБАНК", "Пятёрочка", "ИТОГ | 100.00").merchant_name == "Пятёрочка"
    assert receipt("ОНЛАЙН-КАССА", "АТОЛ", "Пятёрочка", "ИТОГ | 100.00").merchant_name == "Пятёрочка"
    r = receipt("ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ", "\"РОМАШКА\"", "ИТОГ | 10.00")
    assert r.merchant_name == "ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ \"РОМАШКА\""


def test_item_name_left_of_price_qty_total_and_vat_notes_are_no_names():
    r = receipt("HAC 5%", "филе Курочка Ряба | HAC 5% | 255.00*1 ШТ. =255.00", "ИТОГ | =255.00")
    assert [(i.name, i.total_price) for i in r.items] == [("филе Курочка Ряба", Decimal("255.00"))]
    # a barcode cell is no name: the name stays the row above
    r = receipt("SUV GAZLANMAGAN 1,5L", "BC:4700000000001 | 3400.00*1 dona=3400.00", "Jami | 3400.00")
    assert [i.name for i in r.items] == ["SUV GAZLANMAGAN 1,5L"]


def test_indonesian_restaurant_tax_words():
    r = receipt("Nasi Goreng | 17,272", "Subtotal | 17,272", "PB1: | 1,727", "Total | 18,999")
    assert r.tax == Decimal("1727")
    assert [i.name for i in r.items] == ["Nasi Goreng"]          # the tax row is no item
