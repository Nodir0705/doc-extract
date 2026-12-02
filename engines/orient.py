"""Turn a receipt photo upright BEFORE reading it, so box coordinates mean rows and columns.

The angle classifier alone fixes READING (each crop is flipped before recognition), but the
box coordinates stay sideways/upside down, and layout rules ("the amount on the same row as
JAMI") need an upright page. Two cheap signals:

1. Sideways? Text lines are wide and short. If most detected boxes are TALLER than wide,
   the page is turned 90 degrees -> rotate it.
2. Upside down? Box shape cannot tell 0 from 180 degrees, but the angle classifier can:
   ask it about the widest crops and take the majority vote.
3. Check AFTER reading (looks_upside_down): the vote in 2 sometimes flips an upright page.
   The per-crop classifier still reads every word, so the text looks fine, but the layout is
   mirrored: amounts land LEFT of their labels ("40,500 | Total:"). Receipts print amounts to
   the right of labels (Uzbek, Russian, English, Indonesian, Malaysian), so a page with many
   "amount ... word" rows and few "word ... amount" rows is upside down. Counted on dev:
   6 of 98 CORD-val pages were flipped by the vote, 5 of them wrongly; upright pages score
   U <= 1 (one Uzbek "32 000.00 | UZS" row).
"""

import cv2
import numpy as np

from engines.layout import Row

N_VOTE_CROPS = 15


def _boxes(ocr, img) -> np.ndarray:
    det = ocr(img, use_cls=False, use_rec=False)
    return np.zeros((0, 4, 2)) if det.boxes is None else np.asarray(det.boxes, dtype=np.float32)


def _sides(boxes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    width = np.linalg.norm(boxes[:, 1] - boxes[:, 0], axis=1)     # top edge
    height = np.linalg.norm(boxes[:, 3] - boxes[:, 0], axis=1)    # left edge
    return width, height


def upright(img: np.ndarray, ocr) -> tuple[np.ndarray, int]:
    """Return (upright image, clockwise rotation applied in degrees: 0, 90, 180 or 270)."""
    rotation = 0
    boxes = _boxes(ocr, img)
    if len(boxes) == 0:
        return img, 0

    width, height = _sides(boxes)
    if np.mean(height > width) > 0.5:                    # 1. sideways
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        rotation = 90
        boxes = _boxes(ocr, img)
        if len(boxes) == 0:
            return img, rotation
        width, _ = _sides(boxes)

    crops = []                                            # 2. upside down? vote on widest crops
    for i in np.argsort(-width)[:N_VOTE_CROPS]:
        x0, y0 = np.floor(boxes[i].min(axis=0)).astype(int).clip(0)
        x1, y1 = np.ceil(boxes[i].max(axis=0)).astype(int)
        crop = img[y0:y1, x0:x1]
        if crop.size:
            crops.append(crop.copy())
    if crops:
        votes = ocr._load_cls_model()(crops).cls_res      # [("0" or "180", confidence), ...]
        if np.mean([label == "180" for label, _ in votes]) > 0.5:
            img = cv2.rotate(img, cv2.ROTATE_180)
            rotation = (rotation + 180) % 360
    return img, rotation


def _amount_like(t: str) -> bool:
    return sum(c.isdigit() for c in t) >= 3 and sum(c.isalpha() for c in t) <= 2


def _word_like(t: str) -> bool:
    letters = sum(c.isalpha() for c in t)
    return letters >= 3 and letters > sum(c.isdigit() for c in t)


def row_balance(rows: list[Row]) -> tuple[int, int]:
    """(U, R): rows that END in a word after an amount (mirrored) vs rows that END in an amount
    after a word (upright). Language-free: digits and letters only."""
    u = sum(len(r.cells) > 1 and _word_like(r.right) and any(_amount_like(c.text) for c in r.cells[:-1])
            for r in rows)
    r_ = sum(len(r.cells) > 1 and _amount_like(r.right) and any(_word_like(c.text) for c in r.cells[:-1])
             for r in rows)
    return u, r_


def looks_upside_down(rows: list[Row]) -> bool:
    u, r = row_balance(rows)
    return u >= 2 and u > 2 * r
