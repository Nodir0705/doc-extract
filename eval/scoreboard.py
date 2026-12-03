"""Dev scoreboard: re-score every DEV set from the OCR cache and compare with a saved snapshot.

    python -m eval.scoreboard --save baseline          # record the starting point
    python -m eval.scoreboard --compare baseline       # after a change: deltas per field and dataset
    python -m eval.scoreboard --compare baseline --diff    # + every receipt that flipped, with values

Only dev data is scored here (Uzbek, SROIE dev, CORD validation, synthetic). Sealed test sets
are measured separately, once, with eval.run_field_eval.

Decision rule for keeping a change: dev improves where it was aimed, and no dataset regresses
by more than noise (one receipt). The deltas are shown in receipts, not only in percent, because
with ~100 receipts one receipt is already ~1 point. Totals hide "fixed 3, broke 3", so --diff
lists the receipts behind every delta.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from engines import fiscal_qr
from engines.cache import cached_read
from engines.extract_rules import extract
from engines.ppocr import PPOCREngine
from eval.dump_failures import FIELD_VALUE
from eval.field_metrics import compare
from eval.run_field_eval import samples

DATASETS = ["uzbek", "sroie", "cord-val", "synth", "cdek-val"]
FIELDS = ["total", "date", "vat", "tax_id", "receipt_number", "fiscal_sign", "payment", "merchant_name", "items_f1"]
SNAP_DIR = Path("results/scoreboard")


def _show_value(f: str, receipt) -> str:
    v = FIELD_VALUE[f](receipt)
    s = str(v.value if hasattr(v, "value") else v)
    return s if len(s) <= 90 else s[:87] + "..."


def score_all() -> dict:
    engine = PPOCREngine(auto_orient=True)
    out = {}
    for ds in DATASETS:
        sums, counts = defaultdict(float), defaultdict(int)
        per = {}
        for image, gold, group, _ in samples(ds):
            if group == "test" and ds != "uzbek":       # never score sealed test data here
                continue
            ocr = cached_read(engine, Path(image))
            pred = extract(ocr.lines)                    # no gold currency: rules must not depend on labels
            pred = fiscal_qr.apply(pred, fiscal_qr.cached_decode(Path(image)))
            score = compare(pred, gold)
            for f, v in score.items():
                sums[f] += v
                counts[f] += 1
            per[str(image)] = {f: [round(score[f], 4), _show_value(f, pred), _show_value(f, gold)]
                                     for f in FIELDS if f in score}
        out[ds] = {f: {"sum": sums[f], "n": counts[f]} for f in FIELDS if counts[f]}
        out[ds]["_per"] = per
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
                if b["n"] != c["n"]:
                    cell = f"{pct:.1%} n{b['n']}->{c['n']}!"     # the scored set changed: deltas invalid
                else:
                    delta = c["sum"] - b["sum"]                # in receipts (sum of per-receipt scores)
                    if abs(delta) >= 0.05:
                        cell = f"{pct:.1%} {'+' if delta > 0 else ''}{delta:.1f}"
            line += f"{cell:>22}"
        print(line)


def diff(cur: dict, base: dict) -> None:
    """Every receipt whose score changed, per field: fixed (+) and broken (-), with the values."""
    for ds in DATASETS:
        b_per, c_per = base.get(ds, {}).get("_per"), cur[ds]["_per"]
        if b_per is None:
            print(f"\n[{ds}] snapshot has no per-receipt scores (re-save it)")
            continue
        for f in FIELDS:
            changes = []
            for img, c in c_per.items():
                old = b_per.get(img, {}).get(f)
                new = c.get(f)
                if old is None or new is None or abs(new[0] - old[0]) < 1e-6:
                    continue
                sign = "+" if new[0] > old[0] else "-"
                changes.append(f"  {sign} {img}: {old[1]!r} -> {new[1]!r}   (gold {new[2]!r})")
            if changes:
                print(f"\n[{ds}] {f}: {sum(c.startswith('  +') for c in changes)} up, "
                      f"{sum(c.startswith('  -') for c in changes)} down")
                print("\n".join(sorted(changes)))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--save", help="save this run as a named snapshot")
    p.add_argument("--compare", help="compare with a saved snapshot")
    p.add_argument("--diff", action="store_true", help="with --compare: list every receipt that changed")
    args = p.parse_args()
    cur = score_all()
    base = json.loads((SNAP_DIR / f"{args.compare}.json").read_text()) if args.compare else None
    show(cur, base)
    if base:
        print("\n(+/-N = change in receipts scored correct vs the snapshot)")
        if args.diff:
            diff(cur, base)
    if args.save:
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        (SNAP_DIR / f"{args.save}.json").write_text(json.dumps(cur, indent=1, ensure_ascii=False))
        print(f"saved snapshot: {args.save}")


if __name__ == "__main__":
    main()
