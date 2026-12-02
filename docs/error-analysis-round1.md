# Error analysis, round 1 (dev data only)

Produced by a multi-agent workflow: one analyst per field read the DEV failure dumps
(Uzbek, SROIE-dev, CORD-validation) plus the source code, grouped failures by root cause and
proposed general rule changes. Review by 3 skeptic lenses (generality / regression /
diagnosis) was interrupted by network failures: only the DATE proposals were reviewed.
The TOTAL analyst did not finish.

**Status (2026-12-03):** implemented one at a time on branch `round1`; what was kept, what was
rejected and why, and the before/after sealed-test numbers are in the README section
"Round 1 results". The total analysis was redone by hand from the dev dumps (non-total "total"
lines, rounding, tendered minus change).

Long digit runs (tax IDs, fiscal signs) and personal names from the unlicensed Uzbek
dataset are masked as `<id>` / `<person name>`.

## Analyst: date

| Root cause | Kind | Count | Datasets |
|---|---|---|---|
| Damaged separator inside an intact D/M/YYYY date | ocr_upstream | 3 | uzbek, sroie |
| Date glued to a preceding number | ocr_upstream | 1 | sroie |
| Month name misread | ocr_upstream | 1 | sroie |
| Year digit misread, date rejected by the year range | unfixable_ocr_error | 2 | sroie |
| Printed date one day off gold on a RE-PRINT receipt | unfixable_ocr_error | 1 | sroie |
| No date text in the OCR rows (holdout only) | ocr_upstream | 2 | uzbek |

### P1: Whole-receipt fallback: OCR-tolerant D/M/YYYY reader (look-alike, space or dropped separator)
- **Kind / target:** rule_gap / `engines/extract_rules.py::_date_time (new helper _ocr_date; schemas/normalize.py::parse_date untouched)`
- **Evidence:** 3 receipts from uzbek, sroie; estimated fixed: 3
- **Change:** Add a new helper _ocr_date(text) in engines/extract_rules.py. _date_time uses it ONLY as a whole-receipt fallback: after the existing loop, `if not found:` loop over the rows again with d = _ocr_date(row.text). Keep everything else the same: the OTHER_DATE_WORDS skip, the 2015<=year<=2035 check, the time taken from the text after the year, and the preferred/most-frequent/latest pick. Do not touch schemas/normalize.py::parse_date: the dataset loaders use it to parse gold. ROW GATE: _has(text, SALE_DATE_WORDS) or a COLON clock CLOCK = r'(?<!\d)([01]?\d|2[0-3]):[0-5]\d(?!\d)'. Use the colon only: the existing time regex also accepts '.', which would let every '12.50' price row through. YEAR: always 4 digits, 19xx/20xx, not followed by a digit or a decimal part. Read day-first like parse_date (_make_date(y, b, a) or _make_date(y, a, b), importing _make_date from schemas.normalize). Use finditer and return the first VALID date, so an invalid match does not end the search. FORMS: (a) A look-alike or space separator: OCR_DMY = r'(?<!\d)(\d{1,2})(\s*[-/.,~_–—−]\s*|\s+)(\d{1,2})(\s*[-/.,~_–—−]\s*|\s+)((?:19|20)\d{2})(?!\d|[.,]\d)'. Skip a match whose two separators are BOTH whitespace (if not (m[2].strip() or m[4].strip()): continue), because '03 11 2026' could be phone or amount digits. Never add ':' to the separator class, because it would match HH:MM:SS times. (b) One dropped separator, ONLY directly after a date keyword, because NNNN/YYYY document numbers are common elsewhere: for k in re.finditer(r'(?<![^\W\d_])(?:date|sana|дата)[^\W\d_]*\s*[:.]?\s*', text, re.I): m = DROPPED.match(text, k.end()), where DROPPED = r'(\d{2})(\d{2})[-/.~]((?:19|20)\d{2})(?!\d)|(\d{2})[-/.~](\d{2})((?:19|20)\d{2})(?!\d)'. This reads 'DATE: 2504/2017' as 25/04/2017, and also '25/042017'.
- **Why general:** Language-independent: separator classes, a 4-digit year and keyword position, using the existing SALE_DATE_WORDS. The evidence covers two datasets and three unrelated merchants (the Uzbek pharmacy r04, Restoran Wan Sheng and Yong Cen Enterprise).
- **Regression risks:** It runs only when no row produced a strict, in-range date, so no receipt that has a date today (right or wrong) can change. The worst case turns a None into a wrong date. The keyword-or-colon-clock gate and the 4-digit 19xx/20xx year keep item, phone and amount rows out. Matches with two whitespace separators are skipped, ':' is excluded, and form (b) needs the keyword directly before it. Gold parsing does not change because parse_date is not touched.
- **Test:** rows `Sana 03 11.2026 17.18 | Chek 166` → `2026-11-03`
- **Test:** rows `Invoice No | 0412/2018 / Date | :06-05~2018 12:43:19` → `2018-05-06`
- **Test:** rows `RECEIPT #: CS00033890 DATE: 2504/2017 / SALESPERSON : | TIME: 07:53:00` → `2017-04-25`

### P2: Read a D/M/YYYY date glued to a preceding number (no left word boundary)
- **Kind / target:** rule_gap / `engines/extract_rules.py::_date_time (extra form in _ocr_date)`
- **Evidence:** 1 receipts from sroie; estimated fixed: 1
- **Change:** The root cause is the \b before the day in parse_date's D/M/Y pattern. In '#19536001/06/2018' digits are glued on the left, so no match can start at '01'. Placement matters: parse_date's 8-digit branch then matches '19536001' and RETURNS None, so a fallback added inside parse_date after that branch would never run. Fixing that branch alone does not fix this receipt. Add this form to _ocr_date, after forms (a) and (b) of P1. If P1 is not taken, create _ocr_date with only this form, the same keyword-or-colon-clock gate (CLOCK = r'(?<!\d)([01]?\d|2[0-3]):[0-5]\d(?!\d)' or _has(text, SALE_DATE_WORDS)) and the same whole-receipt fallback in _date_time (only `if not found:`), leaving parse_date untouched. Pattern: GLUED = re.compile(r'(\d{2})([-/.])(\d{2})\2((?:19|20)\d{2})(?!\d|[.,]\d)'), with NO left boundary. Return the first finditer match that _make_date accepts, reading day-first. Scanning left to right, the day is always the two digits just before the first separator, so '#19536001/06/2018' gives 01/06/2018. The match needs the same separator twice (backreference) and a 4-digit year.
- **Why general:** Language-independent, but the evidence is ONE receipt in ONE dataset (Kedai Runcit ZBH). There is no Uzbek case.
- **Regression risks:** If the true day is a single digit, the glued digit becomes its tens digit ('...2' + '1/06/2018' gives 21/06/2018). This is limited by the required shape (same separator twice, 4-digit year), the keyword-or-colon-clock gate, and running only when the receipt has no strict date. Without the gate, a document number like 'INV 0012/03/2019' would be read as 12/03/2019.
- **Test:** rows `#19536001/06/2018 | 6:31 / 01 CLERKO1 | 000000 / INVOICE NO : 052949` → `2018-06-01`
- **Test:** rows `INV 0012/03/2019 | RM 12.50` → `None`

### P3: Fuzzy English month token ('25 My 2017' -> May)
- **Kind / target:** rule_gap / `engines/extract_rules.py::_date_time (extra form in _ocr_date)`
- **Evidence:** 1 receipts from sroie; estimated fixed: 1
- **Change:** Add this form to _ocr_date, after the P1/P2 forms. If those are not taken, create _ocr_date with only this form, the same keyword-or-colon-clock gate (_has(text, SALE_DATE_WORDS) or CLOCK = r'(?<!\d)([01]?\d|2[0-3]):[0-5]\d(?!\d)') and the same whole-receipt fallback in _date_time (only `if not found:`), leaving parse_date untouched. Pattern: MONTH_DMY = re.compile(r'(?<!\d)(\d{1,2})[\s\-/.]*([a-z]{2,9})\.?[\s\-/.,]+((?:19|20)\d{2})(?!\d|[.,]\d)', re.I). For each finditer match, let tok = m[2].lower(). If tok[:3] is an English month in _MONTHS (as parse_date checks), use it. Otherwise, if 2 <= len(tok) <= 4, use the month whose 3-letter abbreviation is at Levenshtein distance <= 1 from tok, but ONLY if exactly one month qualifies. So 'my' gives May, while 'ju' (Jun or Jul) and 'ma' (Mar or May) are skipped. A 6-line DP is enough for the distance. Return the first match that gives a valid date. English months only: no Russian, Uzbek or Malay forms, because no failing receipt needs them.
- **Why general:** Covers English month abbreviations, which are in scope. The evidence is ONE receipt in ONE dataset (Segi Cash & Carry).
- **Regression risks:** A unit word one edit away from exactly one month could be read as that month ('4 NOS 2018' would give Nov). This is limited by the one-closest-month rule, the year check (a year followed by a decimal part, as in the amount '2018.00', is rejected), the keyword-or-colon-clock gate, and running only when the receipt has no strict date.
- **Test:** rows `Invoice No | 34867 / Date | 25 My 2017 09:41m` → `2017-05-25`
- **Test:** rows `Date | 12 Ju 2018 10:22` → `None`
- **Test:** rows `4 NOS 2018.00 | 4036.00` → `None`

## Analyst: vat

| Root cause | Kind | Count | Datasets |
|---|---|---|---|
| English tax keyword not recognized (Tax / TAX 10% / Tax (10.0%) / Tax--) | rule_gap | 9 | cord-val |
| Non-English tax label in a tax-exclusive summary block (PB1 / Pb 1 / PAJAK / P.Rest / Pajak Resto) | rule_gap | 14 | cord-val |
| Upside-down page / rotated amounts (orientation) | ocr_upstream | 5 | cord-val |
| Per-item VAT lines only; the receipt-level VAT must be their sum | rule_gap | 3 | uzbek |
| OCR-misread VAT keyword (QQS -> QOS / QQ5 / QS) | ocr_upstream | 2 | uzbek |
| Zero VAT misread as small non-zero ('Jami QQS 0.00' -> 0.60 / 8.00) while the item says 'QQS siz' | ocr_upstream | 2 | uzbek |
| 'НДС 0%' not read as zero; next-row fallback grabs a barcode fragment | rule_gap | 1 | uzbek |
| VAT label and value split across merged rows (skewed two-column KFC layout) | layout | 2 | uzbek |
| VAT value absent from OCR | unfixable_ocr_error | 2 | uzbek |

### P1: VAT keyword coverage: English tax words plus OCR-tolerant QQS, and a percent-with-space skip
- **Kind / target:** rule_gap / `engines/extract_rules.py::_vat / _vat_amount / amounts_in`
- **Evidence:** 11 receipts from cord-val, uzbek; estimated fixed: 11
- **Change:** (1) One keyword regex for both the row test in _vat and the slice in _vat_amount, searched on the ORIGINAL text with re.I. Today m.end() comes from kw(text), which drops apostrophes, so the slice of text is shifted whenever an apostrophe precedes the keyword (e.g. To'landi ... QQS).
VAT_KEY = re.compile(r'(?<![^\W\d_])(?:qqs|q[o0]s|qq5|[o0]qs|ққс|ндс|vat|tax(?:es)?|gst|hst|pst|sst)(?![^\W\d_])'
                     r'|(?<![^\W\d_])sh\.?\s*j\.?\s*q{1,2}[s5](?![^\W\d_])', re.I)   # 2nd branch: 'Sh. J. QS' = shu jumladan QQS with a dropped Q
EN_TAX = ('tax', 'taxes', 'gst', 'hst', 'pst', 'sst', 'vat')
def _is_vat_row(text):
    if not VAT_KEY.search(text): return False
    if _has(text, EN_TAX):
        if _has(text, ('invoice', 'reg*', 'id', 'no', 'number', 'code')): return False   # TAX INVOICE, GST Reg No, VAT No
        if _has(text, ('incl*', 'excl*', 'before', 'after', 'without')) and _has(text, ('total', 'amount', 'amt', 'subtotal', 'sub total')): return False   # 'TOTAL INCL. GST | 9.60' is a total
    return True
_vat: use _is_vat_row(row.text) instead of _has(row.text, VAT_WORDS). _vat_amount: m = VAT_KEY.search(text); values = amounts_in(text[m.end():]).
Keep the English words OUT of NOT_TOTAL and NOISE_WORDS, so a 'TOTAL INCL. GST' row still votes for the total.
(2) amounts_in: skip a percentage even when a space comes before '%'. Replace  text[m.end():m.end() + 1] == '%'  with  re.match(r'\s?%', text[m.end():])  (on 'TAX 10.00 % | 5,164' it currently returns 10.00).
- **Why general:** Two datasets and 11 merchants. English tax words are in product scope (UK/US/MY/SG/AU receipts). The QQS variants are generic OCR confusions (Q read as O or 0, S read as 5, a dropped Q after 'sh.j'), not shop-specific strings. Ranked first because it is the lowest-risk base change; P2 is a fallback that runs only when P1 finds nothing.
- **Regression risks:** 'tax' also appears in headers and total lines. The exclusions handle 'TAX INVOICE', 'GST Reg No', 'VAT No' and 'TOTAL INCL. GST' / 'Total incl. tax'; without them a labeled 'Total incl. tax | 39.600' would be returned as VAT. The English words must stay out of NOT_TOTAL so SROIE-style 'TOTAL INCL. GST' totals keep voting. 'qos'/'qq5' match only as whole words, and 'qs' only after 'sh.j'. The percent-with-space change is in amounts_in, so it also affects totals, but a number followed by ' %' is never money. CORD receipts that now pass with None would fail if their gold leaves out a printed 'Tax' (none seen).
- **Test:** rows `TAX INVOICE / Sub Total | Rp 36.000 / Tax (10.0%) | Rp 3.600 / Total incl. tax | Rp 39.600` → `3600 ('TAX INVOICE' and the 'Total incl. tax' total line are not VAT rows; the 10.0% rate is skipped)`
- **Test:** rows `A.MINERAL EOTO... | 8.000 | 8.000 / TAX 10.00 % | 5,164 / MIOL ONO | 56,800` → `5164 (not 10.00: a percentage with a space before % is skipped)`
- **Test:** rows `1× 500 | =500 / sh.J QQS (12%) | 53,57 / 1× 3700 | = 3 700 / sn J. QQS (12%) | 396.43 / 1× 200 | = 200 / sh.J QQ5 (12%) | 21.43 / Savdo: | 4400,00 / sh.j. QOS: | 471,43 / To'landi: | 4400,00` → `471.43`

### P2: Subtotal-anchored arithmetic: find the tax row because Subtotal + adjustments = Total, whatever its label
- **Kind / target:** rule_gap / `engines/extract_rules.py::_vat (new helper _tax_by_arithmetic)`
- **Evidence:** 12 receipts from cord-val; estimated fixed: 12
- **Change:** New helper; _vat calls it only when no keyword row produced a value (before the P5 rate-only fallback):
SUBTOTAL_WORDS = ('subtotal', 'sub total', 'sub-total', 'subttl', 'sub ttl', 'net total', 'items')
NOT_TAX_ADJ = ('service', 'svc', 'srv', 'chg', 'charge', 'discount', 'disc', 'rounding', 'round*', 'tip*', 'gratuity', 'delivery', 'packaging', 'bag', 'cash', 'card', 'change', 'paid')
def _tax_by_arithmetic(rows):
    for s, row in enumerate(rows):
        if not _has(row.text, SUBTOTAL_WORDS): continue
        vals = amounts_in(row.cells[-1].text)
        if not vals or vals[-1] <= 0: continue
        base, adj = vals[-1], []
        for j in range(s + 1, min(s + 7, len(rows))):
            cell = rows[j].cells[-1].text
            v = amounts_in(cell)
            if not v: continue
            a = -v[-1] if cell.lstrip().startswith('-') else v[-1]       # rightmost amount; '-Rp34,363' is negative
            if adj and abs(base + sum(x for _, x in adj) - a) <= max(Decimal('0.02'), base * Decimal('0.0001')):
                # row j closes the sum, so it is the total (no total keyword needed: 'OTAL | 62.000')
                tax = [x for t, x in adj if x > 0 and not _has(t, NOT_TAX_ADJ)]
                if len(tax) == 1 and base * Decimal('0.005') <= tax[0] <= base * Decimal('0.25'):
                    return tax[0]
                break
            adj.append((rows[j].text, a))
    return None
On its own it would also fix 8 of P1's 9 English-labelled CORD cases (20 in all); the estimate counts only the 12 that P1 leaves.
- **Why general:** One dataset (CORD), but 12 different restaurants, and no Indonesian keyword is used. The anchor is an English subtotal word ('items' only for 0059), the exclusions are English service/discount words, and the decision is pure arithmetic. It also covers English tax-exclusive receipts ('Subtotal / Sales Tax / Total'). It cannot fire on Uzbek/Russian receipts: they have no subtotal word, and their VAT is included, so Subtotal + VAT does not equal Total.
- **Regression risks:** When a non-English service, packaging or delivery line is the only adjustment, it is reported as tax (e.g. 'Biaya Layanan | 5,000' on a CORD receipt with no tax, whose gold is 0). Mitigations: the English exclusion list, the 0.5%-25%-of-subtotal guard, the exact sum check, and running only when no keyword VAT has a value. The 'items' anchor is only for 0059 and can be dropped if it proves noisy.
- **Test:** rows `SUBTTL | 243,000 / SUC CHG 6% | 14,580 / PB1 10% | 25,758 / TOTAL | 283,338 / UISA | 283,338` → `25758 (service row excluded by 'chg'; 243,000 + 14,580 + 25,758 = 283,338)`
- **Test:** rows `SUBTOTAL | 56.364 / PB1 | 5,636 / OTAL | 62.000 / CASH | 100,000 / Change | 38,000` → `5636 (the row that closes the sum is the total, even with 'TOTAL' misread)`
- **Test:** rows `Subtotal | 100,000 / Service | 5,000 / Total | 105,000` → `None (only a service adjustment, no tax row)`

### P3: Zero-VAT handling: 'VAT 0%' = 0, an ID-safe next-row fallback, and a VAT-free consistency override
- **Kind / target:** rule_gap / `engines/extract_rules.py::_vat_amount / _vat`
- **Evidence:** 3 receipts from uzbek; estimated fixed: 3
- **Change:** (a) _vat_amount: return 0 not only for 'qqs siz' / 'без ндс', but also for exemption words and for a zero rate with no positive amount after the keyword:
VAT_FREE = re.compile(r'qqs\s*s[i1l][z2]|без\s*ндс|ққс\s*сиз|ндс\s*не\s*облаг|(?:vat|tax)\s*(?:exempt|free)|non-?taxable')
ZERO_RATE = re.compile(r'(?:qqs|ққс|ндс|vat|tax|gst)\W{0,3}0+(?:[.,]0+)?\s*%')   # 'В том числе НДС 0%' -> 0; 'НДС 10%' does not match
(b) _vat next-row fallback: add  and not re.search(r'\d{9,}|\d\s*/\s*\d', nxt)  to its condition, so ID/barcode rows such as 'ШК/А.л | <id>/11144' are never read as VAT.
(c) _vat, checked BEFORE returning a labeled value (pass total: tax=_vat(rows, total_row, total)). Return 0 when all of these hold: the labeled receipt-level value v > 0; every other VAT candidate is a VAT-free marker (none positive); the number of markers >= the number of item lines (rows matching QTY_PRICE or PRICE_QTY_TOTAL); and v < Decimal('0.005') * total. In r08/r19, 'Jami QQS 0.00' was misread as 0.60 / 8.00.
- **Why general:** Language-independent consistency and number logic; the VAT-free words cover Uzbek, Russian and English. r08 and r19 are different shops on ERA POS; h11 is another POS with a Russian layout. One dataset only.
- **Regression risks:** (c) could zero a real small VAT if a taxed item's VAT line was lost AND the item count is underestimated, which is why both guards must hold (markers >= item lines AND v < 0.5% of total). (b) drops a legitimate next-row value only when that row also has a 9+-digit ID or a slash-joined number. (a) cannot match 'НДС 10%' or 'QQS 12%', because the zero must start the number.
- **Test:** rows `1 Ikkinchi navli un / 1.000 Kg X 24 000.00 / Narx | 24 000.00 / QQS s1z | 8 / MXIK | <id> / To'lov uchun jami / 24 000.00 | UZS / Jami QQS | 0.60` → `0`
- **Test:** rows `Hydrolife suv 1,5 л | 1*6,000=6,000 / В том числе НДС 0% / ШК/А.л | <id>/11144 / ОБЩИЙ | 6,000 / UzCard | В ТОМ ЧИСЛЕ НДС | D` → `0`
- **Test:** rows `1.000 dona X 10 000.00 / QQS siz | 0 / 1.000 dona X 11 200.00 / QQS 12% | 1 200.00 / To'lov uchun jami | 21 200.00 / Jami QQS | 1 200.00` → `1200.00 (mixed receipt: one item has positive VAT, so no override)`

### P4: Per-item vs receipt-level VAT: sum the item lines when no receipt-level line is found
- **Kind / target:** rule_gap / `engines/extract_rules.py::_vat`
- **Evidence:** 3 receipts from uzbek; estimated fixed: 2
- **Change:** Replace the tail of _vat (return total_vat if total_vat is not None else last) with:
cands = [(i, v, labeled, has_rate)]   # labeled = row has jami/итого/всего/total/jam; has_rate = '%' in row.text
if any labeled: return the last labeled value   (after P3c)
vals = [c.v for c in cands]
for k in range(len(vals) - 1, 0, -1):    # a line equal to the sum of the lines above it is the receipt VAT (r09: 471.43 = 53.57 + 396.43 + 21.43)
    if abs(vals[k] - sum(vals[:k])) <= Decimal('0.02'): return vals[k]
ref = first row index > cands[0].i with _has(text, TOTAL_WORDS) and not _has(text, NOT_TOTAL)   # the first total row AFTER the first VAT line, so a card-slip 'To'lov qilish' above the items (h08) no longer makes every item line receipt-level
after = [c.v for c in cands if c.i >= ref]
if after: return after[-1]
if not cands[-1].has_rate and any(c.has_rate for c in cands[:-1]): return vals[-1]   # an unrated 'sh.j. QQS:' after rated item lines
return sum(vals)                          # only per-item lines printed: receipt VAT = their sum
- **Why general:** Independent of language and layout: VAT is additive, so a receipt that prints only per-item VAT must report their sum. Three merchants with different item formats ('Narx*1Wt.=' lines, 'SH.J. QQS 12% | 562,71 so'm', Burger King). One dataset only. h08 is plausible but cannot be checked (rows omitted), so it is not counted.
- **Regression risks:** If OCR misses one per-item line while an unlabeled receipt-level line sits before the total row, the sum double counts. The sum-equality rule and the 'unrated line after rated item lines' rule cover the shapes seen (r09). Duplicate VAT lines ([v, v]) are caught by sum-equality. Receipts with one candidate are unchanged. Moving the position reference to the first total row after the first VAT line changes results only when a total word precedes every VAT line (card slips).
- **Test:** rows `BC:<id> | Narx1: 9'900.00*1Wr.=9'900.00s0'm / MXIK: <id> | sh.J. QQs 12,00%=1'060.71 / 2.SHOK, BATON. KARAMEL 72GR TWIX XTRA. / BC:<id> | Narx: 12'500.00*1Wr.=12'500.00s0'm / MXIK: <id> | sh.J. QQs 12.00%=1'339.29 / CASHLESS =22'400.00 / JAMI =22'400.00` → `2400.00`
- **Test:** rows `Картофель фри 60 | 1-dOnA 5 252 so'm / SH.J. QQS 12% | 562,71 so'm / Pepsi Cola 0,26 л | 1-dONa 4 596 so'm / SH.J. QQS 12% | 492,43 s0'm / Jami: | 9 848 so'm` → `1055.14`
- **Test:** rows `1× 200 | = 200 / sh.J QQS (12%) | 21.43 / Savdo: | 4400,00 / sh.j. QQS: | 471,43 / To'landi: | 4400,00` → `471.43 (an unrated line after rated item lines is the receipt total; not 492.86)`

### P5: Rate consistency: a printed VAT rate r% picks the printed amount closest to Total*r/(100+r)
- **Kind / target:** layout / `engines/extract_rules.py::_vat (new helper _rate_check(rows, i, v, total))`
- **Evidence:** 2 receipts from uzbek, cord-val; estimated fixed: 2
- **Change:** def _rate(text):
    m = re.search(r'(?<![\d.,])(\d{1,2}(?:[.,]\d{1,2})?)\s*%', text)
    r = Decimal(m[1].replace(',', '.')) if m else None
    return r if r and 0 < r <= 30 else None
def _rate_check(rows, i, v, total):
    r = _rate(rows[i].text)
    if total is None or not r: return v
    e = total * r / (100 + r)        # VAT included (UZ 12%) or added on top (CORD 10%, also on subtotal + service): both give T*r/(100+r)
    tol = max(e * Decimal('0.005'), Decimal('0.02'))
    if v is not None and abs(v - e) <= tol: return v
    for j in sorted(range(i - 8, i + 9), key=lambda k: abs(k - i)):    # own row, then neighbours, then the summary block
        if 0 <= j < len(rows):
            hit = next((a for a in amounts_in(rows[j].text) if abs(a - e) <= tol), None)
            if hit is not None: return hit
    return v                          # mixed-rate receipts legitimately have VAT < e
Apply it to a value _vat took from ONE row (labeled, positional, sum-equality or single candidate), using that row; skip it when P4 summed several lines. Also apply it to a rate-only VAT row when no candidate has a value ('10% Tax Included'), with v=None. Pass total into _vat.
- **Why general:** Pure number logic. It holds both when VAT is included in prices (UZ 12%) and when tax is added on top (CORD 10%, even when charged on subtotal + service, since T = (S + svc)*1.1). It handles the case where the keyword is on one row and the value drifted to an adjacent row through row merging. Two datasets, one receipt each.
- **Regression risks:** It acts only when the extracted value disagrees with the printed rate. Mixed-rate receipts (some VAT-free items) keep their value unless an unrelated amount within 0.5% of T*r/(100+r) lies within 8 rows (unlikely). A wrong total gives a wrong e; that usually finds no match and keeps v. It requires passing total into _vat.
- **Test:** rows `Umumiy to'lov: | 9428.57 | 88000.00 / Sh. J. QQS: 12% | 3ANKCARD (HUMO - UZCARD - VI | 88000.00 / 437**482 / 0.00` → `9428.57 (total 88000; 88000*12/112 is printed on the row above)`
- **Test:** rows `1 S-Ovaltine | 20,000 | 20,000 / PB1: | 1,818 / Subtotal: | 18,181 / Total: | 20,000 / Cash: | 100,000 / CHANGE: | 80,000 / 10% Tax Included` → `1818 (rate-only row: 20,000*10/110 = 1818.18, printed as 1,818)`

## Analyst: ids

| Root cause | Kind | Count | Datasets |
|---|---|---|---|
| ERA header: 'Chek' number split from its label by row drift/merge (receipt_number) | layout | 8 | uzbek |
| Fiscal block: 12-digit sign split from its label by row drift/merge (fiscal_sign) | layout | 4 | uzbek |
| 'raqami' OCR'd as 'ragami' (q->g) defeats the explicit receipt-number label | rule_gap | 3 | uzbek |
| Fiscal-sign label misread: 'Fiskal imza', 'Fiskal belg!' | rule_gap | 3 | uzbek |
| STIR label misread 'STIA' (tax_id) | rule_gap | 1 | uzbek |
| PINFL '7' read as '/' or '.', then _tax_id joins the next row's date+time | ocr_upstream | 4 | uzbek |
| Digit-level misreads of the identifier itself (unfixable) | unfixable_ocr_error | 7 | uzbek |
| Field text absent from OCR rows | ocr_upstream | 2 | uzbek |
| Gold receipt number not printed; a different counter is printed | label_or_metric_convention | 1 | uzbek |

### ids-1: Fiscal sign: accept OCR'd 'Fiskal imza/belg!' labels; when nothing follows the label, take the one 12-digit sign later in the label row or in the row above/below
- **Kind / target:** layout / `engines/extract_rules.py::_fiscal`
- **Evidence:** 7 receipts from uzbek; estimated fixed: 7
- **Change:** Run only when the current direct match finds nothing (receipts that work today are unchanged).
1) Widen the label: SIGN_WORD = r'f[il1!|]?skal\s*(?:imz[oa0]|be[il1!|]g[il1!|]?)'. The direct regex becomes r'(?:\bFB|\bFP|ФП|' + SIGN_WORD + r')\s*[:№]?\s*(\d{10,14})' (re.I). This fixes 'Fiskal imza' (r19, h05) and 'Fiskal belg!:' (r33).
2) Fallback, anchored ONLY on SIGN_WORD (not FB/FP, which keeps SROIE/CORD out):
SIGN_12 = re.compile(r'(?<![^\W\d_])(?<!\d)\d{12}(?!\d)')   # no letter/digit glued on the left, so FM ids 'LG4202...' and 'L<id>' never match
for i, row in enumerate(rows):
    c = next((c for c, cell in enumerate(row.cells) if re.search(SIGN_WORD, cell.text, re.I)), None)
    if c is None: continue
    m = SIGN_12.search(' '.join(x.text for x in row.cells[c:]))      # 'Fiskal imzo | FM ID | <id>' (h09)
    if m: return m[0]
    near = {m[0] for j in (i - 1, i + 1) if 0 <= j < len(rows) and not _has(rows[j].text, ('rrn',))
            for m in SIGN_12.finditer(rows[j].text)}
    if len(near) == 1: return near.pop()                         # r01, r30 (row above), r31 (row below)
return None
Keep the window at +-1 and the fallback length at exactly 12 (all 10 gold signs in the pack are 12 digits). The direct path keeps 10-14 for Russian ФП.
- **Why general:** 7 blocks / 7 ids across 3 POS families (ERA: r01, r19, h09; KFC: r30, r31, r33; pharmacy POS: h05). Dev-only: 5 blocks (r01, r19, r30, r31, r33); h05 is holdout and h09 is spent_holdout2. The same-row form 'Fiskal imzo | FM ID | value' rests on h09 alone. Uzbek only: fiscal signs do not exist in SROIE/CORD, and the fallback anchors only on the Uzbek 'Fiskal imzo/belgi' label.
- **Regression risks:** This turns None into a value. The pack shows only failures, so receipts where None is correct today are invisible here: run the full dev set plus SROIE/CORD before merging. Specific risks: an FM id whose two letters were dropped (12 bare digits) next to a bare sign label, and a 12-digit number on a row labelled other than 'RRN'. The +-1 window and exact 12-digit length keep the RRN and the 14-digit Savdo raqami out. The direct path is unchanged except for the wider label.
- **Test:** rows `Fiskal a'luot | Check raqami | 10631 / FM raqami: | L<id> / Virtua] kassa /R | Fiskal belgi: | 100060 / Karta turi: | <id> / Shaxsiy karta` → `<id>`
- **Test:** rows `FM raqami: | LG<id> | 100060 / Virtual kassa S/R | <id> / Fiskal belgi: | Shaxsiy karta / Karta turi:` → `<id>`
- **Test:** rows `FM ID | LG<id> / Fiskal imza | <id> / Siz` → `<id>`

### ids-2: Receipt number: a bare 'Chek' label with no number takes the surplus short integer later in its row (past the date) or in row +-1
- **Kind / target:** layout / `engines/extract_rules.py::_receipt_number`
- **Evidence:** 6 receipts from uzbek; estimated fixed: 7
- **Change:** Fallback only when explicit and plain are both None: return explicit or plain or _chek_drifted(rows).
_CHEK = re.compile(r'(?:chek|чек)\s*(?:no\.?|#|№|n)?\s*[:№#]?')   # fullmatch on kw(cell.text).strip(): a BARE label cell. 'Chek turi', 'XARID CHEKI', 'Fiskal chek ragami' and 'Savdo ChekT: 152' never match
_SHORT = re.compile(r'[#№]?\s*(\d{2,8})')   # fullmatch on cell.text.strip(): excludes the 9-digit STIR, 10-digit S/R, 14-digit Savdo raqami and dates
def _texty(cell): return sum(ch.isalpha() for ch in cell.text) >= 3   # a text label owns the cell to its right
def _chek_drifted(rows):
    for i, row in enumerate(rows):
        for c, cell in enumerate(row.cells):
            if not _CHEK.fullmatch(kw(cell.text).strip()): continue
            for k in range(c + 1, len(row.cells)):                      # same row, past a date cell (r01)
                m = _SHORT.fullmatch(row.cells[k].text.strip())
                if m and (k == c + 1 or not _texty(row.cells[k - 1])): return m[1]
            cands = {m[1] for j in (i - 1, i + 1) if 0 <= j < len(rows) for k in range(1, len(rows[j].cells))
                     if (m := _SHORT.fullmatch(rows[j].cells[k].text.strip())) and not _texty(rows[j].cells[k - 1])}
            if len(cands) == 1: return cands.pop()   # surplus value: r05, r19, r12 (row above); r10, h09 (row below)
    return None
Keep the window at +-1. The first r12 block (2 rows off, a photo of a screen) stays unfixed on purpose.
- **Why general:** 7 blocks / 6 ids, all ERA POS but 3 merchants (Tinda: r01 x2, r05, r10, r12; KIPGULI: r19; OMAD DENGIZ: h09 [spent_holdout2]). Dev-only: 6 blocks / 5 ids. Uzbek only. The idea is layout-general: a bare label with no value takes the surplus typed value of a neighbouring row. A layout.py fix that pairs label and value cells by y-centre inside 2-column blocks would be the upstream alternative.
- **Regression risks:** This turns None into a value for any receipt with a bare 'Chek' cell and no number after it. None-correct receipts are invisible in this failure-only pack, so check the full dev set. Mitigations: bare-label cells only, 2-8 digits, the candidate's left neighbour must not be a text label, +-1 rows, and ambiguity returns None. Residual risk: an unlabeled short number (a shift or cashier id printed as a surplus cell) next to a bare 'Chek' in a non-ERA layout.
- **Test:** rows `STIR/JSHSHR | ko'chasi, 1-uy | <id> / Sana va vaqt | Chek | 24-11-2026 20:24:10 / Savdo raqami | <id> | 22028 / Savdo` → `22028`
- **Test:** rows `STIR/JSHSHR | FARG'ONA SHAHRI | <id> / Sana va vaqt | Chek | 04-11-2026 13:47:26 | 36785 / Savdo raqami | <id>` → `36785`
- **Test:** rows `Sana | 03.11.2026 17:16 / Chek / Operatsiya raqami | 21134` → `None`

### ids-3: Receipt number: accept 'ragami' (q->g OCR) in the explicit 'Chek/Check raqami' label
- **Kind / target:** rule_gap / `engines/extract_rules.py::_receipt_number`
- **Evidence:** 3 receipts from uzbek; estimated fixed: 3
- **Change:** In the explicit regex, replace (?:chek|check)\s*raqam[il1] with (?:chek|check)\s*ra[qg]am[il1]. The widening applies only after chek/check, so 'Navbat ragami (Smena): 747' (h14) and 'ana ragami: 1824' (r35) still never match. The 'savdo cheki' / 'chek-invoys' skip is unchanged.
- **Why general:** 3 blocks / 3 merchants or POS (KFC r33, r35's shop, Korzinka h12 [spent_holdout2]). Dev-only: 2. Uzbek only; q<->g is a generic Latin OCR confusion.
- **Regression risks:** Very low: only 'chek/check ragami' newly matches. Because explicit beats plain, a receipt with both 'Chek | N1' and a mis-OCR'd 'Fiskal chek ragami | N2' would now return N2 (the fiscal number, per the project rule). h14 changes from None to 118038, which is still wrong (digit misread).
- **Test:** rows `ana ragami: 1824 | Kassa raqami: 2 / Savdo ChekT: 152 | 23-11-2026 | 21:12 / FM raqani : LG<id> | Chek ragami: 66550` → `66550`
- **Test:** rows `Telefon: +99878 129-7000, ISHGA TAKLIF QILAMIZ! | CHEK-INVOYS, KFC ЧИМГАН. / FM ragam: | Check ragami | 235927 / YZ<id>` → `235927`
- **Test:** rows `SAVDO CHEKI N 292 | 25/11/202620:38:51 / Chek ragami: 113691 K versiyai Pos V5.0` → `113691`

### ids-4: Tax id: never build an ID from date/time digits; restore one '7' lost as '/' or '.' only when the 14-digit PINFL check digit agrees
- **Kind / target:** ocr_upstream / `engines/extract_rules.py::_tax_id`
- **Evidence:** 3 receipts from uzbek; estimated fixed: 4
- **Change:** Two separable parts; implement (a) first.
(a) General guard. It recovers 0 receipts by itself (it removes the date+time PRED from 5 blocks). Before tokenizing, blank dates and times WITH digit guards so a 14-digit run is never cut:
_DATE_TIME = re.compile(r'(?<!\d)(?:\d{1,4}[-./]\d{1,2}[-./]\d{2,4}|\d{1,2}[:.]\d{2}(?:[:.]\d{2})?)(?!\d)')
own = _DATE_TIME.sub(' ', row.text). Read rows[i+1] (also passed through _DATE_TIME.sub) only if not re.search(r'\d{5}', own), i.e. the value really wrapped.
(b) Single-merchant repair, after the direct 9/14-token check and before the spaced joiner, for each text:
for m in re.finditer(r'(?<!\d)(\d+)[/.](\d+)(?!\d)', text):
    cand = m[1] + '7' + m[2]          # FIXED fill digit, no search over 0-9
    if len(cand) == 14 and _pinfl_ok(cand): return cand
_PINFL_W = (7, 3, 1, 7, 3, 1, 7, 3, 1, 7, 3, 1, 7)
def _pinfl_ok(s): return s[0] in '3456' and valid_ddmmyy(s[1:7]) and sum(int(d) * w for d, w in zip(s, _PINFL_W)) % 10 == int(s[13])
Before enabling (b), confirm the 7-3-1 check digit on EVERY 14-digit tax-id gold in dev. The pack has only one, <id>, which passes (weighted sum 205 -> 5). Never use the check to reject or 'correct' direct reads: r01's <id> fails it, but several confusable single-digit edits pass.
- **Why general:** 4 blocks / 3 ids, all dev, but ONE merchant and ONE PINFL (Tinda). Ranked below the multi-merchant proposals. Part (a) is general and prevents date+time digits from ever becoming a tax id. The check-digit scheme agrees with the only 14-digit gold in the pack, which could be a 1-in-10 coincidence.
- **Regression risks:** (a) A tax-id label row that also holds an unrelated 5+-digit number will no longer look at the next row. The digit guards on _DATE_TIME are essential: without them '31.<id>' loses '31.09' as a 'time' and leaves the 9-digit '<id>', which would be returned as a STIR. (b) If the 7-3-1 scheme is wrong, the repair silently never fires, or about 1 in 10 fires wrongly. It touches only a 13-digit run split by one '/' or '.' on a STIR/JSHSHR row, filled with a fixed '7' and checked for first digit and birth date.
- **Test:** rows `STIR/JSHSHR | 31/<id> / Sana va vaqt | 04-11-2026 20:33.07 / Chek | 36811` → `<id>`
- **Test:** rows `STIR/JSHSHR | FARG'ONA SHAHRI | 31.<id> / Sana va vaqt | 04-11-2026 13.47:26` → `<id>`
- **Test:** rows `51/<id> / STIR/JSHSHR | 04-11-2026 18:14.01 | 36801 / Sana va vaqt` → `None`

### ids-5: Tax id: a STIR label one letter off, directly followed by a 9/14-digit number
- **Kind / target:** rule_gap / `engines/extract_rules.py::_tax_id`
- **Evidence:** 1 receipts from uzbek; estimated fixed: 1
- **Change:** Second pass, only if the existing label loop returns None:
_FUZZY_STIR = re.compile(r'(?<![^\W\d_])(?:s[^\W\d_]ir|st[^\W\d_]r|sti[^\W\d_])(?![^\W\d_])\s*[:.]?\s*(\d{14}|\d{9})(?!\d)')
for row in rows:
    m = _FUZZY_STIR.search(kw(row.text))
    if m: return m[1]
A 4-letter word one letter away from 'stir' (with the 's' kept) counts as the label only when a 9- or 14-digit number follows it directly. This pass does no digit joining.
- **Why general:** 1 dev block (r35), one merchant. Lowest priority.
- **Regression risks:** This turns None into a value, and None-correct receipts are invisible in this pack. A word one letter off 'stir' ('STAR', 'SHIR', 'STIL') followed directly by a 9- or 14-digit number would be taken as a tax id.
- **Test:** rows `ana ragami: 1824 | Kassa raqami: 2 / STIA: <id> / Savdo ChekT: 152 | 23-11-2026 | 21:12` → `<id>`
- **Test:** rows `STAR MARKET | Tel: <id>` → `None`

## Analyst: merchant

| Root cause | Kind | Count | Datasets |
|---|---|---|---|
| Malaysian legal form (Sdn Bhd / Sdn.Bhd / S/B / SB) not recognised | rule_gap | 17 | sroie |
| Legal row returned whole: registration number / branch code not cut | rule_gap | 3 | sroie |
| Name wrapped across two rows | rule_gap | 3 | sroie |
| SROIE gold glues the brand row to the legal row | label_or_metric_convention | 3 | sroie |
| POS-vendor logo 'ERA' taken as the shop name | rule_gap | 13 | uzbek |
| Photo background (laptop keyboard) above the receipt | rule_gap | 3 | uzbek |
| Merchant wordmark fragments above the printed store line | rule_gap | 3 | uzbek |
| Document title and brand in one row; the phone row is taken instead | rule_gap | 2 | uzbek |
| Owner-name and shop-name lines merged into one row | layout | 1 | uzbek |
| Name absent from OCR rows or misread | unfixable_ocr_error | 5 | uzbek, sroie |
| Holdout: gold contradicts the legal-name decision | label_or_metric_convention | 2 | uzbek |
| Holdout: name cropped out of the photo | unfixable_ocr_error | 1 | uzbek |

### P1: Recognise Malaysian/English legal forms with a regex and cut the name right after the suffix
- **Kind / target:** rule_gap / `engines/extract_rules.py::_merchant`
- **Evidence:** 20 receipts from sroie; estimated fixed: 19
- **Change:** (1) _has() re.escape()s keywords, so a tuple entry 'sdn bhd' can never match 'Sdn.Bhd' or 'S/B(587969-U)'. Replace the LEGAL_MARKERS test in _merchant with two compiled regexes:
LEGAL_SUFFIX = re.compile(r'(?<![^\W\d_])(?:sdn\.?\s*bhd|s\s*/\s*b|sb(?=\s*\(\s*\d)|berhad|bhd|ltd|limited|llc|l\.l\.c\.|inc|corp(?:oration)?|plc|llp|pte|m\.?\s*ch\.?\s*j\.?|mchj|xk|aj|chp)(?![^\W\d_])', re.I)
LEGAL_PREFIX = re.compile(r'^\W*(?:ooo|ооо|ип|ip|yatt|xususiy|mchj|m\.?\s*ch\.?\s*j\.?|xk|aj|chp)(?![^\W\d_])', re.I)
(2) Work per CELL and cut after a suffix marker:
def _legal_name(cell):
    t = cell.strip()
    if LEGAL_PREFIX.search(t): return t                      # 'OOO ...' keeps the whole cell
    m = LEGAL_SUFFIX.search(t)
    if m and sum(ch.isalpha() for ch in t[:m.start()]) >= 2:   # never at cell start ('S/B HEAVY DUTY ...')
        return t[:m.end()].rstrip(' ,;:-')
    return None
The cut gives:
- 'THE TOAST F&B SDN BHD (965752-T)' -> 'THE TOAST F&B SDN BHD'
- 'KING'S CONFECTIONERY S/B 273500-U (GKJ}' -> '... S/B'
- 'Farmasi Maluri S/B(587969-U)' -> '... S/B'
- 'MAKASSAR FRESH MARKET S/B.' -> '... S/B'
- 'MYNEWS RETAIL SB(306295-X) FKA BISON STORES SB' -> 'MYNEWS RETAIL SB'
A final dot is kept only inside dotted abbreviations (M.Ch.J., L.L.C.).
(3) legal = the first hit over the cells of rows[:8]. Keep the window at 8: MyNews' legal row is index 7. If nothing is found, make one cue-gated pass over all rows: look in the same row or the next row after a row matching r'owned\s+by|operated\s+by|managed\s+by|a\s+(?:member|subsidiary)\s+of' (Domino's: 'Owned by' / 'Dommal Food Services Sdn Bhd'). Never search the body freely.
(4) Do not add bare 'co' or 'company'. Brand candidates keep excluding rows where _legal_name() hits.
- **Why general:** SROIE only, but 13 distinct merchants: Segi, MR. D.I.Y., Farmasi Maluri, King's, Premio, Anzel, TF Value-Mart, The Toast, TK Division, Makassar, Book Ta.K, MyNews, Dommal. The mechanism (suffix regex plus cut) is language-independent. The English forms (LTD, LIMITED, LLC, INC, CORP, PLC, LLP, PTE) are added per the project decision, with no evidence in this pack. The count is 19 sure plus 1 conditional (X<id>, which depends on the metric's spacing). Lian Chi also needs P4. The 47 unshown SROIE failures are unclassified; if they follow the shown mix, roughly 30 more would be fixed.
- **Regression risks:** (1) 'S/B' also starts item lines ('S/B HEAVY DUTY SCOURPAD 5S 8315' in sroie_X<id>). Accept a suffix marker only with >= 2 letters before it in the same cell, and only inside rows[:8] or a cue-gated row. (2) Card and bank slips print '... BERHAD'/'BHD' near the bottom, so never search the body without the 'owned/operated by' cue. (3) Bare 'co'/'company' must not become markers: '(Co. No.: 123769-W)', '(CO.REG :860671-D)' and 'Company Reg No.' would turn into legal names. (4) Match 'SB' only directly before '(digits' (MyNews). (5) The cut changes Uzbek legal output when text follows the marker in the same cell. This is usually an improvement, and prefix forms keep the whole cell, but re-check the 16 passing Uzbek dev receipts. (6) The 208 passing SROIE receipts are not in the pack. One that passes today through the brand fallback could flip if its top window also holds a legal-form row. (7) field_metrics.py is not in the pack. Test values keep the rows' casing; case, punctuation and spacing normalisation ('Sdn.Bhd' vs 'SDN.BHD', 'TA .K') is assumed, not verified.
- **Test:** rows `Thank You. Please come again. / Goods Sold.Are Not Returnable. / For'feedback or complaint, please call: / 011-3194 0284 / *REDEEM VOUCHER REFORE POINTS EXPIRY!* / Segi Cash & Carry Sdn.Bhd / (317041-W) / PT17920, SEKSYEN U9,` → `Segi Cash & Carry Sdn.Bhd`
- **Test:** rows `KING'S CONFECTIONERY S/B 273500-U (GKJ} / LOT NO. G23, GIANT KELANA JAYA / TEL NO: 03 - 7803 0974 / (GST ID : <id>)` → `KING'S CONFECTIONERY S/B`
- **Test:** rows `TAX INVOICE / DOMINO'S PIZZA / GST REF NO : <id> / DOMINO'S PIZZA SEGAMBUT / D-08, M Avenue , Jln 1 / 38A / Grand Total | .. | 33.00 / Owned by / Dommal Food Services Sdn Bhd / Co. No. 419060-A | 1` → `Dommal Food Services Sdn Bhd`

### P2: Brand fallback: skip the POS-vendor logo and photo-background rows, and widen the window from 4 to 8 rows
- **Kind / target:** rule_gap / `engines/extract_rules.py::_merchant`
- **Evidence:** 8 receipts from uzbek; estimated fixed: 15
- **Change:** In the brand loop of _merchant:
(1) Scan rows[:8] instead of top[:4]. With keyboard rows on top, 'Tinda' sits at index 3-4.
(2) Skip a POS-vendor logo: a single short word that reappears in a later row followed by an optional POS token and a version number, or after 'powered by':
def _vendor_logo(text, rows, i):
    w = kw(text).strip(' .')
    if not re.fullmatch(r'[^\W\d_]{2,12}', w): return False
    pat = rf'(?<![^\W\d_]){re.escape(w)}(?:\s*p[o0]s)?\s*v\s?\d|powered\s+by\s+{re.escape(w)}'
    return any(re.search(pat, kw(r.text)) for r in rows[i + 1:])
This matches 'Era POS v1.9.1', 'Era P0S v1 9 1' (with a zero), and the banner on the 'Savdogar' row.
(3) Skip photo-background rows that have letters but no upper-case letter ('esc', 'show as icons', 'switch to previous application').
(4) Skip rows with >= 5 digits or a money amount ('Savdo raqami <id>', 'BANKCARD (HUMO - VISA) 44000.00').
merchant_name = legal or brand, as today. The owner's full-name row below 'Tinda' is never reached because 'Tinda' comes first.
- **Why general:** Uzbek only, with one dev merchant: Tinda, 15 instances across 8 receipt ids (r01 x2 with PRED ERA, r05 x1, and r06/r07/r08/r10/r12/r14 x2 each; r10 and r12 include their keyboard instances). Uzbek dev has only three distinct merchants in the pack (Tinda, AKMAL FARM pharmacy, KFC Файз). The mechanism keys on the POS software banner ('<logo> POS v1.9.1'), not on the word ERA, so it covers every merchant on that POS platform. The background filter is language-independent.
- **Regression risks:** (1) A shop whose own single-word name reappears as '<name> v<digit>' or 'powered by <name>' would be skipped. Requiring a version number after the word, not just 'POS', keeps terminal labels like 'BARAKA POS 3' safe. (2) A genuinely lower-case brand row would be skipped. (3) Widening the window to 8 lets a deeper row become the brand when rows 0-3 are all rejected. On a cropped top (r01 with PRED 'Savdo raqami ...') a label row such as 'Savdo' can still surface; the result is still wrong, as it is today. (4) Do not reject on NOISE_WORDS wholesale: 'savdo' can be part of an Uzbek shop name. (5) The passing receipts (16 Uzbek, 208 SROIE) are not in the pack.
- **Test:** rows `ERA / Tinda / <person name> / Manzil | Farg'ona viloyati / STIR/JSHSHR | <id> / Sana va vaqt | 04-11-2026 21:03:56 / POS versiyasi | Era P0S v1 9 1` → `Tinda`
- **Test:** rows `esc / show | as icons / switch to previous | application | qu / ERA / Tinda / Manzil | <person name> | <person name> / Savdogar | <id> / POS versiyasi | Era POS v1 9 1` → `Tinda`
- **Test:** rows `BARAKA / Manzil | Toshkent sh., Chilonzor tumani / STIR | <id> / Kassa | BARAKA POS 3` → `BARAKA`

### P3: Prefer the name row directly above the first address/contact row (skip owner full names; Cyrillic 'Манзил' and unlabeled address lines count as anchors)
- **Kind / target:** rule_gap / `engines/extract_rules.py::_merchant`
- **Evidence:** 3 receipts from uzbek; estimated fixed: 4
- **Change:** Add _store_line(rows) and set brand = _store_line(rows) or <the P2 top-down brand>. merchant_name = legal or brand, as today.
ANCHOR_WORDS = HEADER_WORDS + ('манзил', 'telefon', 'телефон', 'phone', 'gst', 'viloyat*', 'shahar*', 'shahri', 'tuman*', 'kocha*', 'mfy')
OWNER = re.compile(r'(?:vich|vna|o.?g.?li|qizi|ович|евич|овна|евна|угли|қизи)(?![^\W\d_])', re.I)
def _store_line(rows):
    top = rows[:10]
    a = next((i for i, r in enumerate(top) if not _legal_name(r.text)
              and (_has(_strip_title(r.text), ANCHOR_WORDS) or sum(ch.isdigit() for ch in r.text) >= 5)), None)
    if not a: return None                        # no anchor, or the anchor is row 0
    for j in range(a - 1, -1, -1):
        t = _strip_title(top[j].text).strip()     # _strip_title from P5; plain text without it
        if _legal_name(t) or OWNER.search(t): continue   # transparent; the owner never becomes merchant_name
        if _brand_ok(t, rows, j): return t       # the P2 filters
    return None
Cyrillic 'манзил' is required, otherwise the pharmacy returns 'Манзил:'. Uzbek address words are required too: r12's unlabeled 'Farg una viloyati' line directly under 'Tinda' must be the anchor, not a candidate.
- **Why general:** Uzbek only, with one merchant: the AKMAL FARM pharmacy, 4 instances (r04 with PRED 'RM AKMA.', r09 x2, r16). r04's '9-Этжка' instance is an OCR error. The rule depends on the label convention: the Uzbek golds consistently take the store line just above the address block (Tinda, 9-Этажка, KFC Файз), not the logo. There is no SROIE or English evidence for the brand side. The count is incremental over P2: the Tinda instances this rule also fixes are counted under P2.
- **Regression risks:** (1) Passing receipts not in the pack (208 SROIE, 16 Uzbek) may have a branch or slogan line just above the address ('Damansara UtamaOutlet' under BECON's legal row, 'OASIS VILLAGE' under myNEWS). There the brand would switch, and so would the merchant_name fallback when no legal row exists. On SROIE, P1 protects merchant_name in most cases. A conservative gate: override the top-down pick only when it is a fragment row (every cell a single short token, e.g. 'AKMAL', 'RM | AKMA.'), or when box heights show a logo, if Row exposes them. (2) Wrapped names need P4's forward join, otherwise Home Master becomes 'ELECTRICAL'. (3) The anchor must exclude legal rows (they carry registration numbers) and title-only rows. (4) Per-cell owner detection is deliberately left out: it would fix the merged r05 row but break the r10 row where the owner name is split over two cells.
- **Test:** rows `AKMAL / RM | FARM / 9-Этажка / Манзил: / Дорихона төл: / Sana:11.11.2026 16:24 | Chek:145` → `9-Этажка`
- **Test:** rows `RM | AKMA. / FARM / 9-Этажка / Манзил: / Дорихона тел: / Sana:03.11.2026 17:16 | Chek:165` → `9-Этажка`
- **Test:** rows `switch to p / application / ERA / Tinda / Farg una viloyati / anzil | Farg ona shahar, 64. / Barkaol MFY Yangi asr | ko'chas1 130-uy / POS versiyasi | Era POS v1 9.1` → `Tinda`

### P4: Join a name that wraps across two rows
- **Kind / target:** rule_gap / `engines/extract_rules.py::_merchant`
- **Evidence:** 3 receipts from sroie; estimated fixed: 3
- **Change:** (a) Forward join: suppose the chosen brand or legal text ends with a connector, CONNECTOR_END = re.compile(r'(?:&|\+|\band|\bva|\bи)\s*$', re.I), and the next row is name-like (>= 2 letters, <= 2 digits, no HEADER/TOTAL words, no legal marker). Then append the next row: 'HOME MASTER HARDWARE &' + 'ELECTRICAL'.
(b) Backward join for a legal cell: suppose the text before the suffix marker is empty or ONE generic business noun (restaurant, trading, enterprise(s), hardware, electrical, services, marketing, industries, holdings, pharmacy, bakery, store(s), foods), and the previous row is ALL CAPS, name-like and has no legal marker. Then prepend the previous row: 'LIAN CHI PU TIAN VEGETARIAN' + 'RESTAURANT SDN BHD'.
Apply (a) to P2/P3's brand as well. (b) depends on P1, which must find the marker first.
- **Why general:** SROIE only, 2 merchants (Home Master: 2 instances; Lian Chi: 1). The cues are layout and position cues plus a short English noun list. The pack has no Uzbek wrap cases.
- **Regression risks:** (1) The forward join fires only when the chosen text ends with a connector, so the risk is low. (2) The backward prepend must not fire on multi-word names before the marker ('PREMIO STATIONERY SDN BHD', 'TK DIVISION KITCHEN SDN BHD'). It must also not fire on a one-word name plus an Uzbek suffix ('<NAME> M.Ch.J.' under an advert line). That is why it requires a generic noun and an ALL-CAPS previous row. 'JIJFOODS SDN BHD' stays unprepended (LEMON TREE is a label convention). (3) Lian Chi needs P1: with the marker found but no join, the output becomes 'RESTAURANT SDN BHD'.
- **Test:** rows `HOME MASTER HARDWARE & / ELECTRICAL / NO.113G & 115G, JALAN GETIA GEMEILANG / 40170 BANDAR GETIA ALAM, / Company Reg No. :SA03711551-P` → `HOME MASTER HARDWARE & ELECTRICAL`
- **Test:** rows `LIAN CHI PU TIAN VEGETARIAN / RESTAURANT SDN BHD / 1095514-X / (GST ID No : <id>) / 54,JALAN SS23/11.` → `LIAN CHI PU TIAN VEGETARIAN RESTAURANT SDN BHD`
- **Test:** rows `PREMIO / PREMIO STATIONERY SDN BHD / (Co. No.: 123769-W) / GST Reg. No : <id>` → `PREMIO STATIONERY SDN BHD`

### P5: Strip a document-title prefix ('CHEK-INVOYS, ...', 'TAX INVOICE') from top rows; treat Telefon/Телефон/Phone as header words
- **Kind / target:** rule_gap / `engines/extract_rules.py::_merchant`
- **Evidence:** 2 receipts from uzbek; estimated fixed: 2
- **Change:** TITLE = re.compile(r'^\s*(?:chek[\s-]*invoys|xarid\s+cheki|kassa\s+cheki|savdo\s+cheki|(?:simplified\s+)?tax\s+invoice|invoice|receipt|cash\s+bill|товарный\s+чек|кассовый\s+чек)\s*(?:[,:;|-]\s*|$)', re.I)
def _strip_title(t):
    m = TITLE.match(t)
    return t[m.end():].strip() if m else t
In the brand loop, and in P3's anchor test, evaluate _strip_title(row.text) instead of row.text. A title-only row becomes '' and is skipped ('TAX INVOICE'). A title+name row yields the name ('CHEK-INVOYS, KFC Файз' -> 'KFC Файз'), and the header test no longer fires on the stripped 'chek'. Add 'telefon', 'телефон' and 'phone' to HEADER_WORDS: whole-word 'tel' does not match 'Telefon9988'.
- **Why general:** Uzbek only, with one merchant: KFC Файз (r30 with PRED 'Telefon9988 ...', and r31). The title words are Uzbek, Russian and English, all in scope. SROIE has the same title rows taken as the brand ('TAX INVOICE' in sroie_X<id>, 'SIHPLIFTED TAX INVOICE' in sroie_X<id>), but P1 fixes merchant_name there and the brand is not scored in this pack.
- **Regression risks:** (1) A shop name starting with a title word would lose that word (rare). (2) A title-only row must be skipped, not stripped to an empty name. (3) 'telefon' as a header word would reject a phone-shop name such as 'TELEFON DUNYOSI' in the top rows. (4) The r30 instance merged with the phone row ('Telefon... | CHEK-INVOYS, KEC Файз') stays wrong because OCR read 'KEC'. (5) Garbled titles such as 'SIHPLIFTED TAX INVOICE' do not start with a title word. If that matters for the brand, treat a row whose only other content is one word as title-only.
- **Test:** rows `CHEK-INVOYS, KFC Файз / Telefon9988 129-7000, ISGA AKLF QILAI! / AT Kodi7402121?,FsRi uchun a! / Quyidakooraliaeaiz / NAVBATDAGI BUYURTMA RAQAMI:` → `KFC Файз`
- **Test:** rows `CHEK-INVOYS, KFC Файз / Telefon: +99878129-7000,ISGA TAKL QILAIZ / AT Kodi 74021217,KFCa shrigz uchun a / Kmaotarkorxnaududaemoi` → `KFC Файз`
- **Test:** rows `TAX INVOICE / DOMINO'S PIZZA / GST REF NO : <id> / DOMINO'S PIZZA SEGAMBUT` → `DOMINO'S PIZZA`

## Analyst: items

| Root cause | Kind | Count | Datasets |
|---|---|---|---|
| Quantity-first / multi-column compact rows rejected | rule_gap | 18 | cord-val |
| Summary/label rows become items; item region does not end at Subtotal | rule_gap | 12 | cord-val, uzbek |
| Bank-card slip / header rows leak into items | rule_gap | 10 | uzbek |
| Two-line items: name row followed by a numbers-only row | rule_gap | 5 | cord-val, uzbek |
| Item-line (QTY_PRICE) parsing and naming | rule_gap | 8 | uzbek |
| Item price ceiling uses a misread total | rule_gap | 4 | cord-val |
| Rows merged by layout | layout | 2 | uzbek, cord-val |
| Upside-down/garbled OCR or missing item rows | ocr_upstream | 4 | cord-val, uzbek |
| Unfixable OCR misreads of item name or amount | unfixable_ocr_error | 5 | uzbek, cord-val |
| Label conventions (no rule) | label_or_metric_convention | 3 | cord-val |

### P1: Compact rule: parse '[qty] name [unit | @unit] | total' instead of rejecting any number left of the total; take the price ceiling from tendered cash and total-row amounts
- **Kind / target:** rule_gap / `engines/extract_rules.py::_items`
- **Evidence:** 13 receipts from cord-val; estimated fixed: 10
- **Change:** In the compact loop of _items, replace `not amounts_in(' '.join(c.text for c in row.cells[:-1]))` with a parser of the prefix cells:
QTY_CELL = re.compile(r'^\s*(\d{1,3})\s*[xX×*]?\s*$')                 # '2', '1x'
LEAD_QTY = re.compile(r'^\s*(\d{1,3})\s*[xX×*]?\s+(?=[^\W\d_])')       # '1 REAL..', '1X M-Car..', '2 JAMUR'; whitespace required, so '7up' / '1Prs' stay intact
AT_UNIT = re.compile(r'\s*@\s*(' + _NUMBER.pattern + r')\s*$')          # '... Tea @28,000'
def _compact_parts(cells, line_total):
    cells = [c.strip() for c in cells if c.strip()]; qty = unit = None
    if cells and QTY_CELL.match(cells[0]): qty, cells = Decimal(QTY_CELL.match(cells[0])[1]), cells[1:]
    if len(cells) > 1 and QTY_CELL.match(cells[-1]): qty, cells = qty or Decimal(QTY_CELL.match(cells[-1])[1]), cells[:-1]   # 'Milk Shake Coklat | 1 | 16.000'
    elif len(cells) > 1 and _NUMBER.fullmatch(cells[-1]): unit, cells = parse_amount(cells[-1]), cells[:-1]                  # '1 S-Ovaltine | 20,000 | 20,000'
    name = ' '.join(cells)
    if m := AT_UNIT.search(name): unit, name = unit or parse_amount(m[1]), name[:m.start()]
    if qty is None and (m := LEAD_QTY.match(name)): qty, name = Decimal(m[1]), name[m.end():]
    if name.rstrip().endswith(':'): return None        # labels: 'PB1: | 1,818', 'Subtotal: | 18,181'
    if any(v >= 1000 for v in amounts_in(name)) or re.search(r"\d[ ,.'’]\d{3}(?!\d)", name): return None   # money left in the name; 'Serbu 1', 'MINERAL 600 ML', '(J)1', '0,5 л' pass
    if unit is not None and unit != line_total and (qty is None or abs(qty * unit - line_total) > max(1, line_total / 100)): return None
    return name, qty, unit
Run _is_name_row on the returned name, not the raw prefix. Emit LineItem(name=_clean_name(name), quantity=qty, unit_price=unit, total_price=vals[0]).
Ceiling (same loop): replace `vals[0] > total` with `vals[0] > ceiling`, where ceiling = max(total or 0, paid['cash'] + paid['card'] from _paid(rows), largest amount on any row with a TOTAL_WORDS cell). Misread totals ('TOTAL | 60.00', 'TOTAL | 20 | 000', '1 Total | 20.000' -> 1) then no longer veto real items, while 'Avtorizatsiya kodi | 735142' (r01) stays out (ceiling 32 000).
- **Why general:** Language-independent: uses digits, x/×/@, colon labels, qty×unit arithmetic and tendered cash. One dataset, but about 10 different CORD merchants among the shown receipts. There is no Uzbek evidence because Uzbek receipts print explicit 'qty x price' lines. The estimate counts only shown receipts that P1 alone makes fully correct (0000, 0002, 0003, 0010, 0016, 0019, 0024, 0030, 0031, 0033). Six more need P2 as well and are counted there. 0006, 0021 and 0025 improve only partly. Only 28 of 87 CORD failures were shown; nothing is extrapolated.
- **Regression risks:** Must ship with P2. Without the Subtotal stop, relaxing the prefix check and the ceiling turns rows below 'Subtotal' into new false positives: 'PB 1 10% | 8.100' (0011), 'PB1 10% | 1,500' (0020), 'PB1 | 28,000' (0022), 'Pb 1 | 18,900' (0025), 'PAJAK 10% | 1.818' (0023). 'PB1: | 1,818' above Subtotal (0002) is blocked only by the trailing-colon rule; no PB1/pajak keyword is added. A name starting with 'N <word>' ('3 in 1 Coffee') loses its first token as a qty, though the name stays fuzzy-close. The tendered-cash ceiling admits a number below the cash given if its name passes the noise lists. Uzbek header rows with small numbers ('Smena raqamI: 224 | Kassa raqami: 2', 'POS: 3 | KASSIR: KIOSK') stay blocked by NOISE/HEADER words. r30's merged row stays rejected (unit 44000 != 4714.29 and no qty).
- **Test:** rows `1 REAL GANACHE | 16,500 / EGG TART | 13,000 / PIZZA TOAST | 16,000 / TOTAL | 45,500 / CASH | 50,000 / CHANGE | 4,500` → `[('REAL GANACHE', 16500, qty 1), ('EGG TART', 13000), ('PIZZA TOAST', 16000)]. Today 'REAL GANACHE' is dropped because its prefix holds the number 1.`
- **Test:** rows `2 | Serbu 1 | 40.000 / 2 | Choco Peanut Bread | 20.000 / TOTAL | 60.00 / CASH | 60.000 / CHANGED | 0` → `[('Serbu 1', 40000, qty 2), ('Choco Peanut Bread', 20000, qty 2)]. The ceiling is CASH 60000, not the misread total 60. Today [].`
- **Test:** rows `1 S-Ovaltine | 20,000 | 20,000 / 50% / PB1: | 1,818 / Subtotal: | 18,181 / Total: | 20,000 / Cash: | 100,000 / CHANGE: | 80,000 / 10% Tax Included` → `[('S-Ovaltine', 20000, qty 1, unit 20000)] and nothing else. 'PB1:' and 'Subtotal:' are rejected as trailing-colon labels (negative test). Today [('Subtotal:', 18181)].`

### P2: Item region ends at the first total/subtotal cell after the first item line, using its own word list
- **Kind / target:** rule_gap / `engines/extract_rules.py::extract`
- **Evidence:** 12 receipts from cord-val, uzbek; estimated fixed: 6
- **Change:** Compute a separate item_end in extract() and pass it to _items instead of total_row. Keep total_row for _vat and TOTAL_WORDS for _total voting unchanged; adding 'subtotal' to TOTAL_WORDS would add subtotal votes to the total field.
ITEM_END_WORDS = TOTAL_WORDS + ('subtotal', 'sub total', 'sub-total', 'net total', 'tolov uchun')
def _item_line(text): return '**' not in text and bool(PRICE_QTY_TOTAL.search(text) or QTY_PRICE.search(text))
def _item_end(rows):
    first = next((i for i, r in enumerate(rows) if any(_item_line(c.text) for c in r.cells)), 0)
    return next((i for i in range(first, len(rows)) if any(_has(c.text, ITEM_END_WORDS) and not _has(c.text, NOT_TOTAL) for c in rows[i].cells)), len(rows))
This does three things. (1) English subtotal words end the region, so Subtotal / Tax / Service / 'PB1 10%' rows below them never reach the compact rule. (2) The keyword test is per CELL, like _total, so "To'landi (Humo): | Shu jumladan QQS | 29 980,00" is no longer vetoed by QQS. (3) The end is searched from the first item line on, so a total word in a card slip printed BEFORE the receipt ("To'lov qilish" in h08) cannot end the region before the items. Do not reuse CARD_WORDS for any stop: 'карт*' matches 'Картофель', a gold item in h07/h08/h10.
- **Why general:** Keyword-position logic. It adds only English summary words plus the Uzbek phrase "to'lov uchun" (Korzinka). Evidence comes from two datasets; 11 of the 28 shown CORD failures (8+ merchants) carry a Subtotal false positive. It is an enabler: alone it only removes false positives. The 6 counted receipts (0011, 0013, 0020, 0022, 0023, 0032) also need P1. 0014 and 0015 also need it but are counted under P3. The h08 fix is inferred because its item rows are not in the dump, so it is not counted.
- **Regression risks:** Receipts that print one subtotal per section (food / drinks) would lose the items after the first section subtotal. A false QTY_PRICE match in a header would move the anchor earlier, which is no worse than today; masked PANs are excluded via '**'. total_row (used by _vat) and TOTAL_WORDS (used by _total) stay unchanged.
- **Test:** rows `BOPNGA / 1 MINERAL 600 ML | 7,727 / 1 BULGOGI RICE R | 33,636 / Subtotal | 41,364 / Tax | 4,136 / Total | 45,500 / CASH | 50,000 / Cash CHANGE | -4,500` → `item_end = 3 (the 'Subtotal' row), so there is no ('Subtotal', 41364) or ('Tax', 4136) item; today both are predicted. With P1: [('MINERAL 600 ML', 7727), ('BULGOGI RICE R', 33636)].`
- **Test:** rows `Arem Arem / 2x 012.000 | 24.000 / Kroket / 1× | @12.000 | 12.000 / Subtotal | Rp 36.000 / Tax (10.0%) | Rp 3.600 / Total | Rp 39.600 / Other | Rp 39.600` → `[('Arem Arem', 24000)] without ('Subtotal', 36000) and ('Tax (10.0%)', 3600). 'Kroket' 12000 needs P3.`
- **Test:** rows `1. Sirok KK vanili qora shok. 230% 50g / Сырок КК ванил. в тем.шокол. 23% 50гр | 2ona*14 990,00  29 980,00 / Sh.k./MXIK | <id>/<id> / TO'LOV UCHUN: | 29 980,00 / To'landi (Humo): | Shu jumladan QQS | 29 980,00 / ANGLESEY FOOD | FE LLC MARKAZ-6 / CYMMA: | ОДОБРЕНО | 29980.00 UZS` → `item_end = 3 (the "TO'LOV UCHUN:" row). "TO'LOV UCHUN:", 'ANGLESEY FOOD' and 'CYMMA: ОДОБРЕНО' are no longer item candidates; today all three are predicted. The Sirok amount needs P5.`

### P3: Two-line items: pair a numbers-only row ([qty] [unit] total) with the one-cell name row above it
- **Kind / target:** rule_gap / `engines/extract_rules.py::_items`
- **Evidence:** 5 receipts from cord-val, uzbek; estimated fixed: 5
- **Change:** In _items, after the item-line loop and before the compact loop:
NUM_ROW = re.compile(r"^[\d\s.,'’@xX×*=-]+$")
DATE_LIKE = re.compile(r'\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}:\d{2}')
for i in range(1, item_end):
    if i in used or i - 1 in used: continue
    t = CURRENCY.sub(' ', rows[i].text)        # strip Rp / UZS / so'm (CURRENCY defined in P4)
    vals = amounts_in(t)
    if not NUM_ROW.match(t) or DATE_LIKE.search(t) or not vals or vals[-1] <= 0: continue
    above = rows[i - 1]
    if len(above.cells) > 1 or not _is_name_row(above) or above.text.rstrip().endswith(':'): continue
    qty, unit = (vals[0], vals[-2]) if len(vals) >= 3 else (None, vals[0] if len(vals) == 2 else None)
    if unit is not None and abs((qty or 1) * unit - vals[-1]) > max(1, vals[-1] / 100): continue   # '2 | 12.000 | 24.000' must multiply out
    if vals[-1] > ceiling and not printed_on_other_row(vals[-1], i): continue   # P1 ceiling, or max(total, tendered) without P1
    items.append(LineItem(name=_clean_name(above.text), quantity=qty, unit_price=unit, total_price=vals[-1])); used |= {i - 1, i}
- **Why general:** A layout rule that does not depend on language. Evidence: two datasets and 4 merchants (two CORD bakeries, a CORD snack shop, Korzinka). 0018 and 0028 are fixed by P3 alone; 0014 and 0015 also need P2 (Subtotal/Tax false positives); h12 also needs P4 (the 'KASS | POS N 4' false positive).
- **Regression risks:** A numbers-only row under a name-like header or promo line (a store name over a phone or order number) could be paired. This is limited by item_end, the one-cell name requirement, the date/time filter, amounts_in dropping IDs of 9+ digits, the qty×unit check and the ceiling/repetition test. Items whose name is BELOW the price row (h14 '1/31000.00' / 'МИНИ СЕТ') are not handled; there the row above is 'Navbat ragami (Smena): | 747' (noise), so nothing is emitted. ERA POS stray lines ('0.00' / '15 000.00' in r12) sit under non-name rows and produce nothing.
- **Test:** rows `ELEPHANT READ BEAN / 12,000 | 12,000 / chapsal twister donnut / 10,000 | 10,000 / 2 | TOTAL | 22,000 / CASH | 22,000 / CHANGE | 0` → `[('ELEPHANT READ BEAN', 12000, unit 12000), ('chapsal twister donnut', 10000, unit 10000)]. Today [].`
- **Test:** rows `Arem Arem / 2 | 12.000 | 24.000 / Pepenero Pastel / 2 | 15.000 | 30.000 / Subtotal | Rp 54.000 / Tax (10.0%) | Rp 5.400 / Total | Rp 59.400 / Cash | Rp 100.000 / Change | Rp 40.600` → `[('Arem Arem', 24000, qty 2, unit 12000), ('Pepenero Pastel', 30000, qty 2, unit 15000)]. The Subtotal/Tax false positives disappear only with P2.`
- **Test:** rows `So'm / 1. Suv gazsiz Bonaqua Still PET 500ml / 3590,00 / Вода без газа Вопадиа Still п/6 500мл / Shu jumladan Q0s 12%: 384,64 / <id>/<id> / MK | <id>.0?3Xjm+=Z/e / TO'LOV UCHUN: | 3590,00 / Shu jumladan QQS | 384,64 / To'landi (Click): | 00'666` → `[('Suv gazsiz Bonaqua Still PET 500ml', 3590)]. It is accepted even though the misread total is 666, because 3590 is printed again on the "TO'LOV UCHUN:" row.`

### P4: Compact rule: accept only a clean money cell and an ID-free name; drop compact rows that just repeat the total
- **Kind / target:** rule_gap / `engines/extract_rules.py::_items`
- **Evidence:** 9 receipts from uzbek, cord-val; estimated fixed: 4
- **Change:** Tighten what the compact rule accepts (all checks are language-independent):
CURRENCY = re.compile(r"(?i)(?<![^\W\d_])(?:rp|rm|idr|uzs|usd|so['’`]?m|s0['’`]?m|сум|руб)(?![^\W\d_])\.?|[$€£=]")
def _money_cell(text):
    t = re.sub(r'\s[A-Z]{1,2}$', '', CURRENCY.sub(' ', text).strip())     # allow a trailing tax code ('9.00 SR')
    return (not re.search(r'[^\W\d_]', t) and len(amounts_in(t)) == 1
            and not t.startswith('-')                                        # '-7,800', '-Rp34,363': discounts
            and not any(re.match(r'0\d', tok) for tok in _NUMBER.findall(t)))  # '0060', '0006', "00'666": codes, not prices
(a) Compact loop: skip the row unless _money_cell(row.cells[-1].text). This rejects 'AIP:0060', 'Farg ona shahar, 64.', "ko'chas1 130-uy", 'POS N 4' and 'FE LLC MARKAZ-6', and keeps 'Rp29,090', 'Rp 36.000', '71000.00 UZS' and '44000.00'.
(b) Reject compact names containing a run of 6 or more digits ('TVR:<id>', 'AID:A<id>').
(c) Skip cells containing '**' in both loops: the masked PAN '<card>' currently gives QTY_PRICE 48*2 = 96.
(d) Add the English word 'check' to HEADER_WORDS ('Check raqami | 2201').
(e) Post-filter: when item-line items (QTY_PRICE / PRICE_QTY_TOTAL / P3) with a positive sum exist, drop compact items whose amount equals the receipt total (±0.5%). This removes 'Nagdsiz | 60 000.00', "TO'LOV UCHUN: | 29 980,00", 'CYMMA: | ОДОБРЕНО | 29980.00 UZS' and 'AID:A<id> | 71000.00 UZS'.
- **Why general:** Cell checks that do not depend on language, plus one English header word. Uzbek evidence spans several merchants: two ERA POS shops, Burger King, Korzinka and the h04 kiosk. CORD evidence is incidental ('AMOUNT | -7,800' in 0008, 'Service Charge | 0006' in 0025; both are also removed by P2). The estimate counts receipts fixed by P4 alone: both captures of r01, the second capture of r12, and h09. The first capture of r12 and h13 also need P5 and are counted there; h12 needs P3 and is counted there. h07 rises to 4/5. h04 stays at F1 0 because no item rows were OCR'd.
- **Regression risks:** Amount cells carrying an unlisted currency or unit word are rejected; extend CURRENCY rather than relax the check. The negative-amount rule drops discount lines that the label sometimes counts as items (0021 'Discount BCA 15%', -34363). That is a label convention, and the item is already missed because the sign is lost. The leading-zero rule would drop an OCR'd price such as '012.000' if it ever sat in a compact cell. The repeat-of-total filter fires only when a positive item-line item exists, so a single compact item equal to the total is never removed on its own.
- **Test:** rows `1 Keks pishiriq / 1.000 Kg X 32 000.00 | Narx | 32 060.00 / QQS s1Z | 0 / MXIK | <id> / pbeN | 0.00 / Naqdsiz | 32 000.00 / Avtorizatsiya kodi | 735142 / TVR:<id> | AIP:0060 / Jami | 32 000.00` → `[('Keks pishiriq', 32000)]. Today ('TVR:<id>', 60) is predicted as well.`
- **Test:** rows `anzil | Farg ona shahar, 64. / Barkaol MFY Yangi asr | ko'chas1 130-uy / FARG ONA VILOYATI. / Yur Manzit | FARG'ONA SHAHRI / 51/<id>` → `[]. Today ('anzil', 64) and ('Barkaol MFY Yangi asr', 1130) are predicted.`
- **Test:** rows `1 пирожки с картофелем / 1.000 дона X 60 000.00 / Narx | 60 000.00 / QQS (12%) | 6 428.57 / MXIK | <id> / pbeN | 0.00 / Nagdsiz | 60 000.00 / Karta turi | Shaxsiy` → `[('пирожки с картофелем', 60000)]. 'Nagdsiz' 60000 is dropped because it equals the total (60000 from the repeated-amount fallback) and an item-line item exists.`

### P5: Item lines (QTY_PRICE): take the name from the same row's left cell; read the price as one money token
- **Kind / target:** rule_gap / `engines/extract_rules.py::_items`
- **Evidence:** 6 receipts from uzbek; estimated fixed: 4
- **Change:** (a) Name (main change). In the QTY_PRICE branch of _items, the text before the match may have fewer than 3 letters, or be a single token of at most 5 letters (such as the unit 'dona' in 'dona 1,00 x 11736,12 = 11736,12'). Then take the name in this order: a NUMBERED row within 2 rows above, which keeps h13's '1. Sirok…' over its Russian same-row cell; else the nearest LEFT cell of the same row that passes _is_name_row ('7up 0,5 π', 'Hydrolife suv 1,5 л'); else _find_name as today.
(b) Price as one money token: in QTY_PRICE replace (?P<price>\d(?:[\d  .,]*\d)?) with (?P<price>\d{1,3}(?:[  '’.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?!\d). If the rest of the cell holds one amount within 1% of qty×price, use it as the line total. '2ona*14 990,00  29 980,00' then gives 14 990 / 29 980 instead of today's <id>.00.
(c) Allow up to two unit words: (?:[^\W\d_]{1,6}\.?\s*)? becomes (?:[^\W\d_]{1,6}\.?\s*){0,2}, so '16,873 kub mEtr × 5 500,00' matches and the line total comes from the 'Narx' row.
(d) When the line total comes from the next cell, differs from qty×price by more than 2x, and qty×price is printed on another row, use qty×price. '1.000 Dona × 15 000.00 | 15 00.00' then gives 15 000. r24's 92 800 vs 92 801.50 and h03's explicit '=' total are untouched.
- **Why general:** The naming rule (a) is cell-position logic seen at 2 merchants (OKA h11, Burger King h07; h08 likely too, but its rows are omitted). (b)-(d) are general regex/arithmetic fixes, but each rests on a single receipt (h13 Korzinka, r24 gas station, r12 ERA POS). Uzbek only: CORD item lines put the name on the row above. The estimate counts h11 and r24 (fixed by P5 alone) plus h13 and the first capture of r12 (both also need P4). h07 rises to 4/5 items; the fries row is not in the dump. h08 is not counted.
- **Regression risks:** Left-cell naming could pick a translation or barcode cell; _is_name_row and the NUMBERED-above precedence guard against this. A real short name before the qty ('Kofe 1 x 15000') is replaced only when a left name cell exists. Two unit words could swallow a name word ('1 Big Mac x 2'); this was not seen in the dumps. The stricter price token changes prices whose grouping OCR broke ('15 00.00'), and those are already wrong. The qty×price override applies only to mismatches over 2x that are corroborated elsewhere on the receipt.
- **Test:** rows `Продавец / Hydrolife suv 1,5 л | 1*6,000=6,000 / В том числе НДС 0% / ШК/А.л | <id>/11144 / ИКПУ | <id> / Код упаковки | 1215421 / Маркировка: / ОБЩИЙ | 6,000` → `[('Hydrolife suv 1,5 л', 6000, qty 1, unit 6000)]. Today it is named 'Продавец'.`
- **Test:** rows `So'm / 1. Sirok KK vanili qora shok. 230% 50g / Сырок КК ванил. в тем.шокол. 23% 50гр | 2ona*14 990,00  29 980,00 / Sh.k./MXIK | <id>/<id>` → `[('Sirok KK vanili qora shok. 230% 50g', 29980, qty 2, unit 14990)]; today the total is <id>.00. The name stays the NUMBERED Uzbek row, not the Russian same-row cell.`
- **Test:** rows `Savdo / 1 Metan gaz / 16,873 kub mEtr × 5 500,00 / Narx | 92 800.00 / QQS (12%) | 9 942.86 / MXIK | <id> / Naqd | 0.00 / Naqdsiz | 92 800.00 / Karta turi | Shaxsiy / To'lov uchun jami / 92 800.00 | UZS` → `[('Metan gaz', 92800, qty 16.873, unit 5500)], with the line total taken from the 'Narx' row. Today [].`

## Analyst: upstream

| Root cause | Kind | Count | Datasets |
|---|---|---|---|
| Page still upside down after orient.py (180 degrees missed) | ocr_upstream | 7 | cord-val |
| Per-crop angle classifier flips short or symmetric crops on upright pages | ocr_upstream | 11 | cord-val, sroie, uzbek |
| One number split across cells by the detector | layout | 3 | cord-val |
| Rows merged, or value column shifted by one line (stacked cells grouped into one row) | layout | 6 | uzbek, cord-val |
| Run of repeated zeros read one too short or one too long (CTC collapse/duplication, mostly bold or double-width TOTAL lines) | ocr_upstream | 6 | cord-val, uzbek |
| Separator and glyph noise inside amount tokens | ocr_upstream | 7 | cord-val, sroie |
| Keyword misread: dropped edge letter, 1 for l, l for I, homoglyphs, Uzbek q read as g | ocr_upstream | 10 | sroie, cord-val, uzbek |
| Cyrillic glyphs in Latin-only receipts (Cyrillic recognizer reading Latin text) | ocr_upstream | 4 | cord-val, sroie |
| Unfixable at OCR level: occlusion, undetected text, wrong or missing digits, cropped photo | unfixable_ocr_error | 11 | sroie, cord-val, uzbek |
| Rule gap: a number inside the keyword cell wins over the amount cell | rule_gap | 10 | cord-val, sroie |
| Rule gap: wrong choice among several printed totals, or missing English keywords | rule_gap | 13 | sroie |
| Rule gap (items): quantity-prefixed rows dropped; subtotal, tax, payment and terminal lines taken as items; multi-line items | rule_gap | 35 | cord-val, uzbek |
| Label convention (items) | label_or_metric_convention | 4 | cord-val |

### U1-orient-verify: Catch 180-degree page misses: confirm auto_orient is on, vote on text-like crop tiles, check orientation after OCR and re-read at 180
- **Kind / target:** ocr_upstream / `engines/orient.py::upright (+ new looks_upside_down(rows)); engines/ppocr.py::PPOCREngine.read_text (or the pipeline right after layout.group_rows)`
- **Evidence:** 7 receipts from cord-val; estimated fixed: 6
- **Change:** (0) Check that the engine used by eval and extraction is built with PPOCREngine(auto_orient=True). The class default is False, and all 7 CORD pages look like pages that were never rotated, with only the word crops rescued by per-crop cls.
(a) Post-OCR check that uses rows only and no language:
  def _amt(t): d=sum(c.isdigit() for c in t); a=sum(c.isalpha() for c in t); return d>=3 and a<=2
  def _word(t): d=sum(c.isdigit() for c in t); a=sum(c.isalpha() for c in t); return a>=3 and a>d
  def looks_upside_down(rows):
      U=sum(len(r.cells)>1 and _word(r.right) and any(_amt(c.text) for c in r.cells[:-1]) for r in rows)
      R=sum(len(r.cells)>1 and _amt(r.right) and any(_word(c.text) for c in r.cells[:-1]) for r in rows)
      return U>=2 and U>2*R
  If it returns True, run OCR again on cv2.rotate(img, ROTATE_180) and group rows again. Keep the rotated pass only if its R2 > U2 and its mean rec score is not lower; then rotation += 180.
  Dump values (U/R): 0005 2/0, 0007 3/0, 0027 3/0, 0036 3/0, 0044 3/0, 0096 5/0, so 6 of 7 trigger; 0091 (1/0) does not. Upright pages stay at U<=1: Uzbek ERA '32 000.00 | UZS' gives U=1 against R of about 14, and CORD 0063 '53200 | AFUNG' gives U=1 against R=4.
(b) Better vote in upright(). Instead of the 15 widest boxes, use every box with 1.5 <= w/h <= 15 and height between 0.5x and 2x the median. Cut crops wider than 4:1 into ceil((w/h)/4) tiles. The cls input is 48x192, so anything wider than 4:1 gets squashed, and the widest boxes (long lines, symmetric '-----' separators) are the most squashed. Use up to 80 tiles and a confidence-weighted score s = mean(+conf if label=='180' else -conf); flip if s > 0.
(c) Recognizer tie-break when |s| < 0.25. Take the 12 most text-like crops (aspect 2 to 10, highest det score), run rec on each crop and on its 180-degree rotation, and flip if mean(score180) > mean(score0) + 0.03 with at least 8 of 12 crops agreeing. Log n180, n and s per page so the cause of the current misses can be confirmed.
- **Why general:** Language-independent: geometry plus script-agnostic models. The evidence is CORD only, but covers at least 5 merchants or templates (LE MINERAL, the Discount/Club Card chain, Thai iced tea, chicken box, Choco Cheese). The check relies on amounts printing to the right of their labels, which holds for Uzbek, Russian and English receipts. It also fixes items and every other field on these pages.
- **Regression risks:** Flagged pages cost about 2x OCR time (about 7% of CORD; about 0% of the Uzbek and SROIE dumps). Layouts that print the amount left of the text could trigger falsely; requiring R2 > U2 and a mean rec score that is not lower before accepting the rotated pass guards against this. The new vote could flip pages that are correct today, so count U>R pages and orientation flips on all three dev sets before and after.
- **Test:** rows `0000 | 40,500 | :yseD / 6 | 59,500 | Total: / 5,409 / Discount: / 63,636 / S656- | CP 360 Club Card / 63,636` → `looks_upside_down=True (U=3, R=0); after the 180-degree re-OCR, total = 59500`
- **Test:** rows `12,750 | Total: / 1,159 | :IHd / -2,045 | Discount: / -2,045 | Exclusive Menber Car / 13,636 | Choco Cheese` → `looks_upside_down=True (U=5, R=0); after re-OCR, total = 12750`
- **Test:** rows `A.MINERAL EOTO... | 8.000 | 8.000 / "NIOL | 51.,636 / TAX 10.00 % | 5,164 / MIOL ONO | 56,800 / IANLL | 110.000 / 53200 | AFUNG` → `looks_upside_down=False (U=1, R=4): the upright page is left alone`

### U2-amount-noise: parse_amount: repair OCR separator and glyph noise, and fix repeated-zero miscounts using the receipt's own number style
- **Kind / target:** ocr_upstream / `schemas/normalize.py::parse_amount (+ new amount_style(cells)); engines/extract_rules.py computes the style once per receipt and passes it in`
- **Evidence:** 12 receipts from cord-val, sroie, uzbek; estimated fixed: 6
- **Change:** (a) Clean the token before parsing.
  - Replace '„' with ','. Drop a leading '·' and turn an inner '·' into '.'.
  - Strip a 1-3 letter currency prefix in any script, keeping the sign: re.sub(r'^(-?)[A-Za-zА-Яа-я]{1,3}\.?\s*(?=[\d↑])', r'\1', s). Covers RM, Rp and 'Rм'.
  - Map lookalikes only when they touch a digit or separator: ↑ to 1; з/З to 3; О/о/O/o to 0. So '↑48.00' becomes 148.00.
  - Collapse runs of separators: re.sub(r'[.,]{2,}', lambda m: m.group()[-1], s). '54.,600' becomes 54,600; '51.,636' becomes 51,636.
  - Drop a separator that has a 1-2 digit group and is followed by a separator of the other kind: re.sub(r'(\d)([.,])(\d{1,2})(?=(?!\2)[.,]\d)', r'\1\3', s). '1.2,00' becomes 12,00; dates such as 12.05.18 are untouched because both separators are the same kind.
  - Reject tokens that start with a separator: '.00' returns None, so the rule moves on instead of returning 0.
(b) Repair zero runs only when the receipt's style confirms it.
  amount_style(all cells), ignoring tokens followed by %:
  - 'int3' if at least 3 tokens fullmatch r'-?\d{1,3}(?:[.,]\d{3})+' and they outnumber tokens ending in r'\d[.,]\d{2}$' at least 3 to 1.
  - 'sp3d2' if at least 3 tokens fullmatch r'\d{1,3}(?: \d{3})+[.,]\d{2}'.
  Repairs touch only runs of the same digit, which is the CTC failure mode:
  - int3, last group is '0' or '00': pad to '000' (60.00 to 60.000; 25.00; 123,00).
  - int3, last group has 4 digits ending in '00': drop one zero (66,5000 to 66,500; 35.0000 to 35.000).
  - sp3d2, a space group of '00': make it '000' (15 00.00 to 15 000.00).
  Anything else is left unchanged.
- **Why general:** Pure number handling with no keywords. Evidence spans 3 datasets and at least 8 merchants. Because the style is detected per receipt, the repair adapts to integer grouping (IDR, UZS), 2-decimal amounts (MYR) and Uzbek space grouping with .00.
- **Regression risks:** The style could be misdetected on receipts that mix 3-decimal quantities ('1.000 Kg') with prices; Uzbek ERA receipts give int3=1 against many dec2 tokens, so nothing is repaired there. A real '60.00' on an int3 receipt would become 60000, but IDR and UZS receipts do not print sub-unit amounts. Letter-to-digit maps apply only next to digits. Add unit tests so dates and times ('13:47:26', '04-11-2026', '12.05.18') pass through unchanged.
- **Test:** rows `2 | Serbu 1 | 40.000 / 2 | Choco Peanut Bread | 20.000 / TOTAL | 60.00 / CASH | 60.000 / CHANGED | 0` → `total = 60000 (style int3; '60.00' repaired to 60.000)`
- **Test:** rows `143.636 / HLD ISW | 1 6.000 / GRAND TOTAL. | 54.,600 / TUNAT | 60.100 / 5.500` → `total = 54600 (currently 600)`
- **Test:** rows `Total Incl. of GST | ↑48.00 / TOTAL SAVING: | 0.00 | TOTAL | 1.2,00` → `the cells parse to 148.00 and 12.00 (currently unparsed and 1.2)`

### U3-keyword-fold: Match keywords on an OCR-folded form: homoglyphs on Latin-dominant receipts, 1/l, q~g, and one edit for long keywords
- **Kind / target:** ocr_upstream / `engines/extract_rules.py::keyword-matching helper (shared by all fields); engines/postprocess.py::fix_mixed_script (add receipt-level script context)`
- **Evidence:** 11 receipts from sroie, cord-val, uzbek; estimated fixed: 5
- **Change:** Apply fold() to BOTH the row text and the keyword lists. Output values still come from the raw text.
  CYR2LAT = str.maketrans('АВЕКМНОРСТУХаеорсухмШш','ABEKMHOPCTYXaeopcyxmWw')
  def fold(s, latin_dom):
      if latin_dom: s = s.translate(CYR2LAT)   # 'Тах'->'Tax', 'Rм'->'Rm', 'РАНА ВАШАН'->'PAHA BAWAH'
      s = s.lower()
      s = re.sub(r'(?<=[a-z])[1|](?=[a-z]|\b)|\b[1|](?=[a-z]{2})', 'l', s)   # tota1, bi11, 1nclusive
      s = re.sub(r'(?<=[a-z])0(?=[a-z])', 'o', s)
      return s.replace('q', 'g')               # Uzbek q read as g: naqdsiz/nagdsiz, raqami/ragami
  def kw_hit(tok, kw): return tok == kw or (len(kw) >= 5 and levenshtein(tok, kw) <= 1)   # tota, totl, otal, tatal, totsl, lnclusive
latin_dom means at least 90% of the receipt's letters are Latin (at least 80% for a single row). The same Cyrillic-to-Latin map becomes the receipt-level step of fix_mixed_script for item and merchant names on Latin-dominant receipts. Exclusion lists (GST, tax, subtotal, summary) must also run on the folded text.
- **Why general:** The patterns come from the recognizer, not from a language: 1 for l, l for I, q read as g, a dropped edge letter, Cyrillic glyphs for Latin letters. The fold runs over the existing Uzbek, Russian and English keyword lists, and no new keywords are added. Seen at 8 or more merchants across 3 datasets. The Uzbek h-ids are spent holdouts; r12 (dev) shows the same q-to-g pattern ('raqand', 'migdo1').
- **Regression risks:** One-edit matching can create new candidates, e.g. 'Totai GST' is a tax line, so exclusions must run on the folded text too. Folding q to g could merge distinct Uzbek words; none of the receipt keywords collide. The homoglyph map must not run on Cyrillic receipts (gold keeps 'л' in h11), which the 90% Latin gate prevents. Never write folded text into output values.
- **Test:** rows `Item 2 | SubTotal Incl GST | 41.20 / Tota | 41.20 / Cash | 512.00 / Change | 470.80` → `total = 41.20 (currently 512.00)`
- **Test:** rows `SUBTOTAL | 56.364 / PB1 | 5,636 / OTAL | 62.000 / CASH | 100,000 / Change | 38,000` → `total = 62000 (currently 100000)`
- **Test:** rows `Grand Tota1 Rм29.30 / (Bi11 Inclusive of 6% GST : RM1.66) / Cash | RM30.30 / Change | RM1.00` → `total = 29.30 (together with U2's currency strip; currently 30.30)`

### U4-no-crop-flips: The page orientation decides for every crop: no per-crop 180-degree flips in the final OCR pass once the page is upright
- **Kind / target:** ocr_upstream / `engines/ppocr.py::PPOCREngine.read_text`
- **Evidence:** 9 receipts from cord-val, sroie, uzbek; estimated fixed: 2
- **Change:** if self.auto_orient:
    image, rotation = upright(image, self._ocr)
use_cls = self.angle_cls and not self.auto_orient   # the page is already upright, so a per-crop flip can only be wrong
out = self._ocr(image, use_det=True, use_cls=use_cls, use_rec=True)
Ship this together with U1. U1's post-OCR check still works without per-crop cls: on an upside-down page the labels become rotated garbage, but those cells are still letters, so U stays high, and the mean rec score drops as a second trigger.
If Uzbek dev regresses, fall back to a row-level flip: flip all cells of a row only when the length-weighted cls votes of that row's word cells (4 or more letters) say 180 with conf > 0.95, and never flip a crop with fewer than 4 alphanumerics or aspect below 2.5.
The README's angle_cls gain (71% to 99%) was measured with auto_orient=False; measure it again with auto_orient=True.
- **Why general:** Language-independent and model-level. Seen on all 3 datasets and 8 or more merchants. In scope: 'Naqd' is read as 'pbeN' in 4 of the 7 Uzbek ERA-format dumps, including dev r01 and r14. Only 2 visible total failures are fixed directly (CORD 0067, and 0070 together with U5); the larger gain is in cash and payment fields that these dumps do not score.
- **Regression risks:** If the page orientation is wrong and U1 misses it, nothing rescues the crops and the whole page is unreadable. A photo with two receipts at different orientations loses per-crop correction. Needs the Uzbek dev re-measurement before merging.
- **Test:** rows `pbeN | 0.00 / Naqdsiz | 32 000.00` → `after the change the upright ERA page reads 'Naqd | 0.00', so the cash amount 0.00 is found`
- **Test:** rows `SUBTOTAL | 69,091 / TAX | 6069 / TOTAL | 0009` → `after the change 'TAX | 6,909' and 'TOTAL | 76,000', so total = 76000 (currently 9)`
- **Test:** rows `Subtotal | 180,000 / Service Charge | 0006 / Pb 1 | 18,900 / Total | 207,900` → `after the change 'Service Charge | 9,000' (no spurious item with value 6)`

### U5-rows: group_rows: horizontally overlapping cells never share a row; merge split digit groups; local skew
- **Kind / target:** layout / `engines/layout.py::group_rows`
- **Evidence:** 9 receipts from cord-val, uzbek; estimated fixed: 2
- **Change:** 1. A row holds at most one cell per column. Measure overlap in the de-tilted frame, with x_r = max x of each box:
  def _xov(a, b): lo=max(x_l[a],x_l[b]); hi=min(x_r[a],x_r[b]); return max(0.0, hi-lo)/max(1.0, min(x_r[a]-x_l[a], x_r[b]-x_l[b]))
  for line in sorted(lines, key=y):
      cands = [r for r in rows[-3:] if abs(y-r.y) <= tol and all(_xov(id(line), id(c)) < 0.3 for c in r.cells)]
      if cands: add the line to min(cands, key=lambda r: abs(y-r.y)) and update that row's y
      else: start a new row
  rows.sort(key=lambda r: r.y)
2. Digit-group fragments. After sorting a row's cells left to right, merge cells[i] (text L) and cells[i+1] (text R) when all of these hold:
  - re.search(r'\d$', L)
  - not re.search(r'[.,]\d{1,2}$', L)
  - re.fullmatch(r'\d{3}([.,]\d{1,2})?', R)
  - the gap is less than 1.5 * char_w, where char_w = (wL + wR) / (len(L) + len(R))
  The merged text is L + ' ' + R, so '20 000' parses like the Uzbek '32 000.00'.
3. Local skew. Replace the single global angle with the median top-edge angle of wide boxes within 4 median line heights of the line (fall back to the global angle), applied as a shear: y' = y - tan(theta_local) * (x - x_mid).
- **Why general:** Pure geometry. Any receipt row has at most one cell per column, and thousands groups are always 3 digits. Evidence covers 2 datasets and 5 or more merchants. The fix also repairs Uzbek key-to-value pairs ('Chek', 'Savdo raqami', 'Sana va vaqt'), which these total/items dumps do not score.
- **Regression risks:** A detector box that over-extends horizontally could split a valid row; requiring overlap above 30% of the narrower cell limits this. Side-by-side two-column layouts (SROIE X<id>) do not overlap in x and are unaffected. The fragment merge could join a quantity and a 3-digit price printed very close together; the char-width gap test, the no-decimals-on-the-left test and the 3-digit right fragment limit this. CORD 0070 ('121 | 79 | 8') is only partly fixed.
- **Test:** rows `boxes (h=20): 'TOTAL' x10-80 y200; '20' x300-330 y201; '000' x336-378 y201` → `row 'TOTAL | 20 000', so total = 20000 (currently 20)`
- **Test:** rows `boxes (h=20, tol=12): 'Sana va vaqt' x10-150 y100; '04-11-2026 13:47:26' x290-500 y106; 'Chek' x10-60 y110; '36785' x430-500 y117` → `rows 'Sana va vaqt | 04-11-2026 13:47:26' and 'Chek | 36785', so receipt number = 36785 (today these are one merged row 'Sana va vaqt | Chek | 04-11-2026 13:47:26 | 36785')`
- **Test:** rows `1113 | 2 | 48.00 | 50.88 | 101.76 | SR / Terminal | 488508 | 21 / 2 | 12.000 | 24.000` → `unchanged (column gaps much wider than a character, the left cell already has decimals, or the right cell is not a 3-digit group)`

## Skeptic verdicts (date proposals only)

- **generality** on `P1`: APPROVE: The analyst's three-merchant count holds only at the level of the error class, since each sub-form rests on one receipt (space on r04, '~' on Wan Sheng, dropped separator on Yong Cen). It still passes the generality test, because all three are the same language-independent error: the separator inside a D/M/YYYY date is damaged by OCR. That error appears at 3 merchants in 2 datasets, including the in-scope Uzbek receipt r04 ('Sana 03 11.2026', a lost dot read as a space). Every form is bounded. Form (a) needs a 4-digit 19xx/20xx year that is not followed by a digit or decimal, skips a match whose two separators are both whitespace, and excludes ':'. Form (b), the zero-width version of r04's lost separator, is keyword-anchored: it only matches directly after the in-scope words date/sana/дата and adds no Malay or Indonesian keywords. The fallback runs only when no row gives a strict in-range date, so no receipt that has a date today can change. I traced the proposed regexes on the other no-date receipts in the dump (h02, h04, both MR DIY copies, Kedai Runcit ZBH, Segi): no gated row matches form (a) or (b). Uzbek phone groups ('+<id>'), space-grouped amounts ('3 214,29') and HH:MM:SS times also fail the patterns. So P1 fixes r04, X<id> and X<id> and adds no new wrong date. It uses no gold values and no label conventions. (needs: None blocking. Recommended: (1) apply the 2015<=year<=2035 check inside _ocr_date's validity test, so an out-of-range first match does not end the search in that row; (2) add negative tests on in-scope rows that pass the gate, e.g. 'Vaqt 12:30 | 3 214,29' -> None and '+<id> | 10:15' -> None, alongside the three positive cases.)
- **generality** on `P2`: REJECT: This is a different error class from P1 (a date glued on the left to a preceding number). The only evidence is one SROIE receipt (Kedai Runcit ZBH), and the analyst confirms there is no Uzbek, Russian or English case. The pattern has no left boundary and its only gate in practice is the colon clock, which almost any header row with a time passes, so it misfires on document numbers: 'INV 0012/03/2019 | 10:15' gives 2019-03-12. The analyst's own negative test passes only because that row has no clock. An unpadded day also takes a glued digit as its tens digit without any warning ('#12342 1/06/2018' read as '...21/06/2018'). That is a silent wrong value, worse than None, and it has no in-scope benefit to justify it. (needs: Reopen only when an in-scope (Uzbek, Russian or English) failure shows a date glued on the left to a preceding number, and only with an anchor stronger than the colon clock, e.g. the date keyword or a '#'/№ receipt-number prefix directly before it.)
- **generality** on `P3`: REJECT: This is a different error class (an OCR-damaged English month name). The only evidence is one SROIE receipt (Segi, 'My' for 'May'). In-scope Uzbek and Russian fiscal receipts print numeric dates, so the in-scope benefit is not shown. Fuzzy matching of 2-4-letter tokens within one edit maps very common receipt tokens to months. 'No'/'No.' is one edit from only 'nov', and 'De' and 'Se' likewise give Dec and Sep. So 'POS 1 No. 2019 | 10:22' gives 2019-11-01 through the colon-clock gate. The analyst's negative test '4 NOS 2018.00 | 4036.00' is stopped by the row gate and never exercises the year-decimal guard it is cited for, so the stated safeguards are not actually tested. (needs: Reopen only with in-scope (English, Uzbek or Russian) receipts showing OCR-damaged month names, and with fuzzy matching that excludes common receipt tokens (no, de, se, ...) or is limited to text right after a date keyword. Tests must include gated negative rows such as 'POS 1 No. 2019 | 10:22' -> None.)
- **regression** on `P1`: APPROVE: Approved on the conditions below. The new reader runs only under `if not found:` in _date_time. So no receipt that has a strict, in-range date today can change. That covers the 'Jami' and 'To'lov uchun jami' receipts, ERA POS, the pharmacy, KFC and 'Narxi:' receipts, and the synthetic receipts, all of which print a date the current parser reads. Their other fields are not touched either. The row gate (a date word or a colon clock, never '.'), the 4-digit 19xx/20xx year with no decimal after it, and the skip of matches whose two separators are both spaces keep these rows out: '(10/30)x16000 | =5 333.33', '+8800.00', '3'400.00*1Wt.=3'400.00', '2 x 3 500 | 7 000' and 'JAMI | 20 500'. Checked against the dumps: r04 'Sana 03 11.2026 17.18' gives 2026-11-03 17:18 through form (a). X<id> ':06-05~2018 12:43:19' gives 2018-05-06 12:43:19 through form (a). X<id> 'DATE: 2504/2017' gives 2017-04-25 through form (b). X<id> ('15-03-13', read as 2013) stays None. Only two ways remain for a working receipt to break. (1) An exception in the new code: extract() calls _date_time without a guard, so an error would lose total, items and every other field on a receipt that merely has no date today. As written, the spec itself raises in form (b). (2) A new date on a receipt where today's None is correct (gold has no date). (needs: 1) DROPPED is written as a raw string but called as DROPPED.match(text, k.end()), which raises AttributeError. Compile it with re.compile and call the compiled pattern's .match(text, pos). Never write re.match(DROPPED, text, k.end()): the third argument is flags. For example k.end()=28 sets the LOCALE flag and raises ValueError. Compile OCR_DMY and CLOCK as well. 2) DROPPED's two alternatives fill groups 1-3 OR groups 4-6. Use whichever set is filled (d, mo, y = m.group(1,2,3) if m[1] else m.group(4,5,6)), so int(None) is never called. 3) _ocr_date must never raise: wrap its body in try/except and return None on error. 4) Add a second loop strictly under `if not found:` after the existing loop. Keep the OTHER_DATE_WORDS skip, the 2015<=year<=2035 check, the time taken from the text after the year, and the same preferred/most-frequent/latest pick. Leave schemas/normalize.py::parse_date untouched. 5) Unit tests: the three given cases; a case for the second alternative ('Date: 25/042017' gives 2017-04-25); 'Sana 03 11 2026 | 14:35' gives None (both separators are spaces); and a receipt that has a strict 'Sana: 28.11.2026 14:35' row plus a fallback-only row, whose date must stay 2026-11-28. 6) Eval diff over all datasets (uzbek, synthetic, sroie, cord): date and time must be identical for every receipt whose date is non-None today. List every receipt whose date goes from None to a value, and check whether any of them has no gold date.)
- **regression** on `P2`: APPROVE: Approved on the conditions below. It uses the same fallback-only path under `if not found:` and the same gate, so no receipt that has a date today can change. Checked against the dump: in '#19536001/06/2018 | 6:31', the current parse_date's 8-digit branch matches '19536001' and returns None, so the receipt has no date today. The colon clock '6:31' passes the gate, and GLUED's first valid finditer match is '01/06/2018', which gives 2018-06-01 and the time 06:31. 'INV 0012/03/2019 | RM 12.50' is not gated (no colon clock, no date word), so it stays None. One remaining risk: a single-digit day glued to a preceding digit ('2' + '1/06/2018' gives the 21st). That only turns a None into a wrong date on a receipt that is already failing; it does not break a working one. The evidence is one receipt in one dataset. That limits how general the fix is, but it is not a regression, so it is not grounds to reject. (needs: 1) In GLUED, group 2 is the separator (the backreference). The day is group 1, the month group 3 and the year group 4. Reading m[2] as the month means int('/'), which raises ValueError and crashes extract(). 2) Run it after P1's forms (a) and (b), inside the same _ocr_date that returns None and never raises. Use it only in the `if not found:` fallback, with the same gate (SALE_DATE_WORDS or the colon-only CLOCK, never '.'). Leave parse_date untouched. 3) Tests: the two given cases, plus a receipt that has a strict 'Sana: 28.11.2026' row and an 'INV 0012/03/2019 | 12:30' row. Its date must stay 2026-11-28, which proves the fallback does not run there. 4) Covered by the same eval diff as P1: date and time unchanged on every receipt that has a date today, and every None-to-value change listed.)
- **regression** on `P3`: APPROVE: Approved on the conditions below. It is fallback-only (`if not found:`), so receipts that have a date today are untouched. Checked against the dump: in 'Date | 25 My 2017 09:41m', 'my' is one edit from May and from no other month, which gives 2017-05-25 and 09:41. The current parse_date misses it because its month pattern needs 3 letters. However, the fuzzy branch matches more than the analyst says. Any month abbreviation with one letter dropped maps to exactly one month: 'No' to Nov, 'Mr' to Mar, 'Jl' to Jul. Common receipt words do too: 'SET' to Sep, 'NOS' to Nov, and this project's own TOTAL_WORDS misreads 'jam' and 'jani' to Jan. 'No' is one of the most common receipt tokens ('Invoice No', 'Table 1 No 2019'). So a colon clock alone is too weak a gate for the fuzzy branch on receipts without a date today. Requiring a date word costs nothing, because the evidence row has 'Date'. The evidence is one receipt in one dataset. That is a point about generality, not a regression. (needs: 1) The FUZZY branch (Levenshtein distance <= 1 to exactly one month) runs only on rows that contain a SALE_DATE_WORDS word (date, sana, дата, vaqt, время), not on rows let through by the colon clock alone. The exact branch (tok[:3] in _MONTHS) may keep the clock-or-keyword gate. 2) Keep the exactly-one-closest-month rule, the 2 <= len(tok) <= 4 limit, English months only, and the year check that rejects a following digit or decimal part. 3) Put it in the same exception-safe _ocr_date (returns None, never raises), after P1's and P2's forms, only under `if not found:`. Leave parse_date untouched. 4) Tests: the three given cases plus '1 No 2019 | 14:35', '2 SET 2020 | 12:30' and '3 jani 2025 | 10:15', which must all give None (colon clock but no date word), and 'Date | 25 My 2017' giving 2017-05-25. 5) Covered by the same eval diff as P1: date and time unchanged on every receipt that has a date today, and every None-to-value change listed.)
- **diagnosis** on `P1`: APPROVE: All three cited receipts show PRED None. The current parse_date really does fail on each of them, so the `if not found:` fallback fires, and each proposed form produces GOLD. r04: in 'Sana 03 11.2026 17.18' pattern 4 cannot match because a space follows '03'. Form (a) reads it with separators ' ' and '.' (not both whitespace), so the match is not skipped and gives 2026-11-03. The row passes the gate on 'sana'. sroie_X<id>: in 'Date | :06-05~2018 12:43:19' the strict pattern breaks on '~'. Form (a) with '~' in the class gives 2018-05-06, and the gate passes on 'date' and '12:43'. sroie_X<id>: in 'DATE: 2504/2017' patterns 1 and 4 both fail on the dropped '/'. Form (a) finds nothing, because (?<!\d) blocks '04/2017'. Form (b) matches directly after 'DATE: ' with DROPPED alternative 1 and gives 2017-04-25. No other row in these receipts passes the gate and produces a competing date. The other PRED-None receipts in the dumps also get no date from P1. h02 and h04 have no gate-passing row. X<id> (both copies) has the 2-digit year '15-03-13', which correctly stays None. So nothing dumped turns from None into a wrong date, and the estimate of 3 is exact. The claim that P1 only runs when nothing strict was found is true. Non-blocking notes: 1. The root cause in all three is an OCR misread of a separator, so 'ocr_upstream' would be the more accurate kind. A rule-side tolerant reader is still the right place for the fix. 2. Each sub-form has one receipt of evidence: whitespace (r04), '~' (Wan Sheng), dropped separator (Yong Cen). 3. Optionally, check the 2015-2035 range inside _ocr_date's finditer loop, so an out-of-range first match does not hide a later valid one. (needs: none)
- **diagnosis** on `P2`: APPROVE: The diagnosis is accurate. In sroie_X<id> the row '#19536001/06/2018 | 6:31' is one digit run, so pattern 4's \b cannot start at '01'. Pattern 5 (\b\d{8}\b) then matches '19536001'. It tries _make_date(1953,60,1) and _make_date(6001,53,19), and both are None, so parse_date returns None, as the proposal says. A fix inside parse_date after that branch would indeed never run. No other row of that receipt gives a strict date, so the fallback fires. P1 forms (a) and (b) find nothing in this row: (?<!\d) blocks every start, and there is no date keyword. Scanning left to right, GLUED's first match is '01/06/2018' ('01', '/', '06', backreference '/', '2018', then a space), which gives 2018-06-01 = GOLD. The gate passes on the colon clock '6:31' ([01]?\d allows a single '6'). No other row passes the gate. Both test cases trace as stated: 'INV 0012/03/2019' has no keyword and no clock, so it is gated out and stays None. The frequency of 1 is honest and plausible. Non-blocking notes: the evidence is a single SROIE receipt, and the root cause is OCR gluing two tokens ('ocr_upstream'/'layout' rather than a pure rule gap). The no-left-boundary form must stay behind both the gate and the whole-receipt fallback, as proposed. (needs: none)
- **diagnosis** on `P3`: APPROVE: The diagnosis is accurate. In sroie_X<id> the row 'Date | 25 My 2017 09:41m' defeats parse_date pattern 2, because [a-z]{3} cannot match the 2-letter 'my'. Patterns 3, 4 and 5 do not match either, and no other row gives a strict date, so the fallback fires. P1 (a)/(b) and P2 GLUED find nothing here, because their separators cannot be letters. MONTH_DMY matches '25 My 2017' with tok='my'. 'my' is not one of the 3-letter keys in _MONTHS. Its Levenshtein distance is 1 to 'may' only ('mar' is 2, all others are 3), so the unique-month rule gives May and 2017-05-25 = GOLD. The gate passes on 'date' and '09:41' ('m' after it is not a digit). No other row passes the gate. Test cases check out: 'ju' is at distance 1 from both 'jun' and 'jul', so it is skipped and gives None. In '4 NOS 2018.00' the (?!\d|[.,]\d) check rejects the year, and the row fails the gate anyway. The frequency of 1 is honest and plausible. Non-blocking notes: this is an OCR misread of 'May' (more precisely 'ocr_upstream'). The evidence is a single SROIE receipt. Fuzzy month tokens such as 'No' giving Nov, or 'Sun' giving Jun, are a small residual risk, limited by the day-token-year shape, the gate and the fallback-only placement. (needs: none)
