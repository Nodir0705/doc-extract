"""Disk cache for OCR output: rules change often, OCR results don't.

Key = engine name (every setting) + a hash of the engine SOURCE files + image path/size/mtime.
The source hash matters: changing the code of orient.py or postprocess.py does not change the
engine's name, and without it the cache would silently return output of the old code.
"""

import hashlib
import json
from pathlib import Path

from engines.base import OCRLine, OCRResult

CACHE_DIR = Path("results/ocr_cache")
ENGINE_SOURCES = ["engines/ppocr.py", "engines/orient.py", "engines/postprocess.py", "engines/base.py",
                  "engines/layout.py"]          # layout: the engine checks orientation on grouped rows


def _code_hash() -> str:
    h = hashlib.sha1()
    for f in ENGINE_SOURCES:
        h.update(Path(f).read_bytes())
    return h.hexdigest()[:12]


def _key(engine_name: str, image: Path) -> Path:
    st = image.stat()
    h = hashlib.sha1(f"{engine_name}|{_code_hash()}|{image.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()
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
