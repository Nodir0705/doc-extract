"""Generate a synthetic receipt dataset.

Usage:
    python -m data_gen.generate --n 20 --out data/synthetic --seed 42

Output:
    data/synthetic/images/000000.jpg ...
    data/synthetic/labels.jsonl   (one JSON object per line, one line per image)
"""

import argparse
import json
import random
from pathlib import Path

from PIL import Image

from data_gen.augment import augment
from data_gen.fake_data import make_receipt
from data_gen.render import find_font, render_receipt
from schemas.checks import check_document
from schemas.documents import Language

# Project scope: Uzbek Latin, Russian, English (the languages of receipts in Uzbekistan).
# Uzbek Latin gets the most weight: it is our niche and the least covered by public data.
LANG_WEIGHTS = {Language.UZ_LATN: 0.45, Language.RU: 0.35, Language.EN: 0.20}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--out", type=Path, default=Path("data/synthetic"))
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--save-clean", action="store_true", help="also save the un-augmented render")
    args = p.parse_args()

    (args.out / "images").mkdir(parents=True, exist_ok=True)
    font = find_font()
    langs, weights = zip(*LANG_WEIGHTS.items())

    with open(args.out / "labels.jsonl", "w", encoding="utf-8") as f:
        for i in range(args.n):
            # One RNG per sample, derived from the global seed: sample i is always identical,
            # even if we later generate only part of the dataset.
            rng = random.Random(args.seed * 1_000_003 + i)
            lang = rng.choices(langs, weights)[0]

            receipt = make_receipt(rng, lang)
            warnings = check_document(receipt)
            assert not warnings, f"generator produced inconsistent label: {warnings}"

            clean, words, segments = render_receipt(receipt, lang, rng, font)
            # Augment words and segments together so both get the SAME geometric transform.
            photo, boxes = augment(clean, words + segments, rng)
            words, segments = boxes[:len(words)], boxes[len(words):]

            name = f"{i:06d}.jpg"
            Image.fromarray(photo).save(args.out / "images" / name, quality=95)
            if args.save_clean:
                clean.save(args.out / "images" / f"{i:06d}_clean.png")

            record = {
                "image": f"images/{name}",
                "doc_type": "receipt",
                "lang": lang.value,
                "label": receipt.model_dump(mode="json"),   # Decimal -> "20500", date -> "2026-11-28"
                "words": words,
                "segments": segments,
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"wrote {args.n} samples to {args.out}")


if __name__ == "__main__":
    main()
