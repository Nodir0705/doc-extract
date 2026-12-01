"""Loader for real Uzbek fiscal receipts (Adilov001/receipt-ocr).

Converts their ground-truth JSON into our Receipt schema, so every dataset
looks the same to the engines and the evaluator.

NOTE: the source repo has no license -> private evaluation only, do not redistribute.
"""

import csv
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

from loaders.common import Sample

from schemas.documents import Currency, FiscalInfo, LineItem, PaymentMethod, Receipt

ROOT = Path("data/external/uzbek")


def _dec(x) -> Decimal | None:
    # Decimal(str(x)), NOT Decimal(x): Decimal(0.1) = 0.1000000000000000055511151231257827...
    return None if x is None else Decimal(str(x))


def to_receipt(gt: dict) -> Receipt:
    when = dt.datetime.fromisoformat(gt["datetime"]) if gt.get("datetime") else None
    payment = gt.get("payment")
    qr = gt.get("qr") or {}
    return Receipt(
        merchant_name=gt.get("seller_name") or "",
        merchant_tax_id=gt.get("seller_tin"),
        merchant_address=gt.get("address"),
        receipt_number=gt.get("receipt_number"),
        date=when.date() if when else None,
        time=when.time() if when else None,
        items=[LineItem(name=i["name"], quantity=_dec(i.get("quantity")), unit_price=_dec(i.get("price")),
                        total_price=_dec(i["total"])) for i in gt.get("items") or []],
        tax=_dec(gt.get("vat")),
        total=_dec(gt["total"]),
        currency=Currency.UZS,
        payment_method=PaymentMethod(payment) if payment in {"cash", "card", "mixed"} else None,
        fiscal=FiscalInfo(fiscal_module=gt.get("fiscal_module"), fiscal_sign=gt.get("fiscal_sign"),
                          qr_url=qr.get("raw")),
    )


def load(root: Path = ROOT) -> list[Sample]:
    split_of: dict[str, str] = {}
    for split, members in json.loads((root / "split.json").read_text()).items():
        for m in members:                       # members are seller names (or receipt ids for holdout)
            split_of[m] = split

    samples = []
    with open(root / "meta.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            gt_path = root / "gt" / f"{row['receipt_id']}.json"
            if not gt_path.exists():
                continue                        # photo without verified ground truth
            samples.append(Sample(
                image=root / "images" / row["image"],
                receipt_id=row["receipt_id"],
                # receipt id FIRST: the author's holdout lists receipts (h01..h14) whose sellers
                # also appear in dev; looking up the seller first would file them under dev.
                split=split_of.get(row["receipt_id"]) or split_of.get(row["seller"]) or "unassigned",
                lang=row["lang"],
                source="uzbek",
                conditions=[c for c in row["conditions"].split(";") if c],
                label=to_receipt(json.loads(gt_path.read_text())),
            ))
    return samples


if __name__ == "__main__":
    from collections import Counter

    from schemas.checks import check_document

    s = load()
    print(f"{len(s)} photos, {len({x.receipt_id for x in s})} receipts")
    print("splits:", Counter(x.split for x in s))
    print("langs: ", Counter(x.lang for x in s))
    print("conditions:", Counter(c for x in s for c in x.conditions).most_common(8))
    bad = [(x.receipt_id, w) for x in {x.receipt_id: x for x in s}.values() for w in check_document(x.label)]
    print(f"labels with business-check warnings: {len(bad)}")
    for rid, w in bad[:8]:
        print("  ", rid, w)
