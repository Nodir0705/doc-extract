"""Rules + VLM: one Receipt from two readings, using evidence printed on the receipt.

    combine(rules_receipt, vlm_receipt, ocr_lines, rules_module) -> Receipt

- Fields the rules did not find are taken from the VLM (as engines.vlm.fill_missing).
- When both found a TOTAL and they differ, each candidate is scored by what the OCR rows
  support: tendered - change equals it, it is printed on the receipt (once more if printed on
  two rows: the total is usually repeated on the payment line), the item list of either reading
  adds up to it. The better-supported total wins; a tie keeps TIE_WINNER.
- Totals within 1% of each other are a rounding question ("7.40" payable vs "7.42" incl. GST):
  the rules keep theirs, because they follow each layout's rounding convention.
- Items: the list whose sum matches the chosen total; if neither matches, the list whose sum
  misses it by less; else the rules' list.

`rules_module` is the extract_rules module whose helpers produce the evidence. For sealed sets
pass the FROZEN module (eval.run_vlm._rules_module(ref)), never the round in progress.
Settings marked "chosen on dev" were picked on Uzbek dev, CORD validation and SROIE dev only.
"""

from decimal import Decimal

from engines.vlm import fill_missing
from schemas.documents import Receipt

TIE_WINNER = "rules"          # chosen on dev (round 4 again: ties -> VLM cost SROIE dev 2 receipts)
ROUNDING = Decimal("0.01")    # chosen on dev (round 4)
ITEMS_PREFER = "rules"        # chosen on dev: "rules" = the rules' list unless only the VLM's adds up;
                              # "vlm" = the VLM's list whenever it adds up to the total


def _items_sum(r: Receipt) -> Decimal | None:
    return sum((i.total_price for i in r.items), Decimal(0)) if r.items else None


def _close(a: Decimal | None, b: Decimal | None) -> bool:
    return a is not None and b is not None and b > 0 and abs(a - b) <= b * Decimal("0.01")


def total_evidence(t: Decimal, rows, rm, receipts: tuple[Receipt, ...]) -> int:
    """How strongly the printed receipt supports total t (0-5)."""
    score = 0
    paid_back = rm._tendered_minus_change(rows)
    if paid_back is not None and paid_back == t:
        score += 2                                     # tendered - change: the strongest check
    printed = sum(1 for r in rows if t in rm.amounts_in(r.text))
    if printed:
        score += 1                                     # printed somewhere (a VLM may invent digits)
    if printed >= 2:
        score += 1                                     # repeated: "ИТОГ =419.00" + "БЕЗНАЛИЧНЫМИ =419.00"
    if any(_close(_items_sum(r), t) for r in receipts):
        score += 1                                     # an item list adds up to it
    return score


def combine(rules: Receipt, vlm: Receipt, lines, rm, third: Receipt | None = None) -> Receipt:
    """`third` (optional): a third reading, e.g. PaddleOCR-VL text + rules. It only breaks a tie of
    evidence between the rules and the VLM total, by agreeing with the VLM."""
    rows = rm.group_rows(lines)
    out = fill_missing(rules, vlm)
    if rules.total and vlm.total and rules.total != vlm.total and \
            abs(rules.total - vlm.total) > rules.total * ROUNDING:
        er = total_evidence(rules.total, rows, rm, (rules, vlm))
        ev = total_evidence(vlm.total, rows, rm, (rules, vlm))
        if ev > er or (ev == er and TIE_WINNER == "vlm"):
            out.total = vlm.total
        elif ev == er and third is not None and third.total == vlm.total:
            out.total = vlm.total                      # 2 of 3 readings (round 4, chosen on dev)
    vlm_adds_up = _close(_items_sum(vlm), out.total)
    rules_add_up = _close(_items_sum(out), out.total)
    if vlm_adds_up and (ITEMS_PREFER == "vlm" or not rules_add_up):
        out.items = vlm.items
    elif not vlm_adds_up and not rules_add_up and out.total and vlm.items and out.items:
        # neither list adds up (round 4, chosen on dev): the one that misses the total by less
        if abs(_items_sum(vlm) - out.total) < abs(_items_sum(out) - out.total):
            out.items = vlm.items
    return out


def confidence(rules: Receipt, vlm: Receipt, out: Receipt, lines, rm, qr=None) -> dict[str, bool]:
    """Per-field confidence of the combined receipt `out` (True = high), for review routing as
    commercial receipt APIs do. A field is high when two independent readings agree or the receipt
    proves it:
    - the QR code gave it (exact), or rules and VLM agree;
    - total: also when the printed evidence is strong (>= 3: e.g. printed twice and the items add up);
    - date: day and month suffice (Xiaomi-OCR-0 rewrites "17.10.25" with a wrong year); neither
      reading finding a date (restaurant bills) leaves nothing to check;
    - tax ID: also a Russian INN with correct check digits.
    Chosen on dev (round 4): high totals were right 98.5-100% of the time on all four dev sets."""
    from eval.field_metrics import name_close
    rows = rm.group_rows(lines)
    fs = lambda r: r.fiscal.fiscal_sign if r.fiscal else None             # noqa: E731
    tid = out.merchant_tax_id
    return {
        "total": bool(rules.total and rules.total == vlm.total)
                 or total_evidence(out.total, rows, rm, (rules, vlm)) >= 3,
        "date": bool(qr and qr.when) or (rules.date is None and vlm.date is None)       # no date printed
                or (rules.date is not None and vlm.date is not None
                    and (rules.date.month, rules.date.day) == (vlm.date.month, vlm.date.day)),
        "receipt_number": bool(qr and qr.receipt_number)
                          or bool(rules.receipt_number and rules.receipt_number == vlm.receipt_number),
        "fiscal_sign": bool(qr and qr.fiscal_sign) or bool(fs(rules) and fs(rules) == fs(vlm)),
        "tax_id": bool(tid) and (tid == rules.merchant_tax_id == vlm.merchant_tax_id
                                 or (len(tid) in (10, 12) and rm._ru_inn(tid))),
        "merchant_name": bool(rules.merchant_name) and name_close(rules.merchant_name, vlm.merchant_name),
    }


def needs_review(conf: dict[str, bool]) -> bool:
    """A receipt goes to a person unless its total AND date are high-confidence."""
    return not (conf["total"] and conf["date"])
