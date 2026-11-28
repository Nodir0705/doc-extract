"""One sample format for every dataset (real or synthetic)."""

from dataclasses import dataclass, field
from pathlib import Path

from schemas.documents import Receipt


@dataclass
class Sample:
    image: Path
    receipt_id: str
    split: str                      # train / dev / test / holdout ...
    lang: str
    source: str = ""                # uzbek / cord / sroie / synthetic
    conditions: list[str] = field(default_factory=list)   # crumpled, shadow, tilted ...
    label: Receipt | None = None
