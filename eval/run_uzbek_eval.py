"""Run an OCR engine on the REAL Uzbek fiscal receipts and check which label values it read.

The labels are fields, not lines, so we ask: does the OCR text CONTAIN each value?
That is an upper bound for any rule-based extractor: what was not read cannot be extracted.

    python -m eval.run_uzbek_eval --rec cyrillic
    python -m eval.run_uzbek_eval --rec cyrillic --angle-cls
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from engines.ppocr import PPOCREngine
from eval.text_metrics import _squash, substring_distance
from loaders.uzbek import load
from schemas.normalize import parse_amount, parse_date

NEAR = 0.2      # an item name counts as "nearly read" if <= 20% of its characters need fixing


def key(s: str) -> str:
    return _squash(s).lower()


def score_photo(label, lines: list[str]) -> dict:
    text = key(" ".join(lines))
    digits = "".join(ch for ch in text if ch.isdigit())
    amounts = {parse_amount(line) for line in lines} - {None}
    dates = {parse_date(line) for line in lines} - {None}
    r = {}

    def present(name, value, haystack):
        if value:
            r[name] = key(value) in haystack

    present("merchant_name", label.merchant_name, text)
    present("tax_id", label.merchant_tax_id, digits)
    present("receipt_number", label.receipt_number, text)
    if label.fiscal:
        present("fiscal_sign", label.fiscal.fiscal_sign, digits)
    if label.date:
        r["date"] = label.date in dates
    r["total"] = label.total in amounts

    names = [key(i.name) for i in label.items if i.name]
    if names:
        dist = [substring_distance(n, text) / len(n) for n in names]
        r["item_name_exact"] = sum(d == 0 for d in dist) / len(names)
        r["item_name_near"] = sum(d <= NEAR for d in dist) / len(names)
        r["item_total"] = sum(i.total_price in amounts for i in label.items) / len(label.items)
    return r


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--rec", default="cyrillic")
    p.add_argument("--det", default="small", choices=["tiny", "small", "medium"])
    p.add_argument("--no-cls", action="store_true", help="disable the 180-degree text classifier")
    p.add_argument("--no-fix", action="store_true", help="disable the mixed-script fixer")
    p.add_argument("--coreml", action="store_true", help="run ONNX models through Apple CoreML")
    p.add_argument("--max-side", type=int, default=None, help="downscale photos so the long side <= this")
    p.add_argument("--warmup", type=int, default=2, help="untimed runs first (model load, CoreML compile)")
    args = p.parse_args()

    photos = [s for s in load() if not {"synthetic", "partial"} & set(s.conditions)]
    engine = PPOCREngine(rec=args.rec, det=args.det, angle_cls=not args.no_cls,
                         fix_script=not args.no_fix, coreml=args.coreml,
                         overrides={"Global.max_side_len": args.max_side} if args.max_side else None)
    if args.max_side:
        engine.name += f"+max{args.max_side}"
    for s in photos[:args.warmup]:          # warm-up: first calls include one-time setup costs
        engine.read_text(s.image)
    rows = []
    for s in photos:
        out = engine.read_text(s.image)
        rows.append({"image": s.image.name, "conditions": s.conditions, "lang": s.lang,
                     "latency_ms": out.latency_ms, "lines": [l.text for l in out.lines],
                     **score_photo(s.label, [l.text for l in out.lines])})

    fields = ["merchant_name", "tax_id", "receipt_number", "date", "total", "fiscal_sign",
              "item_name_exact", "item_name_near", "item_total"]
    groups = {"ALL": rows, **{c: [r for r in rows if c in r["conditions"]]
                              for c in ["clean", "crumpled", "shadow", "tilted", "sideways", "faded"]}}
    print(f"\n{engine.name} on {len(rows)} real Uzbek photos "
          f"({sum(r['latency_ms'] for r in rows) / len(rows):.0f} ms/photo)\n")
    print(f"{'field':<16}" + "".join(f"{g:>10}" for g in groups))
    print(f"{'(photos)':<16}" + "".join(f"{len(v):>10}" for v in groups.values()))
    for f in fields:
        row = f"{f:<16}"
        for g in groups.values():
            vals = [float(r[f]) for r in g if f in r]
            row += f"{sum(vals) / len(vals):>10.0%}" if vals else f"{'-':>10}"
        print(row)

    out_path = Path(f"results/uzbek_{engine.name}.json")
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print(f"\ndetails: {out_path}")


if __name__ == "__main__":
    main()
