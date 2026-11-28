"""List every field failure from the last real-receipt field evaluation (gold vs predicted).

    python -m eval.error_report total vat
"""

import json
import sys
from glob import glob

from loaders.uzbek import load


def main() -> None:
    fields = sys.argv[1:] or ["total"]
    path = sorted(glob("results/fields_uzbek_*.json"))[-1]
    rows = json.load(open(path))
    gold = {str(s.image): s.label for s in load()}
    for field in fields:
        fails = [r for r in rows if r.get(field) == 0]
        print(f"\n== {field}: {len(fails)} failures of {sum(field in r for r in rows)}")
        for r in fails:
            g, p = gold[r["image"]], r["pred"]
            if field == "total":
                gv, pv = g.total, p["total"]
            elif field == "vat":
                gv, pv = g.tax, p["tax"]
            elif field == "tax_id":
                gv, pv = g.merchant_tax_id, p["merchant_tax_id"]
            elif field == "payment":
                gv, pv = g.payment_method and g.payment_method.value, p["payment_method"]
            elif field == "receipt_number":
                gv, pv = g.receipt_number, p["receipt_number"]
            elif field == "date":
                gv, pv = g.date, p["date"]
            else:
                gv, pv = "", ""
            print(f"  {r['image'].split('/')[-1]:<11} {r['lang']:<8} gold={str(gv):<16} pred={pv}")


if __name__ == "__main__":
    main()
