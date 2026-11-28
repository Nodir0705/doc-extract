"""Group OCR lines into visual rows (left-to-right), the way a person reads a receipt.

The detector returns separate boxes for "JAMI" (left edge) and "20 500" (right edge), even
though a person reads them as one row. Rule: two boxes are in the same row if their vertical
centers are closer than ~60% of a text line's height. Rows are sorted top to bottom, and the
cells in a row left to right.

Tilt: a photo tilted 5 degrees puts the right end of a 500 px line ~44 px lower than its left
end - more than one line height - so right-hand prices would join the NEXT row. So we first
measure the text angle (median of every line's top edge) and rotate the box COORDINATES by
minus that angle. The image is not touched.
"""

from dataclasses import dataclass, field

import numpy as np

from engines.base import OCRLine

SAME_ROW = 0.6       # fraction of median line height


@dataclass
class Row:
    cells: list[OCRLine] = field(default_factory=list)
    y: float = 0.0

    @property
    def text(self) -> str:
        return " ".join(c.text for c in self.cells)

    @property
    def left(self) -> str:
        return self.cells[0].text if self.cells else ""

    @property
    def right(self) -> str:
        return self.cells[-1].text if self.cells else ""


def text_angle(lines: list[OCRLine]) -> float:
    """Median angle (radians) of the top edges of wide boxes; short boxes give noisy angles."""
    angles = []
    for line in lines:
        (x0, y0), (x1, y1) = line.poly[0][:2], line.poly[1][:2]
        dx, dy = x1 - x0, y1 - y0
        height = abs(line.poly[3][1] - line.poly[0][1])
        if dx > 2 * max(height, 1):
            angles.append(np.arctan2(dy, dx))
    return float(np.median(angles)) if angles else 0.0


def group_rows(lines: list[OCRLine]) -> list[Row]:
    if not lines:
        return []
    a = -text_angle(lines)
    cos, sin = np.cos(a), np.sin(a)

    def straight(line: OCRLine) -> np.ndarray:              # box corners in the de-tilted frame
        pts = np.asarray(line.poly, dtype=float)
        return np.stack([cos * pts[:, 0] - sin * pts[:, 1], sin * pts[:, 0] + cos * pts[:, 1]], axis=1)

    geo = {id(l): straight(l) for l in lines}
    y_c = {k: float(v[:, 1].mean()) for k, v in geo.items()}
    x_l = {k: float(v[:, 0].min()) for k, v in geo.items()}
    tol = SAME_ROW * float(np.median([np.ptp(v[:, 1]) for v in geo.values()]))

    rows: list[Row] = []
    for line in sorted(lines, key=lambda l: y_c[id(l)]):
        y = y_c[id(line)]
        if rows and abs(y - rows[-1].y) <= tol:
            row = rows[-1]
            row.cells.append(line)
            row.y = float(np.mean([y_c[id(c)] for c in row.cells]))
        else:
            rows.append(Row(cells=[line], y=y))
    for row in rows:
        row.cells.sort(key=lambda c: x_l[id(c)])
    return rows
