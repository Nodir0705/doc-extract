"""Business-rule checks.

These are kept separate from the Pydantic schemas on purpose:
- Schema validation answers "is this the right SHAPE?" (types, required fields).
  If it fails, the output is unusable -> raise an error.
- Business checks answer "do the numbers make sense?" (items add up to total).
  If one fails, the output may still be useful -> return a warning, flag for review.
"""

from decimal import Decimal

from .documents import Invoice, LineItem, Receipt

# Printed receipts round prices, so allow a small difference.
TOLERANCE = Decimal("0.01")


def _items_sum(items: list[LineItem]) -> Decimal:
    return sum((item.total_price for item in items), Decimal("0"))


def check_document(doc: Receipt | Invoice) -> list[str]:
    """Return a list of human-readable warnings (empty list = all checks passed)."""
    warnings: list[str] = []

    for i, item in enumerate(doc.items):
        if item.quantity is not None and item.unit_price is not None:
            expected = item.quantity * item.unit_price
            if abs(expected - item.total_price) > TOLERANCE * max(expected, Decimal("1")):
                warnings.append(
                    f"item[{i}] '{item.name}': quantity x unit_price = {expected}, "
                    f"but total_price = {item.total_price}"
                )

    tax = doc.tax if isinstance(doc, Receipt) else doc.vat_amount
    if doc.items:
        items_total = _items_sum(doc.items)
        # Items may sum to the subtotal (tax added after) or to the total (tax included).
        candidates = [doc.total]
        if doc.subtotal is not None:
            candidates.append(doc.subtotal)
        if not any(abs(items_total - c) <= TOLERANCE * max(c, Decimal("1")) for c in candidates):
            warnings.append(f"items sum to {items_total}, which matches neither subtotal nor total")

    if doc.subtotal is not None:
        extra = Decimal("0")
        if isinstance(doc, Receipt):
            extra = (doc.service_charge or 0) - (doc.discount or 0)
        tol = TOLERANCE * max(doc.total, Decimal("1"))
        tax_added = doc.subtotal + (tax or 0) + extra      # tax printed on top of subtotal
        tax_included = doc.subtotal + extra                # tax already inside the prices
        if abs(tax_added - doc.total) > tol and abs(tax_included - doc.total) > tol:
            warnings.append(f"subtotal {doc.subtotal} + tax {tax} + service/discount {extra} "
                            f"!= total {doc.total}")

    if isinstance(doc, Invoice):
        tax_ids = {"seller.tax_id": doc.seller.tax_id, "buyer.tax_id": doc.buyer.tax_id}
    else:
        tax_ids = {"merchant_tax_id": doc.merchant_tax_id}
    for field_name, tax_id in tax_ids.items():
        if tax_id and not _valid_tax_id(tax_id):
            warnings.append(f"{field_name} '{tax_id}' is not 9/14 (UZ STIR/PINFL) or 10 (KR) digits")

    return warnings


def _valid_tax_id(tax_id: str) -> bool:
    digits = tax_id.replace("-", "").replace(" ", "")
    return digits.isdigit() and len(digits) in (9, 10, 14)
