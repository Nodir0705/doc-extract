"""Field-level comparison of a predicted Receipt with the label.

Each field is scored only when the label HAS it (a receipt without a printed tax ID can't be
"wrong" about it). Money and dates must match exactly; names are compared fuzzily because a
one-letter OCR slip in "Аллохол таб №50" still identifies the item.
"""

from decimal import Decimal

from eval.text_metrics import _squash, levenshtein
from schemas.documents import Receipt
from schemas.normalize import digits_only

NAME_TOLERANCE = 0.3        # up to 30% of characters may differ


def _key(s: str) -> str:
    return _squash(s or "").lower()


def name_close(a: str, b: str) -> bool:
    a, b = _key(a), _key(b)
    return bool(a and b) and levenshtein(a, b) / max(len(a), len(b)) <= NAME_TOLERANCE


def compare(pred: Receipt, gold: Receipt) -> dict[str, float]:
    r: dict[str, float] = {"total": float(pred.total == gold.total)}
    if gold.date:
        r["date"] = float(pred.date == gold.date)
    if gold.merchant_tax_id:
        r["tax_id"] = float(pred.merchant_tax_id == digits_only(gold.merchant_tax_id))
    if gold.receipt_number:
        r["receipt_number"] = float((pred.receipt_number or "").lstrip("0") == gold.receipt_number.lstrip("0"))
    if gold.fiscal and gold.fiscal.fiscal_sign:
        r["fiscal_sign"] = float(bool(pred.fiscal) and pred.fiscal.fiscal_sign == gold.fiscal.fiscal_sign)
    if gold.tax is not None:
        r["vat"] = float((pred.tax or Decimal(0)) == gold.tax)
    if gold.payment_method:
        r["payment"] = float(pred.payment_method == gold.payment_method)
    if gold.merchant_name:
        r["merchant_name"] = float(name_close(pred.merchant_name, gold.merchant_name))
    if gold.items:
        # one-to-one matching: same line total AND a close name
        free = list(pred.items)
        hits = amount_hits = 0
        for g in gold.items:
            if any(p.total_price == g.total_price for p in pred.items):
                amount_hits += 1
            for p in free:
                if p.total_price == g.total_price and name_close(p.name, g.name):
                    free.remove(p)
                    hits += 1
                    break
        recall = hits / len(gold.items)
        precision = hits / len(pred.items) if pred.items else 0.0
        r["items_recall"] = recall
        r["items_precision"] = precision
        r["items_f1"] = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        r["item_amounts_found"] = amount_hits / len(gold.items)
    return r
