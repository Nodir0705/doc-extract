"""End-to-end field accuracy: photo -> OCR -> rules -> Receipt, compared with the label.

    python -m eval.run_field_eval --data uzbek
    python -m eval.run_field_eval --data synth
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from engines import fiscal_qr
from engines.cache import cached_read
from engines.extract_rules import extract
from engines.ppocr import PPOCREngine
from eval.field_metrics import compare
from loaders.uzbek import load as load_uzbek
from schemas.documents import Receipt

FIELDS = ["total", "date", "receipt_number", "tax_id", "fiscal_sign", "vat", "payment", "merchant_name",
          "item_amounts_found", "items_recall", "items_precision", "items_f1"]


# Receipts the dataset author added upstream on 2026-11-30 (commit bd33be4), after the rules here
# were written on the other 72 photos. Never inspected in this project, so they are a small SEALED
# Uzbek test set ("uzbek-fresh"): kept out of "uzbek" (dev), the scoreboard and the failure dumps.
UZBEK_FRESH = {"h15", "h16", "r38", "r39", "r40"}


def _shop_key(name: str | None) -> str:
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


def samples(name: str):
    """Yields (image, gold Receipt, group, receipt_id). group = split for real data, language for synth."""
    if name in ("uzbek", "uzbek-fresh"):
        fresh = name == "uzbek-fresh"
        for s in load_uzbek():
            if {"synthetic", "partial"} & set(s.conditions) or (s.receipt_id in UZBEK_FRESH) != fresh:
                continue
            yield s.image, s.label, "test" if fresh else s.split, s.receipt_id
    elif name in ("cord", "cord-val"):
        from loaders.cord import load as load_cord
        split = "test" if name == "cord" else "validation"
        for s in load_cord(split):
            # CORD test = clean TEST data; CORD validation = DEV data for error analysis
            yield s.image, s.label, "test" if split == "test" else "dev", s.receipt_id
    elif name in ("cdek", "cdek-val"):
        from loaders.cdek_ru import load as load_cdek
        split = "test" if name == "cdek" else "val"
        for s in load_cdek(split):
            # Russian receipts: cdek test = SEALED test data; cdek val = DEV data
            yield s.image, s.label, "test" if split == "test" else "dev", s.receipt_id
    elif name == "cdek-new":
        # the sealed test receipts from shops that never appear in dev: 93 of the 129 test receipts with
        # an INN share it with a dev receipt, so the full test is mostly a same-shop test
        from loaders.cdek_ru import load as load_cdek
        dev = load_cdek("val")
        seen_inn = {s.label.merchant_tax_id for s in dev if s.label.merchant_tax_id}
        seen_name = {_shop_key(s.label.merchant_name) for s in dev if s.label.merchant_name}
        for s in load_cdek("test"):
            inn, key = s.label.merchant_tax_id, _shop_key(s.label.merchant_name)
            if (inn or key) and inn not in seen_inn and key not in seen_name:
                yield s.image, s.label, "test", s.receipt_id
    elif name == "sroie":
        from loaders.sroie import load as load_sroie
        for s in load_sroie()[0]:
            yield s.image, s.label, s.split, s.receipt_id
    else:
        root = Path("data/bench_synth")
        for line in open(root / "labels.jsonl", encoding="utf-8"):
            r = json.loads(line)
            yield root / r["image"], Receipt.model_validate(r["label"]), r["lang"], r["image"]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data", choices=["uzbek", "uzbek-fresh", "synth", "cord", "cord-val", "sroie", "cdek", "cdek-val", "cdek-new"], default="uzbek")
    p.add_argument("--split", default=None, help="only this group (e.g. dev). Look at TEST once, at the end")
    p.add_argument("--det", default="small")
    p.add_argument("--no-orient", action="store_true")
    args = p.parse_args()

    engine = PPOCREngine(det=args.det, auto_orient=not args.no_orient)
    rows, by_group = [], defaultdict(list)
    receipts = defaultdict(set)
    for image, gold, lang, receipt_id in samples(args.data):
        if args.split and lang != args.split:
            continue
        receipts[lang].add(receipt_id)
        receipts["ALL"].add(receipt_id)
        out = cached_read(engine, Path(image))   # OCR once; re-scoring rule changes takes seconds
        pred = extract(out.lines, currency=gold.currency)
        pred = fiscal_qr.apply(pred, fiscal_qr.cached_decode(Path(image)))    # exact fiscal fields when the QR decodes
        score = compare(pred, gold)
        rows.append({"image": str(image), "receipt_id": receipt_id, "lang": lang, "latency_ms": out.latency_ms,
                     "rotation": out.rotation,
                     "pred": pred.model_dump(mode="json"), **score})
        by_group["ALL"].append(score)
        by_group[lang].append(score)

    print(f"\n{engine.name} + rules on {len(rows)} {args.data} receipts "
          f"({sum(r['latency_ms'] for r in rows) / len(rows):.0f} ms/receipt)\n")
    groups = ["ALL"] + sorted(g for g in by_group if g != "ALL")
    print(f"{'field':<20}" + "".join(f"{g[:10]:>11}" for g in groups))
    print(f"{'(photos/receipts)':<20}" + "".join(f"{f'{len(by_group[g])}/{len(receipts[g])}':>11}" for g in groups))
    for f in FIELDS:
        line = f"{f:<20}"
        for g in groups:
            vals = [s[f] for s in by_group[g] if f in s]
            line += f"{sum(vals) / len(vals):>11.0%}" if vals else f"{'-':>11}"
        print(line)
    out_path = Path(f"results/fields_{args.data}{'_' + args.split if args.split else ''}_{engine.name}.json")
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str))
    print(f"\ndetails: {out_path}")


if __name__ == "__main__":
    main()
