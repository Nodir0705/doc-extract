"""Disk cache for OCR output: rules change often, OCR results don't.

Key = engine name (which encodes every setting) + image path + file size/mtime, so changing
the engine OR the image automatically invalidates the entry; stale results are never reused.
"""

import hashlib
import json
from pathlib import Path

from engines.base import OCRLine, OCRResult

CACHE_DIR = Path("results/ocr_cache")


def _key(engine_name: str, image: Path) -> Path:
    st = image.stat()
    h = hashlib.sha1(f"{engine_name}|{image.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()
    return CACHE_DIR / f"{h}.json"


def cached_read(engine, image: Path) -> OCRResult:
    path = _key(engine.name, Path(image))
    if path.exists():
        d = json.loads(path.read_text(encoding="utf-8"))
        return OCRResult(lines=[OCRLine(**l) for l in d["lines"]], latency_ms=d["latency_ms"], rotation=d["rotation"])
    out = engine.read_text(Path(image))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"lines": [vars(l) for l in out.lines], "latency_ms": out.latency_ms,
                                "rotation": out.rotation}, ensure_ascii=False))
    return out
