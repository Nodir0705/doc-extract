"""Loader for CORD v2 (naver-clova-ix/cord-v2, CC-BY-4.0): Indonesian restaurant/shop receipts.

CORD stores each receipt as a parquet row: image bytes + a JSON string "ground_truth".
Its labels use CORD's own names (menu.nm, menu.cnt, total.total_price ...) and printed
strings like "50.000", so we map names and parse amounts into our Receipt schema.
"""

import glob
import io
import json
from pathlib import Path

from loaders.common import Sample
from schemas.documents import Currency, LineItem, Receipt
from schemas.normalize import parse_amount

ROOT = Path("data/external/cord")


def _as_list(x) -> list:
    # CORD quirk: a receipt with ONE menu item stores a dict, with several items a list.
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def _amount(x):
    # CORD quirk #2: a field printed twice on the receipt is stored as a list -> take the last one.
    if isinstance(x, list):
        x = x[-1] if x else None
    return parse_amount(x)


def _text(x) -> str:
    return " ".join(x) if isinstance(x, list) else (x or "")


def to_receipt(parse: dict) -> Receipt | None:
    total = _amount((parse.get("total") or {}).get("total_price"))
    if total is None:
        return None                              # no total -> can't be a valid Receipt
    items = []
    for m in _as_list(parse.get("menu")):
        price, name = _amount(m.get("price")), _text(m.get("nm"))
        if not name or price is None:
            continue
        items.append(LineItem(name=name, quantity=_amount(m.get("cnt")),
                              unit_price=_amount(m.get("unitprice")), total_price=price))
        # Sub-items (toppings, add-ons) are separate printed lines with their own price.
        for sub in _as_list(m.get("sub")):
            sub_price, sub_name = _amount(sub.get("price")), _text(sub.get("nm"))
            if sub_name and sub_price is not None:
                items.append(LineItem(name=sub_name, quantity=_amount(sub.get("cnt")), total_price=sub_price))
    sub = parse.get("sub_total") or {}
    return Receipt(
        merchant_name="",                        # CORD does not label the store name
        items=items,
        subtotal=_amount(sub.get("subtotal_price")),
        tax=_amount(sub.get("tax_price")),
        service_charge=_amount(sub.get("service_price")),
        discount=abs(d) if (d := _amount(sub.get("discount_price"))) is not None else None,
        total=total,
        currency=Currency.IDR,
    )


def load(split: str = "test", root: Path = ROOT) -> list[Sample]:
    import pyarrow.parquet as pq
    from PIL import Image

    img_dir = root / "images" / split
    img_dir.mkdir(parents=True, exist_ok=True)
    samples = []
    for path in sorted(glob.glob(str(root / "data" / f"{split}-*.parquet"))):
        table = pq.read_table(path).to_pylist()
        for i, row in enumerate(table):
            gt = json.loads(row["ground_truth"])
            label = to_receipt(gt["gt_parse"])
            if label is None:
                continue
            img_path = img_dir / f"{i:04d}.jpg"
            if not img_path.exists():            # images are stored inside parquet; save once to disk
                Image.open(io.BytesIO(row["image"]["bytes"])).convert("RGB").save(img_path, quality=95)
            samples.append(Sample(image=img_path, receipt_id=f"cord_{split}_{i:04d}", split=split,
                                  lang="id/en", source="cord", label=label))
    return samples


if __name__ == "__main__":
    from schemas.checks import check_document

    s = load()
    print(f"{len(s)} CORD {s[0].split if s else ''} receipts")
    warn = [(x.receipt_id, w) for x in s for w in check_document(x.label)]
    print(f"business-check warnings: {len(warn)} in {len({r for r, _ in warn})} receipts")
    for rid, w in warn[:6]:
        print("  ", rid, w)
