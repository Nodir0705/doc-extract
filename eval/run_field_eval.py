"""End-to-end field accuracy: photo -> OCR -> rules -> Receipt, compared with the label.

    python -m eval.run_field_eval --data uzbek
    python -m eval.run_field_eval --data synth
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from engines.cache import cached_read
from engines.extract_rules import extract
from engines.ppocr import PPOCREngine
from eval.field_metrics import compare
from loaders.uzbek import load as load_uzbek
from schemas.documents import Receipt

FIELDS = ["total", "date", "receipt_number", "tax_id", "fiscal_sign", "vat", "payment", "merchant_name",
          "item_amounts_found", "items_recall", "items_precision", "items_f1"]


def samples(name: str):
    if name == "uzbek":
        for s in load_uzbek():
            if not {"synthetic", "partial"} & set(s.conditions):
                yield s.image, s.label, s.lang, s.conditions
    else:
        root = Path("data/bench_synth")
        for line in open(root / "labels.jsonl", encoding="utf-8"):
            r = json.loads(line)
            yield root / r["image"], Receipt.model_validate(r["label"]), r["lang"], []


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data", choices=["uzbek", "synth"], default="uzbek")
    p.add_argument("--det", default="small")
    p.add_argument("--no-orient", action="store_true")
    args = p.parse_args()

    engine = PPOCREngine(det=args.det, auto_orient=not args.no_orient)
    rows, by_group = [], defaultdict(list)
    for image, gold, lang, conditions in samples(args.data):
        out = cached_read(engine, Path(image))   # OCR once; re-scoring rule changes takes seconds
        pred = extract(out.lines, currency=gold.currency)
        score = compare(pred, gold)
        rows.append({"image": str(image), "lang": lang, "latency_ms": out.latency_ms, "rotation": out.rotation,
                     "pred": pred.model_dump(mode="json"), **score})
        by_group["ALL"].append(score)
        by_group[lang].append(score)

    print(f"\n{engine.name} + rules on {len(rows)} {args.data} receipts "
          f"({sum(r['latency_ms'] for r in rows) / len(rows):.0f} ms/receipt)\n")
    groups = [g for g in by_group if g == "ALL" or len(by_group[g]) >= 5]
    print(f"{'field':<20}" + "".join(f"{g:>10}" for g in groups))
    for f in FIELDS:
        line = f"{f:<20}"
        for g in groups:
            vals = [s[f] for s in by_group[g] if f in s]
            line += f"{sum(vals) / len(vals):>10.0%}" if vals else f"{'-':>10}"
        print(line)
    out_path = Path(f"results/fields_{args.data}_{engine.name}.json")
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str))
    print(f"\ndetails: {out_path}")


if __name__ == "__main__":
    main()
