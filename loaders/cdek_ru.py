"""Loader for cdek-ocr/receipt-ocr-ru (Hugging Face, MIT licence): real photos of Russian receipts.

Labels are human + machine-assisted: seller (legal name), INN, date, total, and items (name,
quantity, price, sum). No receipt number, fiscal sign, VAT or payment labels, so those fields are
not scored on this set. "не распознано" ("not recognised") and empty strings mean "no label".

Images are stored inside the parquet files; load() saves them once to images/<split>/.
Splits used here: val (149) = Russian DEV, test (151) = SEALED test. The author's train split is not
downloaded. Seller names include private persons (ИП = individual entrepreneur): never copy values
from this set into code, tests or commit messages.
"""

import datetime as dt
import io
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from loaders.common import Sample
from schemas.documents import Currency, LineItem, Receipt

ROOT = Path("data/external/cdek-ocr-ru")
FILES = {"val": "data/val-00000-of-00001.parquet", "test": "data/test-00000-of-00001.parquet"}
NO_LABEL = {"", "не распознано", "нет", "-", "none", "null"}


def _text(s) -> str | None:
    s = (s or "").strip()
    return None if s.lower() in NO_LABEL else s


def _date(s) -> dt.date | None:
    """'20.10.25 12:55', '09/03/14', '25.10.2025' -> date (day first, 2-digit years are 20yy)."""
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", _text(s) or "")
    if not m:
        return None
    d, mo, y = (int(x) for x in m.groups())
    try:
        return dt.date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None


def _money(s) -> Decimal | None:
    s = (_text(s) or "").replace(" ", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def to_receipt(row: dict) -> Receipt | None:
    total = _money(row.get("total_text"))
    if total is None:
        return None                              # nothing to score the main field against
    items = []
    for name, qty, price, amount in zip(row.get("item_texts") or [], row.get("item_quantities") or [],
                                        row.get("item_prices") or [], row.get("item_sums") or []):
        amount = _money(amount)
        if _text(name) and amount is not None:
            items.append(LineItem(name=name.strip(), quantity=_money(qty), unit_price=_money(price),
                                  total_price=amount))
    inn = re.sub(r"\D", "", _text(row.get("inn_text")) or "")
    return Receipt(
        merchant_name=_text(row.get("seller_text")) or "",
        merchant_tax_id=inn if len(inn) in (10, 12) else None,
        date=_date(row.get("date_text")),
        items=items,
        total=total,
        currency=Currency.RUB,
    )


def load(split: str = "test", root: Path = ROOT) -> list[Sample]:
    import pyarrow.parquet as pq
    from PIL import Image

    img_dir = root / "images" / split
    img_dir.mkdir(parents=True, exist_ok=True)
    samples = []
    for row in pq.read_table(root / FILES[split]).to_pylist():
        label = to_receipt(row)
        if label is None or not row.get("file_name"):
            continue
        img_path = img_dir / Path(row["file_name"]).with_suffix(".jpg").name
        if not img_path.exists():                # images are stored inside parquet; save once to disk
            Image.open(io.BytesIO(row["image"]["bytes"])).convert("RGB").save(img_path, quality=95)
        samples.append(Sample(image=img_path, receipt_id=f"cdek_{split}_{row['image_id']}", split=split,
                              lang="ru", source="cdek-ocr-ru", label=label))
    return samples


if __name__ == "__main__":
    s = load("val")
    print(f"{len(s)} cdek val receipts; with date {sum(bool(x.label.date) for x in s)}, "
          f"INN {sum(bool(x.label.merchant_tax_id) for x in s)}, seller {sum(bool(x.label.merchant_name) for x in s)}, "
          f"items {sum(bool(x.label.items) for x in s)}")
