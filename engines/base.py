"""The common interface every OCR engine implements.

Two levels of output, because we evaluate two things:
1. read_text(image) -> OCRResult : raw text lines + boxes  -> "can it READ?"  (character/word accuracy)
2. extract(image)   -> Receipt   : structured fields      -> "can it UNDERSTAND?" (field accuracy)

Classic pipelines (PP-OCR) do 1 and then need rules for 2.
VLMs go straight to 2 (and we can ask them for 1 too).
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np


@dataclass
class OCRLine:
    text: str
    poly: list[list[float]]          # 4 corner points, clockwise from top-left (same format as our labels)
    score: float                     # recognizer confidence 0..1
    model: str = ""                  # which recognizer produced it (useful when routing)


@dataclass
class OCRResult:
    lines: list[OCRLine] = field(default_factory=list)
    latency_ms: float = 0.0
    rotation: int = 0                # clockwise degrees applied to make the page upright

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


class TextEngine(Protocol):
    """Anything with a name and read_text() counts as a text engine (structural typing)."""
    name: str

    def read_text(self, image: np.ndarray | str | Path) -> OCRResult: ...
