"""Uzbek fiscal QR code: the machine-readable copy of a receipt's fiscal fields.

Every Uzbek online cash register prints a QR code with the tax authority's check link:

    https://ofd.soliq.uz/check?t=<fiscal module>&r=<receipt number>&c=<YYYYMMDDhhmmss>&s=<fiscal sign>

When the code decodes, these four fields are exact (a QR code carries its own error correction), so
they replace what the rules read from the printed text. When it does not decode, the printed text is
all we have. The link carries no total, VAT, tax ID or items. Production apps fetch those from the
check page; this project stays offline.

Uzbek dev photos (72), zxing-cpp at four scales and two binarizers:
- decoded 32, and all 32 agree with the labels on receipt number, fiscal sign and date;
- this fixes 5 receipt numbers, 1 fiscal sign and 2 dates that the rules got wrong.
OpenCV's WeChat detector decoded 35 at 5 s/photo (zxing takes 0.1 s), so zxing alone is used.
"""

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from schemas.documents import FiscalInfo, Receipt

CACHE_DIR = Path("results/qr_cache")
SCALES = (1.0, 0.5, 0.25, 0.75)       # phone photos are large; a QR code may decode only downscaled


@dataclass
class FiscalQR:
    url: str
    fiscal_module: str | None
    receipt_number: str | None
    when: dt.datetime | None
    fiscal_sign: str | None


def parse_url(text: str) -> FiscalQR | None:
    """The fiscal fields of a soliq.uz check link, or None for any other QR content."""
    u = urlparse(text.strip())
    if not (u.hostname or "").endswith("soliq.uz"):
        return None
    q = {k: v[0].strip() for k, v in parse_qs(u.query).items() if v and v[0].strip()}
    if "r" not in q and "s" not in q:
        return None
    when = None
    c = q.get("c", "")
    if len(c) >= 8 and c[:14].isdigit():
        try:
            when = dt.datetime.strptime(c[:14], "%Y%m%d%H%M%S") if len(c) >= 14 else dt.datetime.strptime(c[:8], "%Y%m%d")
        except ValueError:
            when = None
    return FiscalQR(url=text.strip(), fiscal_module=q.get("t"), receipt_number=q.get("r"), when=when,
                    fiscal_sign=q.get("s"))


def decode(image: Path) -> FiscalQR | None:
    """Decode the fiscal QR code of a photo: several scales and two binarizers, first soliq.uz link wins."""
    import zxingcpp
    from PIL import Image, ImageOps

    im = ImageOps.exif_transpose(Image.open(image)).convert("L")
    for s in SCALES:
        x = im if s == 1.0 else im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
        for b in (zxingcpp.Binarizer.LocalAverage, zxingcpp.Binarizer.GlobalHistogram):
            for r in zxingcpp.read_barcodes(x, formats=zxingcpp.BarcodeFormat.QRCode, try_rotate=True,
                                            try_downscale=True, binarizer=b):
                qr = parse_url(r.text)
                if qr:
                    return qr
    return None


def _key(image: Path) -> Path:
    st = image.stat()
    src = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]
    h = hashlib.sha1(f"{src}|{image.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()
    return CACHE_DIR / f"{h}.json"


def cached_decode(image: Path) -> FiscalQR | None:
    """decode() with a disk cache keyed by this module's source and the image file."""
    path = _key(Path(image))
    if path.exists():
        d = json.loads(path.read_text(encoding="utf-8"))
        if d is None:
            return None
        d["when"] = dt.datetime.fromisoformat(d["when"]) if d["when"] else None
        return FiscalQR(**d)
    qr = decode(Path(image))
    path.parent.mkdir(parents=True, exist_ok=True)
    d = None if qr is None else {**asdict(qr), "when": qr.when.isoformat() if qr.when else None}
    path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return qr


def apply(receipt: Receipt, qr: FiscalQR | None) -> Receipt:
    """The receipt with its fiscal fields taken from the QR code (they override the printed text)."""
    if qr is None:
        return receipt
    out = receipt.model_copy(deep=True)
    if qr.receipt_number:
        out.receipt_number = qr.receipt_number
    if qr.when:
        out.date, out.time = qr.when.date(), qr.when.time()
    fiscal = out.fiscal or FiscalInfo()
    out.fiscal = FiscalInfo(fiscal_module=qr.fiscal_module or fiscal.fiscal_module,
                            fiscal_sign=qr.fiscal_sign or fiscal.fiscal_sign, qr_url=qr.url)
    return out
