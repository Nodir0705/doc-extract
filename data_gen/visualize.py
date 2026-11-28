"""Draw word polygons on top of generated images to check that boxes match the text.

Usage:
    python -m data_gen.visualize data/samples 0 3 7
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np


def main() -> None:
    root = Path(sys.argv[1])
    wanted = {int(i) for i in sys.argv[2:]}
    records = [json.loads(line) for line in open(root / "labels.jsonl", encoding="utf-8")]
    out_dir = root / "viz"
    out_dir.mkdir(exist_ok=True)
    for i, rec in enumerate(records):
        if wanted and i not in wanted:
            continue
        img = cv2.imread(str(root / rec["image"]))
        for word in rec["words"]:
            pts = np.array(word["poly"], np.int32)
            cv2.polylines(img, [pts], isClosed=True, color=(0, 0, 255), thickness=2)
        cv2.imwrite(str(out_dir / Path(rec["image"]).name), img)
    print(f"saved to {out_dir}")


if __name__ == "__main__":
    main()
