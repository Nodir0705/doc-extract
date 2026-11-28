"""Loader for SROIE (ICDAR 2019, Voxel51/scanned_receipts on Hugging Face, CC-BY-4.0).

Scanned Malaysian receipts in English. Labels are only 4 fields: company, address, date, total
(no line items) - so on SROIE we can evaluate only those fields.
"""

import json
from pathlib import Path

from loaders.common import Sample
from schemas.documents import Currency, Receipt
from schemas.normalize import parse_amount, parse_date

ROOT = Path("data/external/sroie")


def load(root: Path = ROOT) -> tuple[list[Sample], list[tuple[str, str]]]:
    """Return (samples, skipped) - skipped = (file, reason) for labels we could not convert."""
    samples, skipped = [], []
    for row in json.loads((root / "samples.json").read_text())["samples"]:
        total = parse_amount(row.get("total"))
        if total is None:
            skipped.append((row["filepath"], f"total={row.get('total')!r}"))
            continue
        date = parse_date(row.get("date"))
        if row.get("date") and date is None:
            skipped.append((row["filepath"], f"date={row.get('date')!r}"))   # report, but keep sample
        samples.append(Sample(
            image=root / row["filepath"],
            receipt_id="sroie_" + Path(row["filepath"]).stem,
            split="eval",                    # this copy has no official split; we only evaluate on it
            lang="en",
            source="sroie",
            label=Receipt(merchant_name=row.get("company") or "", merchant_address=row.get("address"),
                          date=date, total=total, currency=Currency.MYR),
        ))
    return samples, skipped


if __name__ == "__main__":
    s, skipped = load()
    print(f"{len(s)} SROIE receipts, {len(skipped)} label problems")
    for f, why in skipped:
        print("  ", f, why)
