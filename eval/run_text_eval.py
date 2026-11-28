"""Compare recognizers on synthetic receipts, per language.

    python -m eval.run_text_eval --data data/bench_synth --recs v6 cyrillic korean

Synthetic data has exact word labels (from render.py), so we can measure reading accuracy
before writing any field-extraction rules.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from engines.ppocr import PPOCREngine
from eval.text_metrics import bag_of_words, line_cer


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, default=Path("data/bench_synth"))
    p.add_argument("--recs", nargs="+", default=["v6", "cyrillic"])
    p.add_argument("--out", type=Path, default=Path("results/text_eval_synth.json"))
    p.add_argument("--no-cls", action="store_true")
    args = p.parse_args()

    records = [json.loads(line) for line in open(args.data / "labels.jsonl", encoding="utf-8")]
    results = {}                                              # rec -> lang -> list of per-image scores
    for rec in args.recs:
        engine = PPOCREngine(rec=rec, angle_cls=not args.no_cls)
        per_lang = defaultdict(list)
        for r in records:
            out = engine.read_text(args.data / r["image"])
            score = {**bag_of_words([w["text"] for w in r["words"]], out.text),
                     **line_cer(r["segments"], out.lines)}
            per_lang[r["lang"]].append({"image": r["image"], "latency_ms": out.latency_ms, **score})
        results[rec] = per_lang
        print(f"done: {engine.name}", flush=True)

    langs = sorted({r["lang"] for r in records})

    def table(metric: str, title: str) -> None:
        print(f"\n{title}\n" + f"{'recognizer':<10}" + "".join(f"{lang:>10}" for lang in langs) + f"{'all':>10}")
        for rec, per_lang in results.items():
            row = f"{rec:<10}"
            for lang in langs:
                xs = per_lang.get(lang, [])
                row += f"{sum(x[metric] for x in xs) / len(xs):>10.1%}" if xs else f"{'-':>10}"
            all_x = [x for xs in per_lang.values() for x in xs]
            row += f"{sum(x[metric] for x in all_x) / len(all_x):>10.1%}"
            print(row)

    table("cer", "CER - character error rate, spaces ignored (LOWER is better)")
    table("line_acc", "Line accuracy - share of lines read exactly (HIGHER is better)")
    for rec, per_lang in results.items():
        all_x = [x for xs in per_lang.values() for x in xs]
        print(f"{rec:<10} {sum(x['latency_ms'] for x in all_x) / len(all_x):.0f} ms/image")
    print("\n(n per language: " + ", ".join(f"{lang}={len(results[args.recs[0]][lang])}" for lang in langs) + ")")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(f"details: {args.out}")


if __name__ == "__main__":
    main()
