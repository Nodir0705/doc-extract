"""Rule-based field extraction: upright OCR rows -> Receipt.

Written for PATTERNS seen across shops, not for one shop's layout:
- keywords in Uzbek Latin, Russian and English ("JAMI", "ИТОГО", "TOTAL", "To'landi", ...)
- the value sits in the same row (right cell) or, if the row has none, in the next row
- totals are VOTED: every total-keyword row proposes an amount; the most common one wins,
  so one misread row cannot decide the answer
- items are found by their "quantity x price" line; the name is the nearest text row above it
"""

import contextvars
import datetime as dt
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

from engines.layout import Row, group_rows
from schemas.documents import Currency, FiscalInfo, LineItem, PaymentMethod, Receipt
from schemas.normalize import parse_amount, parse_date

# ------------------------------------------------------------------ text helpers

_APOSTROPHES = re.compile(r"[’ʻʼ`'‘]")


def kw(text: str) -> str:
    """Keyword form: lower case, apostrophes removed ("To'landi" / "Toʻlandi" -> "tolandi")."""
    return _APOSTROPHES.sub("", text.lower())


# A number is EITHER digit groups joined by a thousands separator that is followed by EXACTLY
# 3 digits ("20 500", "20'350.00", "1,071") OR a plain run of digits ("15700.00", "44578,31").
# So "12 0" is two numbers (12 and 0), never 120; and "20'350.00" is one number, never 20 + 350.
# \u00a0 / \u202f are no-break spaces (written as escapes so they stay visible in the source).
_NUMBER = re.compile(r"(?<!\d)(?:\d{1,3}(?:[   '’.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?!\d)")


# How this receipt prints money, set by extract() for the receipt being read: "int3" = whole
# amounts in 3-digit groups (IDR, UZS: "50.000"), "sp3d2" = space groups + 2 decimals ("32 000.00").
_STYLE: contextvars.ContextVar[str | None] = contextvars.ContextVar("amount_style", default=None)


def _amount_style(rows: list[Row]) -> str | None:
    tokens = [t for r in rows for c in r.cells for t in re.findall(r"-?\d[\d.,]*\d(?!\s?%)", c.text)]
    int3 = sum(bool(re.fullmatch(r"-?\d{1,3}(?:[.,]\d{3})+", t)) for t in tokens)
    dec2 = sum(bool(re.search(r"\d[.,]\d{2}$", t)) for t in tokens)
    if int3 >= 3 and int3 >= 3 * dec2:
        return "int3"
    texts = [c.text for r in rows for c in r.cells]
    if sum(bool(re.search(r"(?<!\d)\d{1,3}(?: \d{3})+[.,]\d{2}(?!\d)", t)) for t in texts) >= 3:
        return "sp3d2"
    return None


def _repair_amounts(text: str) -> str:
    """OCR noise inside amount tokens (gold labels never pass through here: parse_amount is
    unchanged). Separators: '54.,600' -> '54,600', '1.2,00' -> '12,00', '„' -> ','. Look-alikes
    next to digits: '↑48.00' -> '148.00', 'RMO.47' -> 'RM0.47'. A CTC-collapsed or doubled run
    of zeros, only when the receipt's own style says so: '60.00' / '66,5000' -> '60.000' / '66,500'
    on int3 receipts, '15 00.00' -> '15 000.00' on sp3d2 receipts."""
    s = text.replace("„", ",")
    s = re.sub(r"(\d)\s+\.(\d{2})(?!\d)", r"\1.\2", s)             # "26 .50", "RM8 .35"
    s = re.sub(r"[↑]|[зЗ](?=\d)", lambda m: "1" if m.group() == "↑" else "3", s)
    s = re.sub(r"(?<=\d[.,])[OoОо](?=\d)|(?<=\d)[OoОо](?=[.,]\d)|(?<=\b(?:RM|Rp|rm|rp))[OoОо](?=[.,]\d)", "0", s)
    s = re.sub(r"(?<=\d)[.,]{2,}(?=\d)", lambda m: m.group()[-1], s)
    s = re.sub(r"(\d)([.,])(\d{1,2})(?=(?!\2)[.,]\d)", r"\1\3", s)
    style = _STYLE.get()
    if style == "int3":
        s = re.sub(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})*[.,])(0{1,2})(?![\d.,%]|\s%)", lambda m: m[1] + "000", s)
        s = re.sub(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})*[.,]\d{2}0)0(?![\d.,])", r"\1", s)
    elif style == "sp3d2":
        s = re.sub(r"(?<!\d)(\d{1,3}) 00([.,]\d{2})(?!\d)", r"\1 000\2", s)
    return s


_CURRENCY_SUFFIX = {"so", "som", "sum", "s", "uzs", "rp", "rm", "idr", "usd", "сум", "руб", "р"}


_DATE_SPAN = re.compile(r"(?<![\d.,])\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2})(?![\d.,])")


def amounts_in(text: str) -> list[Decimal]:
    """All money-looking numbers in a text, left to right.

    Skipped: percentages ("12%"), long digit runs without decimals (IDs, card and phone numbers)
    and tokens that start with a separator (".00" is a misread, not zero).
    """
    out = []
    text = _repair_amounts(text)
    dates = [d.span() for d in _DATE_SPAN.finditer(text)]
    for m in _NUMBER.finditer(text):
        token = m.group().strip()
        if any(a <= m.start() < b for a, b in dates):     # "05/10/2025": a date, not three numbers
            continue
        if re.search(r"№\s*$", text[:m.start()]):         # "Продажа №1949": a document number
            continue
        if m.start() >= 1 and text[m.start() - 1] in ".," and (m.start() < 2 or not text[m.start() - 2].isdigit()) \
                and not re.search(r"[.,]\d{1,2}$", token):
            continue                                       # ".00" alone is a misread; in "ИТОГ: ..39.99" the dots lead
        if re.match(r"\s?%", text[m.end():]):              # "12%" and "10.00 %" are rates, not money
            continue
        glued = re.match(r"[^\W\d_]+", text[m.end():])
        if glued and glued.group().lower() not in _CURRENCY_SUFFIX and not re.search(r"[.,]\d{1,2}$", token):
            continue                                       # "6ST" (GST misread), "10CM", "4DOTIPS": codes, units
        n_digits = sum(ch.isdigit() for ch in token)
        if n_digits >= 9 and not re.search(r"[.,]\d{1,2}$", token):
            continue
        value = parse_amount(token)
        if value is not None:
            out.append(value)
    return out


def _word_pattern(w: str) -> str:
    stem = w.endswith("*")
    return r"(?<![^\W\d_])" + re.escape(w.rstrip("*")) + ("" if stem else r"(?![^\W\d_])")


def _has(text: str, words: tuple[str, ...]) -> bool:
    """Whole-word match. A trailing * matches a word STEM, for Russian endings: "карт*" matches
    карта / карты / картой."""
    t = kw(text)
    return any(re.search(_word_pattern(w), t) for w in words)


def _after(text: str, words: tuple[str, ...]) -> str:
    """Keyword form of the text AFTER the last keyword: '1 Total 20.000' -> ' 20.000'.
    (kw() only drops apostrophes, which never changes the value of an amount.)"""
    t = kw(text)
    ends = [m.end() for w in words for m in re.finditer(_word_pattern(w), t)]
    return t[max(ends):] if ends else t


# "jani", "jam1": the same word as OCR often misreads it (m<->n, i<->1)
TOTAL_WORDS = ("tolov uchun jami", "tolov uchun jani", "jami tolov", "tolandi", "tolov qilish", "umumiy tolov",
               "jami", "jani", "jam1", "jam", "итого", "итог", "нтог", "нтого", "всего", "к оплате", "общий", "общая сумма",
               "total", "grand total", "due", "to be paid", "payable")
VAT_WORDS = ("qqs", "ндс", "vat", "ққс", "ққс",
             "pb1", "pajak", "ppn")      # Indonesian: PB1 = restaurant tax, pajak = tax, PPN = VAT
NOT_TOTAL = VAT_WORDS + ("soni", "chegirma", "скидка", "discount", "items", "naqd", "nagd", "qaytim", "сдача",
                         "change")
# Only for the total VOTE: "Total Qty", "Sub Total", "Total Sales (Excluding GST)", "TOTAL SAVING" are
# not the amount paid (but "Sub Total" still ends the item region).
NOT_TOTAL_VOTE = NOT_TOTAL + ("qty", "quantity", "sub", "excl*", "saving*", "qos", "q0s", "qq5", "oqs", "0qs",
                              "date",       # "Due Date: 12/05/2018"
                              "без скид*", "бе3 скид*")    # "ИТОГО БЕЗ СКИДКИ": the amount before the discount
HEADER_WORDS = ("stir", "inn", "инн", "стир", "jshshr", "sana", "дата", "date", "chek", "check", "чек", "receipt",
                "manzil", "адрес", "tel", "тел", "telefon", "телефон", "phone", "kassir", "кассир", "tax id")
NOISE_WORDS = VAT_WORDS + ("nagd", "nagdsiz", "mxik", "mk", "ishlab", "shtrix", "kod", "код", "sh.j", "shj", "narx", "rrn",
                           "terminal", "karta", "naqd", "naqdsiz", "uzcard", "humo", "visa", "savdo", "bank",
                           "card", "qaytim", "chegirma", "smena", "kassa", "operatsiya", "javob", "versiyasi",
                           "fiskal", "fm", "seriya", "остаток", "сдача", "скидка", "bankcard", "keshbek",
                           # Russian: "HAC" = OCR of "НДС"; "ТОВАР" (OCR "TOBAP"), "ПРИХОД", "Продажа №": labels
                           "hac", "товар", "tobap", "приход", "продажа")
CARD_WORDS = ("naqdsiz", "nagdsiz", "karta", "bank kartasi", "plastik", "uzcard", "humo", "visa", "mastercard",
              "bankcard", "cashless", "card", "безнал*", "карт*", "банковск*")
CASH_WORDS = ("naqd", "nagd", "naqd pul", "налич*", "cash")          # nagd: q read as g
CHANGE_WORDS = ("qaytim", "сдача", "change", "change due")
LEGAL_MARKERS = ("mchj", "m.ch.j", "ooo", "ооо", "xk", "yatt", "ип", "ip", "aj", "llc", "chp", "xususiy")

# ------------------------------------------------------------------ single fields


_TOTAL_TOKENS = {t for w in TOTAL_WORDS for t in w.split()}


def _misread_total(text: str) -> int | None:
    """End position (in kw(text)) of the word 'total' misread by one letter: 'Tota', 'OTAL',
    'Totai', 'Tota1'. Only this word: one edit from other keywords hits real words ('change' /
    'charge')."""
    from eval.text_metrics import levenshtein
    for m in re.finditer(r"[^\W_]{4,6}", kw(text)):
        tok = m.group()
        if tok != "total" and sum(ch.isalpha() for ch in tok) >= 3 and levenshtein(tok, "total") <= 1:
            return m.end()
    return None
TENDER_WORDS = CASH_WORDS + CARD_WORDS + ("paid", "payment", "received", "tender*", "pay")


def _tendered_minus_change(rows: list[Row]) -> Decimal | None:
    """Tendered amount (cash/card/paid row just above the change row) minus the change."""
    for i, row in enumerate(rows):
        if not _has(row.text, CHANGE_WORDS):
            continue
        change = amounts_in(_after(row.text, CHANGE_WORDS))
        if not change:
            return None
        for j in range(i - 1, max(-1, i - 4), -1):
            if _has(rows[j].text, TENDER_WORDS) and not _has(rows[j].text, CHANGE_WORDS):
                paid = amounts_in(rows[j].cells[-1].text)       # one clean amount: not "78-10"
                if len(paid) == 1 and paid[0] > change[-1]:
                    return paid[0] - change[-1]
                return None
        return None
    return None


def _tax_only(text: str) -> bool:
    """'Total GST', 'TOTAL TAX', 'TAX TOTAL:' state the tax, not the total. 'Total incl. GST'
    and 'Total with GST' have another word and stay totals."""
    words = re.findall(r"[^\W\d_]+", kw(text))
    return any(w in EN_TAX for w in words) and all(w in EN_TAX or w in _TOTAL_TOKENS for w in words)


def _total(rows: list[Row]) -> Decimal | None:
    """Vote over total-keyword CELLS (a row may hold "QQS JAMI ...=2'185.72 | JAMI =20'400.00",
    so keywords are checked per cell, not per row). Fallbacks: cash + card paid; then the largest
    amount printed at least twice (fiscal receipts repeat the total: total, paid, card slip)."""
    votes: Counter = Counter()
    late_votes: Counter = Counter()          # printed after the change row
    last_vote: dict = {}
    # The change row closes the sale: "Total : 60.00 | 3.60" printed after it is a GST summary.
    change_row = next((i for i, r in enumerate(rows) if _has(r.text, CHANGE_WORDS) and amounts_in(r.text)), None)
    for i, row in enumerate(rows):
        for c, cell in enumerate(row.cells):
            fuzzy = None if _has(cell.text, TOTAL_WORDS) else _misread_total(cell.text)
            if (fuzzy is None and not _has(cell.text, TOTAL_WORDS)) or _has(cell.text, NOT_TOTAL_VOTE) \
                    or _tax_only(cell.text):
                continue
            # only AFTER the keyword: in "1 Total | 20.000" the 1 is an item count, not the total
            after = kw(cell.text)[fuzzy:] if fuzzy is not None else _after(cell.text, TOTAL_WORDS)
            values = [v for v in amounts_in(after) if v > 0]
            if not values:                                     # value(s) in the next cells of the row
                values = [v for nxt_cell in row.cells[c + 1:] if not _has(nxt_cell.text, VAT_WORDS)
                          for v in amounts_in(nxt_cell.text) if v > 0]
                # "Umumiy to'lov: | 9428.57 | 88000.00": the VAT lost its label to the next row.
                # VAT is always a fraction of the total, so of several amounts the LARGEST is the total.
                values = [max(values)] if values else []
            nxt = rows[i + 1].text if i + 1 < len(rows) else ""
            if not values and sum(ch.isalpha() for ch in nxt) <= 4:   # "To'lov uchun jami" / "29 000.00 UZS"
                values = [v for v in amounts_in(nxt) if v > 0]
            if values:
                v = values[-1] if len(values) == 1 else values[0]
                late = change_row is not None and i > change_row
                (late_votes if late else votes)[v] += 1
                last_vote.setdefault(v, i) if late else last_vote.__setitem__(v, i)
    if not votes:
        votes = late_votes
    paid_back = _tendered_minus_change(rows)
    if paid_back is not None:
        # tendered - change is the amount paid: trust it when the receipt prints it as a total
        # (or anywhere else besides the tendered row) - it settles misread or competing totals
        printed = Counter(v for r in rows for v in set(amounts_in(r.text)))
        on_total_rows = {v for r in rows if any(_has(c.text, TOTAL_WORDS) for c in r.cells) for v in amounts_in(r.text)}
        if paid_back in votes or paid_back in on_total_rows or printed[paid_back] >= 2 or not votes:
            return paid_back
    if votes:
        top = max(votes.values())
        tied = [v for v, n in votes.items() if n == top]
        best = max(tied)
        # A rounding adjustment prints two totals within cents of each other ("Total incl. GST 8.11 /
        # Rounding -0.01 / TOTAL ROUNDED 8.10"): the LATER one is the amount paid. Otherwise the
        # larger one (VAT and other fractions of the total are smaller).
        close = [v for v in tied if best - v <= best * Decimal("0.01")]
        return _paid_check(rows, max(close, key=lambda v: last_vote[v]), change_row)
    paid = _paid(rows)
    if paid["cash"] + paid["card"]:
        return paid["cash"] + paid["card"]
    seen = Counter(v for row in rows for v in set(amounts_in(row.text)) if v >= 100)
    repeated = [v for v, n in seen.items() if n >= 2]
    return max(repeated) if repeated else None


def _paid_check(rows: list[Row], voted: Decimal, change_row: int | None) -> Decimal:
    """Without change, the amount paid (card + cash) is the total. OCR misreads the total row more
    often than both the payment row and the item lines ("НТОГ =78.00" / "БЕЗНАЛИЧНЫМИ =785.00"),
    so the paid amount wins when the receipt supports it better: printed on more rows, or the
    item list adds up to it and not to the voted total."""
    if change_row is not None:
        return voted
    paid = _paid(rows)
    p = paid["cash"] + paid["card"]
    if not p or abs(p - voted) <= voted * Decimal("0.01"):
        return voted
    printed = Counter(v for r in rows for v in set(amounts_in(r.text)))
    items_sum = sum((i.total_price for i in _items(rows, _item_end(rows), None)), Decimal(0))

    def support(v: Decimal) -> int:
        return printed[v] + 2 * (abs(items_sum - v) <= v * Decimal("0.01"))
    return p if support(p) > support(voted) else voted


# VAT / tax keyword, searched on the ORIGINAL text (so m.end() indexes it). OCR variants of QQS
# (Q read as O or 0, S as 5) as whole words; "Sh. J. QS" = "shu jumladan QQS" with a Q dropped.
VAT_KEY = re.compile(r"(?<![^\W\d_])(?:qqs|q[o0]s|qq5|[o0]qs|ққс|ндс|vat|tax(?:es)?|gst|hst|pst|sst|pb1|pajak|ppn)(?![^\W\d_])"
                     r"|(?<![^\W\d_])sh\.?\s*j\.?\s*q{1,2}[s5](?![^\W\d_])", re.I)
EN_TAX = ("tax", "taxes", "gst", "hst", "pst", "sst", "vat")


def _is_vat_row(text: str) -> bool:
    """A row that states a VAT amount. English tax words also appear in headers ('TAX INVOICE',
    'GST Reg No') and in total lines ('TOTAL INCL. GST | 9.60'), which are not VAT rows."""
    if not VAT_KEY.search(text):
        return False
    if _has(text, EN_TAX):
        if _has(text, ("invoice", "reg*", "id", "no", "number", "code")):
            return False
        if _has(text, ("incl*", "excl*", "before", "after", "without")) and \
                _has(text, ("total", "amount", "amt", "subtotal", "sub total")):
            return False
    return True


VAT_FREE = re.compile(r"qqs\s*s[i1l][z2]|без\s*ндс|ққс\s*сиз|ндс\s*не\s*облаг|(?:vat|tax)\s*(?:exempt|free)|non-?taxable")
ZERO_RATE = re.compile(r"(?:qqs|ққс|ндс|vat|tax|gst)\W{0,3}0+(?:[.,]0+)?\s*%")     # "НДС 0%"; not "НДС 10%"


def _vat_free(text: str) -> bool:
    t = kw(text)
    return bool(VAT_FREE.search(t) or ZERO_RATE.search(t))


def _vat_amount(text: str) -> Decimal | None:
    """First amount AFTER the VAT keyword ('QQS JAMI 12.0%=739.29' -> 739.29, not a later number).
    'QQS siz' / 'без НДС' (= without VAT), or a 0% rate with no amount after it -> 0."""
    t = kw(text)
    if VAT_FREE.search(t):
        return Decimal(0)
    m = VAT_KEY.search(text)
    values = amounts_in(text[m.end():]) if m else amounts_in(text)
    if ZERO_RATE.search(t) and not any(v > 0 for v in values):
        return Decimal(0)
    return values[0] if values else None


SUBTOTAL_WORDS = ("subtotal", "sub total", "sub-total", "subttl", "sub ttl", "net total")
NOT_TAX_ADJ = ("service", "svc", "srv", "chg", "charge", "discount", "disc", "rounding", "round*", "tip*",
               "gratuity", "delivery", "packaging", "bag", "cash", "card", "change", "paid")


def _tax_by_arithmetic(rows: list[Row]) -> Decimal | None:
    """Tax added on top of a subtotal, found by its arithmetic instead of its label ('PB1',
    'PAJAK', 'P.Rest' are tax in Indonesia): below a subtotal row, the first row whose amount
    equals subtotal + the rows between is the total, and the one positive in-between row that is
    not a service, discount or rounding line, worth 0.5%-25% of the subtotal, is the tax."""
    for s, row in enumerate(rows):
        if not _has(row.text, SUBTOTAL_WORDS):
            continue
        vals = amounts_in(row.cells[-1].text)
        if not vals or vals[-1] <= 0:
            continue
        base, adj = vals[-1], []
        for j in range(s + 1, min(s + 7, len(rows))):
            cell = rows[j].cells[-1].text
            v = amounts_in(cell)
            if not v:
                continue
            a = -v[-1] if cell.lstrip().startswith("-") else v[-1]
            if adj and abs(base + sum(x for _, x in adj) - a) <= max(Decimal("0.02"), base * Decimal("0.0001")):
                tax = [x for t, x in adj if x > 0 and not _has(t, NOT_TAX_ADJ)]
                if len(tax) == 1 and base * Decimal("0.005") <= tax[0] <= base * Decimal("0.25"):
                    return tax[0]
                break
            adj.append((rows[j].text, a))
    return None


def _per_item_vat(rows: list[Row], cands: list[tuple[int, Decimal, bool]]) -> Decimal:
    """No receipt-level VAT line was recognised, only several VAT lines. VAT is additive:
    a line equal to the sum of the lines above it is the receipt VAT; a line below the first total
    row after the VAT lines is receipt-level; an unrated line after rated item lines is too;
    otherwise the receipt VAT is the sum of the per-item lines."""
    vals = [v for _, v, _ in cands]
    for k in range(len(vals) - 1, 0, -1):
        if abs(vals[k] - sum(vals[:k])) <= Decimal("0.02"):
            return vals[k]
    ref = next((i for i in range(cands[0][0] + 1, len(rows))
                if _has(rows[i].text, TOTAL_WORDS) and not _has(rows[i].text, NOT_TOTAL)), len(rows))
    after = [v for i, v, _ in cands if i >= ref]
    if after:
        return after[-1]
    if not cands[-1][2] and any(rate for _, _, rate in cands[:-1]):
        return vals[-1]
    return sum(vals)


def _rate(text: str) -> Decimal | None:
    m = re.search(r"(?<![\d.,])(\d{1,2}(?:[.,]\d{1,2})?)\s*%", text)
    r = Decimal(m[1].replace(",", ".")) if m else None
    return r if r and 0 < r <= 30 else None


def _rate_check(rows: list[Row], i: int, v: Decimal | None, total: Decimal | None) -> Decimal | None:
    """Row i prints a VAT rate r%. Whether prices include VAT (UZ 12%) or tax is added on top (10%),
    VAT = total * r / (100 + r). If v disagrees, the printed amount nearest that value within
    8 rows wins ("Sh. J. QQS: 12% | 88000.00" takes 9428.57 from the row above); else v stays
    (mixed-rate receipts legitimately have less VAT)."""
    r = _rate(rows[i].text)
    if not total or not r:
        return v
    e = total * r / (100 + r)
    tol = max(e * Decimal("0.005"), Decimal("0.02"))
    if v is not None and abs(v - e) <= tol:
        return v
    for j in sorted(range(i - 8, i + 9), key=lambda k: abs(k - i)):
        if 0 <= j < len(rows):
            hit = next((a for a in amounts_in(rows[j].text) if abs(a - e) <= tol), None)
            if hit is not None:
                return hit
    return v


def _vat(rows: list[Row], total_row: int, total: Decimal | None = None) -> Decimal | None:
    total_vat, last, total_vat_i, last_i = None, None, None, None
    values, markers, cands, rate_rows = [], 0, [], []
    for i, row in enumerate(rows):
        if not _is_vat_row(row.text):
            continue
        markers += _vat_free(row.text)
        v = _vat_amount(row.text)
        nxt = rows[i + 1].text if i + 1 < len(rows) else ""
        # value on the next row, but never an ID or barcode row ("ШК/А.л | 4780.../11144")
        if v is None and sum(ch.isalpha() for ch in nxt) <= 4 and not re.search(r"\d{9,}|\d\s*/\s*\d", nxt):
            vals = amounts_in(nxt)
            v = vals[0] if vals else None
        if v is None:
            if _rate(row.text):
                rate_rows.append(i)                        # "10% Tax Included": a rate, no amount
            continue
        values.append(v)
        cands.append((i, v, "%" in row.text))
        if _has(row.text, ("jami", "итого", "всего", "total", "jam")) or i >= total_row:
            total_vat, total_vat_i = v, i                  # the receipt-level VAT line
        last, last_i = v, i
    if total_vat is None and last is None:
        t = _tax_by_arithmetic(rows)
        if t is None:
            t = next((h for i in rate_rows if (h := _rate_check(rows, i, None, total)) is not None), None)
        return t
    if total_vat is None and len(cands) > 1:
        return _per_item_vat(rows, cands)
    if total_vat is not None and total_vat > 0 and total:
        # Every item says "QQS siz" (VAT-free) and the receipt-level line is a tiny amount: a
        # misread 0.00 ("Jami QQS 0.60" with 1 VAT-free item, total 24 000).
        item_lines = sum(any(QTY_PRICE.search(c.text) or PRICE_QTY_TOTAL.search(c.text) for c in r.cells)
                         for r in rows)
        others = list(values)
        others.remove(total_vat)
        if markers and markers >= item_lines and not any(v > 0 for v in others) \
                and total_vat < Decimal("0.005") * total:
            return Decimal(0)
    if total_vat is not None:
        return _rate_check(rows, total_vat_i, total_vat, total) if total_vat > 0 else total_vat
    return _rate_check(rows, last_i, last, total) if last and last > 0 else last


SALE_DATE_WORDS = ("chek vaqti", "vaqt", "sana", "дата", "время", "date")
OTHER_DATE_WORDS = ("royxatdan", "otgan", "ishlab chiqarilgan", "yaroqlilik", "amal qilish", "регистрац",
                    "годен", "срок", "изготов", "exp", "registered")


# OCR-damaged D/M/YYYY dates, read only when no row has a clean date (see _ocr_date).
_CLOCK = re.compile(r"(?<!\d)([01]?\d|2[0-3]):[0-5]\d(?!\d)")          # colon only: "12.50" is a price
_SEP = r"(\s*[-/.,~_–—−]\s*|\s+)"
_OCR_DMY = re.compile(rf"(?<!\d)(\d{{1,2}}){_SEP}(\d{{1,2}}){_SEP}((?:19|20)\d{{2}})(?!\d|[.,]\d)")
_DATE_KEY = re.compile(r"(?<![^\W\d_])(?:date|sana|дата)[^\W\d_]*\s*[:.]?\s*", re.I)
_DROPPED = re.compile(r"(\d{2})(\d{2})[-/.~]((?:19|20)\d{2})(?!\d)|(\d{2})[-/.~](\d{2})((?:19|20)\d{2})(?!\d)")


def _in_range(d: dt.date | None) -> bool:
    return d is not None and 2015 <= d.year <= 2035     # "2043-01-06" is a misread, not a date


def _ocr_date(text: str) -> dt.date | None:
    """A D/M/YYYY date whose separator OCR damaged: 'Sana 03 11.2026' (dot read as a space),
    ':06-05~2018' (look-alike), 'DATE: 2504/2017' (separator dropped, only right after a date
    word, because NNNN/YYYY document numbers are common elsewhere). Only rows with a date word
    or a colon clock are read. Never raises: extract() would lose every field."""
    from schemas.normalize import _make_date
    try:
        if not (_has(text, SALE_DATE_WORDS) or _CLOCK.search(text)):
            return None
        for m in _OCR_DMY.finditer(text):
            if not (m[2].strip() or m[4].strip()):        # "03 11 2026": phone or amount digits
                continue
            a, b, y = int(m[1]), int(m[3]), int(m[5])
            d = _make_date(y, b, a) or _make_date(y, a, b)   # day first, like parse_date
            if _in_range(d):
                return d
        for k in _DATE_KEY.finditer(text):
            m = _DROPPED.match(text, k.end())
            if m:
                a, b, y = (m[1], m[2], m[3]) if m[1] else (m[4], m[5], m[6])
                d = _make_date(int(y), int(b), int(a)) or _make_date(int(y), int(a), int(b))
                if _in_range(d):
                    return d
    except (ValueError, TypeError, IndexError):
        return None
    return None


def _date_time(rows: list[Row]) -> tuple[dt.date | None, dt.time | None]:
    """Receipt date. Rows naming another date (cash-register registration, production, expiry)
    are skipped; rows with sale-time words are preferred; among the rest the most frequent
    date wins (ties -> latest). Time = HH:MM[:SS] right after the date's year.
    Only if NO row has a clean date: a second pass with the OCR-tolerant reader."""
    found = []                                            # (preferred?, date, time)
    for reader in (parse_date, _ocr_date):
        for row in rows:
            if _has(row.text, OTHER_DATE_WORDS):
                continue
            text = row.text.replace("_", " ")             # "17.10.25_11:21": some printers join date and time
            d = reader(text)
            if not _in_range(d):
                continue
            tail = text.split(str(d.year), 1)[-1]
            m = re.search(r"([01]?\d|2[0-3])[:.]([0-5]\d)(?:[:.]([0-5]\d))?(?!\d)", tail)
            t = dt.time(int(m[1]), int(m[2]), int(m[3] or 0)) if m else None
            found.append((_has(row.text, SALE_DATE_WORDS), d, t))
        if found:
            break
    if not found:
        return None, None
    pool = [f for f in found if f[0]] or found
    counts = Counter(d for _, d, _ in pool)
    best = max(counts, key=lambda d: (counts[d], d))
    return best, next(t for _, d, t in pool if d == best)


def _ru_inn(tok: str) -> bool:
    """Russian INN check digits: 10 digits (company) or 12 digits (individual entrepreneur)."""
    d = [int(c) for c in tok]
    check = lambda w: sum(a * b for a, b in zip(w, d)) % 11 % 10              # noqa: E731
    if len(d) == 10:
        return check((2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[9]
    if len(d) == 12:
        return check((7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[10] and check((3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[11]
    return False


def _tax_id(rows: list[Row]) -> str | None:
    """Uzbek STIR (9 digits) / PINFL (14), or a Russian INN (10 or 12) whose check digits are right."""
    for i, row in enumerate(rows):
        if not _has(row.text, ("stir", "inn", "инн", "стир", "jshshr", "pinfl", "tax id", "tin",
                               # OCR reads the Cyrillic label "ИНН" as Latin "HHH", "MHH", "WHH" ...
                               "hhh", "mhh", "nhh", "uhh", "ihh", "whh", "vhh", "vmh")):
            continue
        for text in (row.text, rows[i + 1].text if i + 1 < len(rows) else ""):
            tokens = re.findall(r"\d+", text)
            for tok in tokens:                             # "ИНН 7800000000 ККТ 000100012": the INN, not the KKT
                if len(tok) in (10, 12) and _ru_inn(tok):
                    return tok
            for tok in tokens:                             # "STIR: 201234567 NKM S/R: 10003547"
                if len(tok) in (9, 14):
                    return tok
            joins = []                                     # spaced printing "317 098 869 700 15", "7800000 000"
            for a in range(len(tokens)):
                joined = ""
                for b in range(a, len(tokens)):
                    joined += tokens[b]
                    if len(joined) > 14:
                        break
                    joins.append(joined)
            for j in joins:
                if len(j) in (10, 12) and _ru_inn(j):
                    return j
            for j in joins:
                if len(j) in (9, 14):
                    return j
    return None


def _receipt_number(rows: list[Row]) -> str | None:
    """FISCAL receipt number (project decision), in order of reliability:
    1. explicit fiscal labels: 'RS:28616', 'Chek raqami: 289471', 'Check raqami | 2201'
    2. a plain 'Chek | 36785' / 'Чек № 92292' row (ERA POS prints the fiscal number this way)
    The shop's own counter ('savdo cheki 309') and date fragments are never taken."""
    explicit, plain = None, None
    for row in rows:
        t = kw(row.text)
        if re.search(r"savdo\s*cheki?|chek-invoys", t):
            continue
        m = re.search(r"(?:\brs|(?:chek|check)\s*ra[qg]am[il1]|номер\s*чека|fiscal receipt)\s*[:№#]?\s*(\d{2,10})(?![\d\-./])", t)
        if m and explicit is None:
            explicit = m[1]
        m = re.search(r"(?:chek|check|чек|receipt)\s*(?:no\.?|#|№|n)?\s*[:№#]?\s*(\d{2,10})(?![\d\-./])", t)
        if m and plain is None:
            plain = m[1]
    return explicit or plain or _chek_drifted(rows)


_CHEK = re.compile(r"(?:chek|чек)\s*(?:no\.?|#|№|n)?\s*[:№#]?")     # a BARE label cell
_SHORT = re.compile(r"[#№]?\s*(\d{2,8})")                       # not a 9-digit STIR or a date


def _chek_drifted(rows: list[Row]) -> str | None:
    """A bare 'Chek' cell with no number (ERA POS two-column header): the number drifted later
    in the row (past the date) or to the row above or below. Ambiguity -> None."""
    def texty(cell) -> bool:                                         # a text label owns the cell after it
        return sum(ch.isalpha() for ch in cell.text) >= 3
    for i, row in enumerate(rows):
        for c, cell in enumerate(row.cells):
            if not _CHEK.fullmatch(kw(cell.text).strip()):
                continue
            for k in range(c + 1, len(row.cells)):
                m = _SHORT.fullmatch(row.cells[k].text.strip())
                if m and (k == c + 1 or not texty(row.cells[k - 1])):
                    return m[1]
            cands = {m[1] for j in (i - 1, i + 1) if 0 <= j < len(rows) for k in range(1, len(rows[j].cells))
                     if (m := _SHORT.fullmatch(rows[j].cells[k].text.strip())) and not texty(rows[j].cells[k - 1])}
            if len(cands) == 1:
                return cands.pop()
    return None


# "Fiskal imzo", "Fiskal imza", "Fiskal belgi", "FIskal beIgI", "Fiskal belg!" (OCR confuses I, l, 1, !)
SIGN_WORD = r"f[il1!|]?skal\s*(?:imz[oa0]|be[il1!|]g[il1!|]?)"
SIGN_12 = re.compile(r"(?<![^\W\d_])(?<!\d)\d{12}(?!\d)")     # nothing glued on the left: not "LG4202..."


def _fiscal(rows: list[Row]) -> FiscalInfo | None:
    text = " ".join(r.text for r in rows)
    module = re.search(r"\bFM\s*(?:ID|raqam[il1])?\s*[:№]?\s*([A-Z]{2}\d{10,14})", text, re.I)
    sign = re.search(r"(?:\bFB|\bFP|ФП|" + SIGN_WORD + r")\s*[:№]?\s*(\d{10,14})", text, re.I)
    sign = sign[1] if sign else _drifted_sign(rows)
    if not (module or sign):
        return None
    return FiscalInfo(fiscal_module=module[1] if module else None, fiscal_sign=sign)


def _drifted_sign(rows: list[Row]) -> str | None:
    """A 'Fiskal imzo' label with nothing after it: its value drifted to a later cell of the row
    ('Fiskal imzo | FM ID | <sign>') or to the row above or below (two-column blocks). Only one
    12-digit candidate there, never on an RRN row."""
    for i, row in enumerate(rows):
        c = next((c for c, cell in enumerate(row.cells) if re.search(SIGN_WORD, cell.text, re.I)), None)
        if c is None:
            continue
        m = SIGN_12.search(" ".join(x.text for x in row.cells[c:]))
        if m:
            return m[0]
        near = {m[0] for j in (i - 1, i + 1) if 0 <= j < len(rows) and not _has(rows[j].text, ("rrn",))
                for m in SIGN_12.finditer(rows[j].text)}
        if len(near) == 1:
            return near.pop()
    return None


# Legal-entity forms. A SUFFIX ends the legal name, so the text after it (registration number,
# branch) is cut: "THE TOAST F&B SDN BHD (965752-T)" -> "THE TOAST F&B SDN BHD". A PREFIX form
# ("OOO ...", "MCHJ ...") keeps the whole cell. Regexes, not _has(): "Sdn.Bhd", "S/B(587969-U)".
LEGAL_SUFFIX = re.compile(r"(?<![^\W\d_])(?:sdn\.?\s*bhd|s\s*/\s*b|sb(?=\s*\(\s*\d)|berhad|bhd|ltd|limited|llc|"
                          r"l\.l\.c\.|inc|corp(?:oration)?|plc|llp|pte|m\.?\s*ch\.?\s*j\.?|mchj|xk|aj|chp)(?![^\W\d_])",
                          re.I)
LEGAL_PREFIX = re.compile(r"^\W*(?:ooo|ооо|ип|ip|yatt|xususiy|mchj|m\.?\s*ch\.?\s*j\.?|xk|aj|chp|"
                          r"пао|зао|оао|нао|ао|акционерное\s+общество|общество\s+с\s+ограниченной|"
                          r"индивидуальный\s+предприниматель|000(?=\s*[\"«„]))(?![^\W\d_])", re.I)
RU_ZEROS = re.compile(r"^(\W*)000(?=\s*[\"«„])")       # OCR reads Cyrillic "ООО" as zeros: 000 "ЛЕНТА"
# Spelled-out Russian legal forms and their abbreviations (only to tell a form printed alone, without
# a name; names are kept as printed, as the labels do).
RU_FORMS = ((re.compile(r"(?i)публичное\s+акционерное\s+общество"), "ПАО"),
            (re.compile(r"(?i)акционерное\s+общество"), "АО"),
            (re.compile(r"(?i)общество\s+с\s+ограниченной\s+ответственност\w*"), "ООО"),
            (re.compile(r"(?i)индивидуальный\s+предприниматель"), "ИП"))
# Legal entities printed on a receipt that are not the seller: the bank of a card slip, the fiscal
# data operator ("ИНН ОФД", "ООО \"Ярус\" (\"ОФД-Я\")").
NOT_SELLER = re.compile(r"(?i)(?<![^\W\d_])(?:офд|банк|сбербанк|сеербанк|втб|тинькофф|альфа-банк)(?![^\W\d_])")


def _ru_abbrev(name: str) -> str:
    for form, short in RU_FORMS:
        name = form.sub(short, name)
    return re.sub(r"\s{2,}", " ", name).strip()
OWNED_BY = re.compile(r"(?:owned|operated|managed)\s+by|a\s+(?:member|subsidiary)\s+of", re.I)


def _legal_name(text: str) -> str | None:
    t = RU_ZEROS.sub(r"\1ООО", text.strip())
    if NOT_SELLER.search(t):
        return None
    if LEGAL_PREFIX.search(t):
        return t
    m = LEGAL_SUFFIX.search(t)
    if m and sum(ch.isalpha() for ch in t[:m.start()]) >= 2:     # never at cell start ("S/B HEAVY DUTY ...")
        return t[:m.end()].rstrip(" ,;:-")
    return None


# A name wrapped onto two rows: "LIAN CHI PU TIAN VEGETARIAN / RESTAURANT SDN BHD" (only a generic
# business noun before the suffix) or "HOME MASTER HARDWARE & / ELECTRICAL" (ends in a connector).
GENERIC_NOUNS = ("restaurant", "trading", "enterprise", "enterprises", "hardware", "electrical", "services",
                 "marketing", "industries", "holdings", "pharmacy", "bakery", "store", "stores", "foods")
CONNECTOR_END = re.compile(r"(?:&|\+|\band|\bva|\bи)\s*$", re.I)


def _name_like(row: Row) -> bool:
    t = row.text
    return sum(ch.isalpha() for ch in t) >= 2 and sum(ch.isdigit() for ch in t) <= 2 \
        and not _has(t, HEADER_WORDS + TOTAL_WORDS) and not any(_legal_name(c.text) for c in row.cells)


def _join_wrapped(name: str, rows: list[Row], i: int, suffix_cut: bool) -> str:
    if CONNECTOR_END.search(name) and i + 1 < len(rows) and _name_like(rows[i + 1]):
        return f"{name} {rows[i + 1].text.strip()}"
    if suffix_cut and i > 0:
        m = LEGAL_SUFFIX.search(name)
        before = re.findall(r"[^\W\d_]+", name[:m.start()].lower()) if m else ["x", "x"]
        prev = rows[i - 1]
        if (not before or (len(before) == 1 and before[0] in GENERIC_NOUNS)) and _name_like(prev) \
                and prev.text.upper() == prev.text:
            return f"{prev.text.strip()} {name}"
    return name


def _legal(rows: list[Row]) -> str | None:
    for i, row in enumerate(rows[:8]):
        # per cell first; then the whole row, for a suffix split over cells ("SUBANG HEALTHCARE SDN | BHD")
        for text in [c.text for c in row.cells] + ([row.text] if len(row.cells) > 1 else []):
            name = _legal_name(text)
            if name:
                # a bare marker cell ("MCHJ | \"ABC\""): the name is in the other cells of the row,
                # or, for a form printed alone ("ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ"), on the next row
                if sum(ch.isalpha() for ch in LEGAL_PREFIX.sub("", _ru_abbrev(name))) < 3:
                    if len(row.cells) == 1 and i + 1 < len(rows) and _name_like(rows[i + 1]):
                        return f"{name} {rows[i + 1].text.strip()}"
                    return row.text.strip()
                return _join_wrapped(name, rows, i, suffix_cut=not LEGAL_PREFIX.search(name))
        # a row that is only a suffix ("Sdn Bhd") ends the name printed on the row above
        if i > 0 and (m := LEGAL_SUFFIX.fullmatch(row.text.strip().rstrip("."))) and _name_like(rows[i - 1]):
            return f"{rows[i - 1].text.strip()} {m.group()}"
    for i, row in enumerate(rows):                       # "Owned by / Dommal Food Services Sdn Bhd"
        m = OWNED_BY.search(row.text)
        if m:
            for text in [row.text[m.end():]] + [c.text for c in (rows[i + 1].cells if i + 1 < len(rows) else [])]:
                name = _legal_name(text)
                if name:
                    return name
    top = next((r.text.strip() for r in rows[:8] if _has(r.text, LEGAL_MARKERS)), None)
    if top:
        return top
    # Russian receipts often print the seller ("ООО \"...\"", "ИП ...") below the cash-register header,
    # past the first 8 rows: any cell that STARTS with a legal form, if it names something
    for row in rows[8:]:
        for c in row.cells:
            name = _legal_name(c.text)
            if name and LEGAL_PREFIX.search(name) and sum(ch.isalpha() for ch in LEGAL_PREFIX.sub("", name)) >= 3:
                return name
    return None


def _merchant(rows: list[Row]) -> tuple[str, str | None]:
    """(legal name, brand). Legal name = the top cell with a legal-entity form (MCHJ, OOO, SDN BHD,
    LTD...), cut after a suffix form; brand = the first name-like top row WITHOUT such a form.
    If no legal row exists, the brand stands in for the legal name (synthetic receipts print one name)."""
    legal = _legal(rows)
    brand = None
    for i, row in enumerate(rows[:8]):
        t = _strip_title(row.text)
        if sum(ch.isalpha() for ch in t) < 3 or _has(t, HEADER_WORDS + TOTAL_WORDS + LEGAL_MARKERS + BOILERPLATE) \
                or any(_legal_name(c.text) for c in row.cells) or NOT_SELLER.search(t):
            continue
        if len(row.cells) > 1 and all(sum(ch.isalpha() for ch in c.text) <= 4 for c in row.cells):
            continue                                       # OCR fragments of a logo: "Cele | R", "1 | Aosi"
        if not any(ch.isupper() for ch in t):              # photo background: "show as icons", "esc"
            continue
        if sum(ch.isdigit() for ch in t) >= 5 or re.search(r"\d[.,]\d{2}(?!\d)", t):   # IDs, amounts
            continue
        brand = _join_wrapped(t, rows, i, suffix_cut=False)
        break
    return legal or brand or "", brand


# Receipt boilerplate printed at the top of some receipts, never a shop name.
BOILERPLATE = ("thank*", "returnable", "visit*", "welcome", "shopping", "goods sold", "cashier", "please",
               "онлайн", "атол", "эвотор")      # "ОНЛАЙН-КАССА", "АТОЛ": the cash register, not the shop

# Document titles printed before (or instead of) the shop name: "CHEK-INVOYS, KFC Файз".
TITLE = re.compile(r"^\s*(?:chek[\s-]*invoys|xarid\s+cheki|kassa\s+cheki|savdo\s+cheki|(?:simplified\s+)?tax\s+invoice|"
                   r"invoice|receipt|cash\s+bill|товарный\s+чек|кассовый\s+чек)\s*(?:[,:;|-]\s*|$)", re.I)


def _strip_title(text: str) -> str:
    m = TITLE.match(text)
    return (text[m.end():] if m else text).strip()



_MASKED = re.compile(r"\d\s*[*xX•]{3,}\s*\d|\*\*")       # a masked card number, never an amount


def _paid(rows: list[Row]) -> dict[str, Decimal]:
    """Largest amount on a card-payment row and on a cash-payment row (0 if none)."""
    paid = {"card": Decimal(0), "cash": Decimal(0)}
    for row in rows:
        text = " ".join(c.text for c in row.cells if not _MASKED.search(c.text))   # "860012******3456": a card
        values = amounts_in(text)
        if not values or values[-1] <= 0 or _has(row.text, ("qaytim", "сдача", "change", "остаток")):
            continue
        if _has(row.text, CARD_WORDS):
            paid["card"] = max(paid["card"], values[-1])
        elif _has(row.text, CASH_WORDS):
            paid["cash"] = max(paid["cash"], values[-1])
    return paid


def _payment(rows: list[Row]) -> PaymentMethod | None:
    paid = _paid(rows)
    if not paid["card"] and not paid["cash"]:
        # "Karta turi | Shaxsiy karta" with the amount on another row: the words alone decide
        if any(_has(r.text, CARD_WORDS) and not _has(r.text, ("naqd",)) for r in rows):
            return PaymentMethod.CARD
    if paid["card"] and paid["cash"]:
        return PaymentMethod.MIXED
    if paid["card"]:
        return PaymentMethod.CARD
    if paid["cash"]:
        return PaymentMethod.CASH
    return None

# ------------------------------------------------------------------ items

# quantity (maybe "(10/30)" or "1,00"), optional unit word, x/×/х/*, unit price
QTY_PRICE = re.compile(r"(?P<qty>\(\d+/\d+\)|\d+(?:[.,]\d+)?)\s*(?:[^\W\d_]{1,6}\.?\s*)?[x×хX*]\s*[$€£]?\s*"
                       r"(?P<price>\d(?:[\d  .,]*\d)?)")


# "Narxi: 3'400.00*1Wt.=3'400.00" : unit price * quantity = line total (the reverse order)
PRICE_QTY_TOTAL = re.compile(r"(?P<price>\d[\d' \u00a0.,]*\d)\s*\*\s*(?P<qty>\d+(?:[.,]\d+)?)\s*[^\W\d_]*\.?\s*="
                             r"\s*(?P<total>\d[\d' \u00a0.,]*\d)")


# The same, over a whole row whose parts OCR split into cells: "ПИРОЖОК 1/80 | 79.00 | *2 =158.00".
# Plain numbers only (no inner spaces), so "1/80 79.00" does not become the price "80 79.00".
ROW_PRICE_QTY_TOTAL = re.compile(r"(?<![\d/.,])(?P<price>\d+(?:[.,]\d{1,2})?)\s*\*\s*(?P<qty>\d+(?:[.,]\d+)?)\s*"
                                 r"[^\W\d_]*\.?\s*=\s*(?P<total>\d+(?:[.,]\d{1,2})?)(?!\d)")
VAT_NOTE = re.compile(r"(?i)(?<![^\W\d_])(?:ндс|hac|nds|qqs)\s*\d{1,2}(?:[.,]\d+)?\s*%")   # "HAC 5%": OCR of "НДС 5%"
DOC_TITLE_WORDS = re.compile(r"(?i)(?:кассовый|товарный)\s+чек")
PRICE_LABEL = re.compile(r"(?i)\W*(?:narxi?|narx|цена|price|summa|сумма|стоимость)\W*")


def _inline_name(text: str) -> str:
    """Item name printed on the same line before "price*qty=total", or "" if that text is only a
    label ("Narxi:") or a VAT note ("НДС 5%"): then the name is on the row above."""
    t = DOC_TITLE_WORDS.sub(" ", VAT_NOTE.sub(" ", text))
    t = re.sub(r"\s{2,}", " ", t).strip(" .:;|-")
    if sum(ch.isalpha() for ch in t) < 3 or text.rstrip().endswith(":") or PRICE_LABEL.fullmatch(t):
        return ""
    return _clean_name(t)


def _qty(text: str) -> Decimal | None:
    try:
        if text.startswith("("):
            a, b = text.strip("()").split("/")
            return Decimal(a) / Decimal(b)
        return Decimal(text.replace(",", "."))            # quantities use a decimal mark, never thousands
    except (InvalidOperation, ValueError, ZeroDivisionError):
        return None


# Long noise words are matched FUZZILY: OCR turns "Ishlab chiqaruvchi" (manufacturer) into
# "Иsпlab chigarиvchi" or "1hiab сhидапивсhi", which exact matching misses.
FUZZY_NOISE = ("ishlab", "chiqaruvchi", "производитель", "shtrixkod")
NUMBERED = re.compile(r"^\s*\d{1,3}[.)]\s*\S")          # "1. Аллохол", "2.MUZ. VANIL"


def _fuzzy_noise(text: str) -> bool:
    from eval.text_metrics import substring_distance
    t = kw(text)
    return any(substring_distance(w, t) <= len(w) // 3 for w in FUZZY_NOISE)


def _is_name_text(text: str) -> bool:
    letters = sum(ch.isalpha() for ch in text)
    return letters >= 2 and not _has(text, NOISE_WORDS + HEADER_WORDS + TOTAL_WORDS) \
        and not QTY_PRICE.search(text) and not _fuzzy_noise(text)


def _is_name_row(row: Row) -> bool:
    return _is_name_text(row.text)


# Compact rows "[qty] name [unit | @unit] | total": "1 REAL GANACHE | 16,500", "2 | Serbu 1 | 40.000",
# "1 S-Ovaltine | 20,000 | 20,000", "Tea @28,000 | 56,000".
QTY_CELL = re.compile(r"^\s*(\d{1,3})\s*[xX×*]?\s*$")
LEAD_QTY = re.compile(r"^\s*(\d{1,3})\s*[xX×*]?\s+(?=[^\W\d_])")     # whitespace required: "7up" stays a name
AT_UNIT = re.compile(r"\s*@\s*(" + _NUMBER.pattern + r")\s*$")


def _compact_parts(cells: list[str], line_total: Decimal) -> tuple[str, Decimal | None, Decimal | None] | None:
    """(name, qty, unit price) of a compact row's cells left of its line total, or None if the
    numbers left in it are money (a summary or a misread row, not an item)."""
    cells = [c.strip() for c in cells if c.strip()]
    qty = unit = None
    if cells and QTY_CELL.match(cells[0]):
        qty, cells = Decimal(QTY_CELL.match(cells[0])[1]), cells[1:]
    if len(cells) > 1 and QTY_CELL.match(cells[-1]):                  # "Milk Shake Coklat | 1 | 16.000"
        qty, cells = qty or Decimal(QTY_CELL.match(cells[-1])[1]), cells[:-1]
    elif len(cells) > 1 and _NUMBER.fullmatch(cells[-1]):             # "S-Ovaltine | 20,000 | 20,000"
        unit, cells = parse_amount(cells[-1]), cells[:-1]
    name = " ".join(cells)
    if m := AT_UNIT.search(name):
        unit, name = unit or parse_amount(m[1]), name[:m.start()]
    if qty is None and (m := LEAD_QTY.match(name)):
        qty, name = Decimal(m[1]), name[m.end():]
    if name.rstrip().endswith(":"):                                  # labels: "PB1: | 1,818", "Subtotal: | 18,181"
        return None
    if any(v >= 1000 for v in amounts_in(name)) or re.search(r"\d[ ,.'’]\d{3}(?!\d)", name):
        return None                                                  # money left in the name
    if unit is not None and unit != line_total and \
            (qty is None or abs(qty * unit - line_total) > max(1, line_total / 100)):
        return None
    return name, qty, unit


def _find_name(rows: list[Row], i: int, used: set, window: int = 4) -> str:
    """Name for the item whose price is on row i: the nearest NUMBERED row above wins;
    otherwise the nearest plain name row."""
    candidates = [j for j in range(i - 1, max(-1, i - 1 - window), -1) if j not in used and _is_name_row(rows[j])]
    if not candidates:
        return ""
    j = next((j for j in candidates if NUMBERED.match(rows[j].text)), candidates[0])
    used.add(j)
    return _clean_name(max((x.text for x in rows[j].cells), key=lambda t: sum(ch.isalpha() for ch in t)))


def _clean_name(text: str) -> str:
    # "1. Аллохол" / "1.SUV" -> name; but keep "1.5L Water" (a digit after the dot = a number)
    return re.sub(r"^\s*\d{1,3}(?:[.)](?!\d)\s*|\s+)", "", text).strip()


def _items(rows: list[Row], total_row: int, total: Decimal | None = None) -> list[LineItem]:
    items, used, compact = [], set(), set()
    for i, row in enumerate(rows[:total_row]):
        for c, cell in enumerate(row.cells):
            if _MASKED.search(cell.text):                    # "<card> 48**2" is no "48 x 2"
                continue
            r = PRICE_QTY_TOTAL.search(cell.text)
            if r and parse_amount(r["total"]) is not None:
                # name: before the numbers in the same cell, else a name cell left of it on the same
                # row ("филе Курочка Ряба | HAC 5% | 255.00*1 ШТ. =255.00"), else a row above
                left = next((_clean_name(x.text) for x in reversed(row.cells[:c]) if _is_name_text(x.text)
                             and sum(ch.isalpha() for ch in x.text) >= 3 and not re.search(r"\d{6}", x.text)
                             and not x.text.rstrip().endswith(":") and not PRICE_LABEL.fullmatch(x.text)), "")
                name = _inline_name(cell.text[:r.start()]) or left or _find_name(rows, i, used, window=2)
                items.append(LineItem(name=name or "?", quantity=_qty(r["qty"]),
                                      unit_price=parse_amount(r["price"]), total_price=parse_amount(r["total"])))
                used.add(i)
                break
            m = QTY_PRICE.search(cell.text)
            if not m:
                continue
            qty, price = _qty(m["qty"]), parse_amount(m["price"])
            if price is None:
                continue
            # line total: "= 5 333.33" in this cell or the next one; else next cell; else "Narx" row
            line_total = None
            after = cell.text[m.end():]
            rest = [x.text for x in row.cells[c + 1:]]
            if "=" in after and amounts_in(after.split("=", 1)[1]):
                line_total = amounts_in(after.split("=", 1)[1])[0]
            elif rest and amounts_in(rest[0]):
                line_total = amounts_in(rest[0])[0]
            elif i + 1 < len(rows) and _has(rows[i + 1].left, ("narx", "summa", "сумма", "стоимость")):
                vals = amounts_in(rows[i + 1].text)
                line_total = vals[-1] if vals else None
            if line_total is None and qty is not None:
                line_total = (qty * price).quantize(Decimal("0.01"))
            # name: same cell's text before the match, unless it is only a unit ("dona 1,00 x ...");
            # else a numbered row just above ("1. Sirok ..."), else a name cell left of the match
            # ("Hydrolife suv 1,5 л | 1*6,000=6,000"), else the nearest unused name row above
            before = cell.text[:m.start()]
            unit_only = re.fullmatch(r"\s*[^\W\d_]{1,5}\.?\s*", before) is not None
            name = _clean_name(before) if sum(ch.isalpha() for ch in before) >= 3 and not unit_only else ""
            if not name:
                numbered = next((j for j in range(i - 1, max(-1, i - 3), -1)
                                 if j not in used and NUMBERED.match(rows[j].text) and _is_name_row(rows[j])), None)
                left = next((x.text for x in reversed(row.cells[:c]) if _is_name_text(x.text)), None)
                if numbered is not None:
                    used.add(numbered)
                    name = _clean_name(max((x.text for x in rows[numbered].cells),
                                           key=lambda t: sum(ch.isalpha() for ch in t)))
                elif left:
                    name = _clean_name(left)
                else:
                    name = _find_name(rows, i, used)
            if line_total is not None:
                items.append(LineItem(name=name or "?", quantity=qty, unit_price=price, total_price=line_total))
            used.add(i)
            break
        else:                                              # no cell held a whole item: try the row
            r = ROW_PRICE_QTY_TOTAL.search(row.text) if len(row.cells) > 1 and not _MASKED.search(row.text) else None
            if r and parse_amount(r["total"]) is not None:
                name = _inline_name(row.text[:r.start()]) or _find_name(rows, i, used, window=2)
                items.append(LineItem(name=name or "?", quantity=_qty(r["qty"]),
                                      unit_price=parse_amount(r["price"]), total_price=parse_amount(r["total"])))
                used.add(i)
    paid = _paid(rows)
    ceiling = max([total or Decimal(0), paid["cash"] + paid["card"]] +
                  [v for r in rows if any(_has(c.text, TOTAL_WORDS) for c in r.cells) for v in amounts_in(r.text)])
    # two-line items: a one-cell name row, then a numbers-only row "[qty] [unit] total"
    printed = Counter(v for r in rows for v in set(amounts_in(r.text)))
    for i in range(1, total_row):
        if i in used or i - 1 in used:
            continue
        t = CURRENCY.sub(" ", rows[i].text)
        vals = amounts_in(t)
        if not _NUM_ROW.match(t) or _DATE_LIKE.search(t) or not vals or vals[-1] <= 0:
            continue
        above = rows[i - 1]
        if len(above.cells) > 1 or not _is_name_row(above) or above.text.rstrip().endswith(":"):
            continue
        qty, unit = (vals[0], vals[-2]) if len(vals) >= 3 else (None, vals[0] if len(vals) == 2 else None)
        if unit is not None and abs((qty or 1) * unit - vals[-1]) > max(1, vals[-1] / 100):
            continue                                       # "2 | 12.000 | 24.000" must multiply out
        if ceiling and vals[-1] > ceiling and printed[vals[-1]] < 2:
            continue
        items.append(LineItem(name=_clean_name(above.text), quantity=qty, unit_price=unit, total_price=vals[-1]))
        used |= {i - 1, i}
    # compact style "Sut 1L ........ 13 500" (no quantity line). An item can't cost more than the
    # receipt; the ceiling also takes the tendered amount and every total-row amount, so a
    # misread total ("TOTAL | 60.00") does not veto the real items.
    for i, row in enumerate(rows[:total_row]):
        if i in used or len(row.cells) < 2:
            continue
        if row.cells[-1].text.strip().startswith("+"):          # "+8800.00": combo surcharge, not an item
            continue
        if not _money_cell(row.cells[-1].text):
            continue
        vals = amounts_in(row.cells[-1].text)
        # a 0 price is an item only as a printed zero ("- Sedang | 0", toppings, free bags)
        zero_ok = bool(re.fullmatch(r"\s*0(?:[.,]0{1,2})?\s*", row.cells[-1].text))
        if len(vals) != 1 or (vals[0] <= 0 and not zero_ok) or vals[0] < 0 or (ceiling and vals[0] > ceiling):
            continue
        parts = _compact_parts([c.text for c in row.cells[:-1]], vals[0])
        if parts is None or not _is_name_text(parts[0]) or re.search(r"\d{6}", parts[0]):
            continue
        name, qty, unit = parts
        items.append(LineItem(name=_clean_name(name), quantity=qty, unit_price=unit, total_price=vals[0]))
        compact.add(len(items) - 1)
    # A compact "item" that just repeats the total ("Naqdsiz | 60 000.00", "TO'LOV UCHUN: | 29 980,00")
    # next to real item lines is a payment or summary row.
    if total and any(i not in compact and it.total_price > 0 for i, it in enumerate(items)):
        items = [it for i, it in enumerate(items)
                 if i not in compact or abs(it.total_price - total) > total * Decimal("0.005")]
    return items


_NUM_ROW = re.compile(r"^[\d\s.,'’@xX×*=-]+$")
_DATE_LIKE = re.compile(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}:\d{2}")
CURRENCY = re.compile(r"(?i)(?<![^\W\d_])(?:rp|rm|idr|uzs|usd|so['’`]?m|s0['’`]?m|сум|руб)(?![^\W\d_])\.?|[$€£=]")


def _money_cell(text: str) -> bool:
    """A clean price cell: one amount, maybe a currency or a 1-2 letter tax code ("9.00 SR"); not
    an address ("130-uy"), a code ("AIP:0060", "0006") or a discount ("-7,800")."""
    t = re.sub(r"\s[A-Z]{1,2}$", "", CURRENCY.sub(" ", text).strip())
    return (not re.search(r"[^\W\d_]", t) and len(amounts_in(t)) == 1 and not t.startswith("-")
            and not any(re.match(r"0\d", tok) for tok in _NUMBER.findall(t)))


# The item region ends at the first total or subtotal CELL after the first item line (so a card
# slip printed above the items cannot end it, and "PB1 | 1,500" below a Subtotal is no item).
ITEM_END_WORDS = TOTAL_WORDS + SUBTOTAL_WORDS + ("tolov uchun",)      # SUBTTL / Sub Ttl: POS abbreviations


def _item_end(rows: list[Row]) -> int:
    def item_line(text: str) -> bool:
        return "**" not in text and bool(PRICE_QTY_TOTAL.search(text) or QTY_PRICE.search(text))
    first = next((i for i, r in enumerate(rows) if any(item_line(c.text) for c in r.cells)), 0)
    return next((i for i in range(first, len(rows))
                 if any(_has(c.text, ITEM_END_WORDS) and not _has(c.text, NOT_TOTAL) for c in rows[i].cells)),
                len(rows))

# ------------------------------------------------------------------ main


def extract(lines, currency: Currency | None = None) -> Receipt:
    rows = group_rows(lines)
    token = _STYLE.set(_amount_style(rows))
    try:
        return _extract(rows, currency)
    finally:
        _STYLE.reset(token)


def _extract(rows: list[Row], currency: Currency | None) -> Receipt:
    total = _total(rows)
    total_row = next((i for i, r in enumerate(rows) if _has(r.text, TOTAL_WORDS) and not _has(r.text, NOT_TOTAL)),
                     len(rows))
    date, time_ = _date_time(rows)
    merchant = _merchant(rows)
    return Receipt(
        merchant_name=merchant[0],
        merchant_brand=merchant[1],
        merchant_tax_id=_tax_id(rows),
        receipt_number=_receipt_number(rows),
        date=date,
        time=time_,
        items=_items(rows, _item_end(rows), total),
        tax=_vat(rows, total_row, total),
        total=total if total is not None else Decimal(0),   # schema requires a total; 0 = "not found"
        currency=currency,
        payment_method=_payment(rows),
        fiscal=_fiscal(rows),
    )
