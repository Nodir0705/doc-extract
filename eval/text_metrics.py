"""Text-reading metrics that don't depend on reading order.

Why order-free: OCR engines return lines in different orders (top-to-bottom, column by column).
Character Error Rate (CER) needs one agreed order, and a wrong ORDER would look like wrong
READING. For a first comparison we count words as a multiset ("bag of words"):

    recall    = correct words found / words in the label     -> "how much of the receipt did it read?"
    precision = correct words found / words it output        -> "how much of its output is real?"
"""

import unicodedata
from collections import Counter

# Visually identical characters that mean the same thing on a receipt.
# Kept tiny and explicit: every entry here hides a difference, so it must be justified.
EQUIVALENT = str.maketrans({"×": "x", " ": " "})


def normalize(text: str) -> str:
    # NFC: "ў" can be one code point (U+045E) or "у" + combining breve (U+0443 U+0306).
    # They look identical but compare unequal unless normalized.
    return unicodedata.normalize("NFC", text).translate(EQUIVALENT)


def words(text: str) -> list[str]:
    return normalize(text).split()


def bag_of_words(label_words: list[str], predicted_text: str) -> dict:
    gold = Counter(normalize(w) for w in label_words)
    pred = Counter(words(predicted_text))
    hit = sum((gold & pred).values())          # multiset intersection: min count per word
    n_gold, n_pred = sum(gold.values()), sum(pred.values())
    return {
        "recall": hit / n_gold if n_gold else 0.0,
        "precision": hit / n_pred if n_pred else 0.0,
        "missed": list((gold - pred).elements()),
    }


# ---------------------------------------------------------------- line-level CER

def levenshtein(a: str, b: str) -> int:
    """Edit distance: fewest single-character insertions, deletions or substitutions to turn a into b.

    Dynamic programming, one row at a time: prev[j] = distance between a[:i-1] and b[:j].
    """
    if len(a) < len(b):
        a, b = b, a                       # keep the row short (memory = len(b))
    prev = list(range(len(b) + 1))        # distance from "" to b[:j] = j insertions
    for i, ca in enumerate(a, 1):
        cur = [i]                         # distance from a[:i] to "" = i deletions
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1,                # delete ca
                           cur[j - 1] + 1,             # insert cb
                           prev[j - 1] + (ca != cb)))  # substitute (free if equal)
        prev = cur
    return prev[-1]


def _bbox(poly) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h)


def _squash(text: str) -> str:
    return "".join(normalize(text).split())    # spaces removed: we measure reading, not spacing


def line_cer(label_segments: list[dict], pred_lines: list) -> dict:
    """Match predicted lines to label segments by position, then count character edits.

    Each predicted line goes to the label segment it overlaps most, measured as
    intersection / SMALLER box area (>= 50%). Not "/ predicted area": DB detectors expand
    ("unclip") their boxes by ~1.6x, while labels hug the ink, so a perfect match can cover
    under half of the padded predicted box.
    Several predictions on one segment (the detector split it) are joined left-to-right.
    Unmatched label segments count as fully missed; unmatched predictions as inserted text.
    """
    gold = [(_bbox(s["poly"]), _squash(s["text"])) for s in label_segments]
    assigned: list[list] = [[] for _ in gold]
    extra_chars = 0
    for line in pred_lines:
        pb = _bbox(line.poly)
        p_area = (pb[2] - pb[0]) * (pb[3] - pb[1])
        best, best_cov = None, 0.0
        for i, (gb, _) in enumerate(gold):
            g_area = (gb[2] - gb[0]) * (gb[3] - gb[1])
            cov = _overlap(pb, gb) / max(1.0, min(p_area, g_area))
            if cov > best_cov:
                best, best_cov = i, cov
        if best is not None and best_cov >= 0.5:
            assigned[best].append(line)
        else:
            extra_chars += len(_squash(line.text))

    edits, chars, exact = extra_chars, 0, 0
    errors = []
    for (gb, gt), preds in zip(gold, assigned):
        pred = "".join(_squash(p.text) for p in sorted(preds, key=lambda p: _bbox(p.poly)[0]))
        d = levenshtein(gt, pred)
        edits += d
        chars += len(gt)
        exact += d == 0
        if d:
            errors.append((gt, pred))
    return {"cer": edits / chars if chars else 0.0, "line_acc": exact / len(gold) if gold else 0.0,
            "errors": errors}


def substring_distance(pattern: str, text: str) -> int:
    """Fewest edits to make `pattern` appear somewhere INSIDE `text` (Sellers' algorithm).

    Same table as levenshtein, two changes:
      - first row is all zeros  -> the match may START anywhere in text for free
      - answer = min of last row -> the match may END anywhere in text for free
    """
    prev = [0] * (len(text) + 1)
    for i, cp in enumerate(pattern, 1):
        cur = [i]
        for j, ct in enumerate(text, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (cp != ct)))
        prev = cur
    return min(prev)
