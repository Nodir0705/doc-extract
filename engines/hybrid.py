"""Rules + VLM: one Receipt from two readings, using evidence printed on the receipt.

    combine(rules_receipt, vlm_receipt, ocr_lines, rules_module) -> Receipt

- Fields the rules did not find are taken from the VLM (as engines.vlm.fill_missing).
- When both found a TOTAL and they differ, each candidate is scored by what the OCR rows
  support: tendered - change equals it, it is printed on the receipt, the item list of either
  reading adds up to it. The better-supported total wins; a tie keeps TIE_WINNER.
- Items: the list whose sum matches the chosen total, else the rules' list.

`rules_module` is the extract_rules module whose helpers produce the evidence. For sealed sets
pass the FROZEN module (eval.run_vlm._rules_module(ref)), never the round in progress.
Settings marked "chosen on dev" were picked on Uzbek dev, CORD validation and SROIE dev only.
"""

from decimal import Decimal

from engines.vlm import fill_missing
from schemas.documents import Receipt

TIE_WINNER = "rules"          # chosen on dev
ITEMS_PREFER = "rules"        # chosen on dev: "rules" = the rules' list unless only the VLM's adds up;
                              # "vlm" = the VLM's list whenever it adds up to the total


def _items_sum(r: Receipt) -> Decimal | None:
    return sum((i.total_price for i in r.items), Decimal(0)) if r.items else None


def _close(a: Decimal | None, b: Decimal | None) -> bool:
    return a is not None and b is not None and b > 0 and abs(a - b) <= b * Decimal("0.01")


def total_evidence(t: Decimal, rows, rm, receipts: tuple[Receipt, ...]) -> int:
    """How strongly the printed receipt supports total t (0-4)."""
    score = 0
    paid_back = rm._tendered_minus_change(rows)
    if paid_back is not None and paid_back == t:
        score += 2                                     # tendered - change: the strongest check
    if any(t in rm.amounts_in(r.text) for r in rows):
        score += 1                                     # printed somewhere (a VLM may invent digits)
    if any(_close(_items_sum(r), t) for r in receipts):
        score += 1                                     # an item list adds up to it
    return score


def combine(rules: Receipt, vlm: Receipt, lines, rm) -> Receipt:
    rows = rm.group_rows(lines)
    out = fill_missing(rules, vlm)
    if rules.total and vlm.total and rules.total != vlm.total:
        er = total_evidence(rules.total, rows, rm, (rules, vlm))
        ev = total_evidence(vlm.total, rows, rm, (rules, vlm))
        if ev > er or (ev == er and TIE_WINNER == "vlm"):
            out.total = vlm.total
    vlm_adds_up = _close(_items_sum(vlm), out.total)
    if vlm_adds_up and (ITEMS_PREFER == "vlm" or not _close(_items_sum(out), out.total)):
        out.items = vlm.items
    return out
