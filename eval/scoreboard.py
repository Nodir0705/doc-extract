"""Dev scoreboard: re-score every DEV set from the OCR cache and compare with a saved snapshot.

    python -m eval.scoreboard --save baseline          # record the starting point
    python -m eval.scoreboard --compare baseline       # after a change: deltas per field and dataset

Only dev data is scored here (Uzbek, SROIE dev, CORD validation, synthetic). Sealed test sets
are measured separately, once, with eval.run_field_eval.

Decision rule for keeping a change: dev improves where it was aimed, and no dataset regresses
by more than noise (one receipt). The deltas are shown in receipts, not only in percent, because
with ~100 receipts one receipt is already ~1 point.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from engines.cache import cached_read
from engines.extract_rules import extract
from engines.ppocr import PPOCREngine
from eval.field_metrics import compare
from eval.run_field_eval import samples

DATASETS = ["uzbek", "sroie", "cord-val", "synth"]
FIELDS = ["total", "date", "vat", "tax_id", "receipt_number", "fiscal_sign", "payment", "merchant_name", "items_f1"]
SNAP_DIR = Path("results/scoreboard")


def score_all() -> dict:
    engine = PPOCREngine(auto_orient=True)
    out = {}
    for ds in DATASETS:
        sums, counts = defaultdict(float), defaultdict(int)
        for image, gold, group, _ in samples(ds):
            if group == "test" and ds != "uzbek":       # never score sealed test data here
                continue
            ocr = cached_read(engine, Path(image))
            score = compare(extract(ocr.lines), gold)   # no gold currency: rules must not depend on labels
            for f, v in score.items():
                sums[f] += v
                counts[f] += 1
        out[ds] = {f: {"sum": sums[f], "n": counts[f]} for f in FIELDS if counts[f]}
    return out


def show(cur: dict, base: dict | None) -> None:
    print(f"{'field':<15}" + "".join(f"{ds:>22}" for ds in DATASETS))
    for f in FIELDS:
        line = f"{f:<15}"
        for ds in DATASETS:
            c = cur[ds].get(f)
            if not c:
                line += f"{'-':>22}"
                continue
            pct = c["sum"] / c["n"]
            cell = f"{pct:.1%} (n={c['n']})"
            if base and base.get(ds, {}).get(f):
                b = base[ds][f]
                delta = c["sum"] - b["sum"]                    # in receipts (sum of per-receipt scores)
                if abs(delta) >= 0.05:
                    cell = f"{pct:.1%} {'+' if delta > 0 else ''}{delta:.1f}"
            line += f"{cell:>22}"
        print(line)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--save", help="save this run as a named snapshot")
    p.add_argument("--compare", help="compare with a saved snapshot")
    args = p.parse_args()
    cur = score_all()
    base = json.loads((SNAP_DIR / f"{args.compare}.json").read_text()) if args.compare else None
    show(cur, base)
    if base:
        print("\n(+/-N = change in receipts scored correct vs the snapshot)")
    if args.save:
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        (SNAP_DIR / f"{args.save}.json").write_text(json.dumps(cur, indent=1))
        print(f"saved snapshot: {args.save}")


if __name__ == "__main__":
    main()
