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

    if doc.subtotal is not None and tax is not None:
        if abs(doc.subtotal + tax - doc.total) > TOLERANCE * max(doc.total, Decimal("1")):
            # Many receipts show tax that is already included in the total, so check that too.
            if abs(doc.subtotal - doc.total) > TOLERANCE * max(doc.total, Decimal("1")):
                warnings.append(f"subtotal {doc.subtotal} + tax {tax} != total {doc.total}")

    if isinstance(doc, Invoice):
        for role, party in (("seller", doc.seller), ("buyer", doc.buyer)):
            if party.tax_id and not _valid_tax_id(party.tax_id):
                warnings.append(f"{role}.tax_id '{party.tax_id}' is not 9 (UZ) or 10 (KR) digits")

    return warnings


def _valid_tax_id(tax_id: str) -> bool:
    digits = tax_id.replace("-", "").replace(" ", "")
    return digits.isdigit() and len(digits) in (9, 10)
