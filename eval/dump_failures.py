"""Write DEV-split failures as readable text for error analysis: gold vs predicted + the OCR rows.

    python -m eval.dump_failures --data sroie --fields total date merchant_name

Refuses to dump TEST receipts: test data is measured once, at the end, and never inspected.
"""

import argparse
from pathlib import Path

from engines.cache import cached_read
from engines.extract_rules import extract
from engines.layout import group_rows
from engines.ppocr import PPOCREngine
from eval.field_metrics import compare
from eval.run_field_eval import samples

FIELD_VALUE = {
    "total": lambda r: r.total, "date": lambda r: r.date, "vat": lambda r: r.tax,
    "tax_id": lambda r: r.merchant_tax_id, "receipt_number": lambda r: r.receipt_number,
    "merchant_name": lambda r: r.merchant_name, "payment": lambda r: r.payment_method,
    "fiscal_sign": lambda r: r.fiscal and r.fiscal.fiscal_sign,
    "items_f1": lambda r: [(i.name, str(i.total_price)) for i in r.items],
}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True, choices=["uzbek", "cord-val", "sroie", "synth"])
    p.add_argument("--fields", nargs="+", default=["total"])
    p.add_argument("--out", type=Path, default=Path("results/failures"))
    p.add_argument("--max-rows", type=int, default=60)
    args = p.parse_args()

    engine = PPOCREngine(auto_orient=True)
    args.out.mkdir(parents=True, exist_ok=True)
    buckets = {f: [] for f in args.fields}
    n_dev = 0
    for image, gold, group, rid in samples(args.data):
        if group == "test":
            continue                                   # NEVER inspect test receipts
        n_dev += 1
        rows = group_rows(cached_read(engine, Path(image)).lines)
        pred = extract(cached_read(engine, Path(image)).lines, currency=gold.currency)
        score = compare(pred, gold)
        for f in args.fields:
            if f in score and score[f] < 1.0:
                text = "\n".join("    " + "  |  ".join(c.text for c in r.cells) for r in rows[:args.max_rows])
                buckets[f].append(f"### {rid}  ({group})\nGOLD: {FIELD_VALUE[f](gold)}\nPRED: {FIELD_VALUE[f](pred)}\n"
                                  f"ROWS (upright, cells split by ' | '):\n{text}\n")
    for f, items in buckets.items():
        path = args.out / f"{args.data}_{f}.md"
        path.write_text(f"# {args.data} DEV failures for `{f}`: {len(items)} of {n_dev} dev receipts\n\n"
                        + "\n".join(items), encoding="utf-8")
        print(f"{path}: {len(items)} failures")


if __name__ == "__main__":
    main()
