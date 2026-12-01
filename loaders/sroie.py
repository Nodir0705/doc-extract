"""Loader for SROIE (ICDAR 2019, Voxel51/scanned_receipts on Hugging Face, CC-BY-4.0).

Scanned Malaysian receipts in English. Labels are only 4 fields: company, address, date, total
(no line items) - so on SROIE we can evaluate only those fields.
"""

import hashlib
import json
import re
from pathlib import Path

from loaders.common import Sample
from schemas.documents import Currency, Receipt
from schemas.normalize import parse_amount, parse_date

ROOT = Path("data/external/sroie")


def shop_key(company: str) -> str:
    """Normalize a company name so spelling variants of ONE shop get the same key:
    'MR D.I.Y. (JOHOR) SDN BHD' / 'MR. D. I. Y. (KUCHAI) SDN BHD' -> 'mr d'."""
    c = (company or "").lower()
    c = re.sub(r"\(.*?\)", " ", c)                       # "(kl)", "(1234-x)"
    c = re.sub(r"[^a-z\s]", " ", c)                      # digits, punctuation
    c = re.sub(r"\b(sdn|bhd|s b|sb|enterprise|trading|co|company|m)\b", " ", c)
    return " ".join(c.split()[:2])


def split_of(company: str) -> str:
    """Deterministic dev/test split BY SHOP (hash of the shop key). Splitting by receipt id
    leaked: 508 of 711 receipts came from shops present in both halves, so test would have
    rewarded rules that memorized a shop's layout."""
    return "dev" if hashlib.sha1(shop_key(company).encode()).digest()[0] % 2 == 0 else "test"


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
            split=split_of(row.get("company") or ""),        # by SHOP; dev: analysis allowed, test: never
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
