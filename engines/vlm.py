"""OCR vision-language models behind the project's two contracts (see engines/base.py).

    XiaomiOCR    xiaomi-research/Xiaomi-OCR-0   (0.87B, Qwen3.5-0.8B base, Apache-2.0, released 2026-09-30)
                 extract(image) -> Receipt  : its key-information prompt with our fields as a JSON schema
                 read_text(image) -> lines  : "Extract the text in the image." (plain text, no boxes)
    PaddleOCRVL  PaddlePaddle/PaddleOCR-VL-1.6  (0.96B, Apache-2.0, released 2026-05-28)
                 read_text(image) -> lines  : "Spotting:" (text + boxes), then OUR layout + rules

Both run with `transformers` (>= 5) on a GPU; torch and transformers are NOT project dependencies
(they live in a separate venv), so they are imported lazily. Prompts are the ones on the model cards.

Contamination: the Xiaomi-OCR-0 card shows a SROIE receipt as its extraction example, and CORD is a
standard training set, so SROIE/CORD scores of these models may be inflated. The Uzbek receipts were
published in November 2026, after both models were released.
"""

import hashlib
import json
from decimal import Decimal
import re
import time
from pathlib import Path

from engines.base import OCRLine, OCRResult
from schemas.documents import FiscalInfo, LineItem, PaymentMethod, Receipt
from schemas.normalize import digits_only, parse_amount, parse_date

CACHE_DIR = Path("results/vlm_cache")
MAX_PIXELS = 1280 * 28 * 28          # ~1M pixels, the PaddleOCR-VL default for OCR

KIE_SCHEMA = {
    "seller_name": "", "seller_tax_id": "", "receipt_number": "", "date": "", "time": "",
    "items": [{"name": "", "quantity": "", "price": "", "total": ""}],
    "total_amount": "", "total_tax": "", "payment_method": "", "fiscal_sign": "",
}
KIE_PROMPT = ("Extract key information in the image\n\nPlease output the key information in JSON format "
              "according to the following schema:\n" + json.dumps(KIE_SCHEMA, indent=4))
TEXT_PROMPT = "Extract the text in the image."
# v2: the same fields, each with a short hint naming the labels printed on UZ / RU / EN receipts,
# and "as printed" for numbers and dates (v1 normalised dates and swapped day and month).
KIE2_SCHEMA = {
    "seller_name": "shop or company name printed at the top",
    "seller_tax_id": "seller tax number: STIR, INN, JSHSHR, TIN or GST ID",
    "receipt_number": "receipt number: Chek raqami, Check No, Чек №",
    "date": "date as printed",
    "time": "time as printed",
    "items": [{"name": "", "quantity": "", "price": "", "total": ""}],
    "total_amount": "total amount to pay",
    "total_tax": "VAT amount: QQS, НДС, VAT, GST or Tax",
    "payment_method": "cash or card",
    "fiscal_sign": "fiscal sign: Fiskal belgi, FP, ФП",
}
# v3: hints in the KEYS (the model copies hints placed in values back as answers), empty values as on
# the model card; payment asked as the two amounts printed (cash, card) instead of a method word.
KIE3_SCHEMA = {
    "seller_name": "",
    "seller_tax_id (STIR / INN / JSHSHR / GST ID)": "",
    "receipt_number (Chek raqami / Check No / Чек №)": "",
    "date": "",
    "time": "",
    "items": [{"name": "", "quantity": "", "price": "", "total": ""}],
    "total_amount": "",
    "vat_amount (QQS / НДС / VAT / GST / Tax)": "",
    "paid_cash (Naqd / Наличные / Cash)": "",
    "paid_card (Naqdsiz / Karta / Card)": "",
    "fiscal_sign (Fiskal belgi / ФП)": "",
}
# v4: v3 with the item list LAST. A long or looping item list used to hit the token cap before
# total, VAT, payment and fiscal sign were written (7 of 72 Uzbek dev outputs could not be parsed).
KIE4_SCHEMA = {k: v for k, v in KIE3_SCHEMA.items() if k != "items"} | {"items": KIE3_SCHEMA["items"]}
KIE4_PROMPT = ("Extract key information in the image\n\nPlease output the key information in JSON format "
               "according to the following schema. Copy numbers and dates exactly as printed; leave a field "
               "empty if it is not printed:\n" + json.dumps(KIE4_SCHEMA, indent=4, ensure_ascii=False))
KIE3_PROMPT = ("Extract key information in the image\n\nPlease output the key information in JSON format "
               "according to the following schema. Copy numbers and dates exactly as printed; leave a field "
               "empty if it is not printed:\n" + json.dumps(KIE3_SCHEMA, indent=4, ensure_ascii=False))
KIE2_PROMPT = ("Extract key information in the image\n\nPlease output the key information in JSON format "
               "according to the following schema. Copy numbers and dates exactly as printed; leave a field "
               "empty if it is not printed:\n" + json.dumps(KIE2_SCHEMA, indent=4, ensure_ascii=False))


def _load_image(path: Path, rotation: int = 0, max_pixels: int = MAX_PIXELS):
    """Photo as the VLM sees it: EXIF orientation applied (like cv2.imread), turned clockwise by
    `rotation` (the page orientation PP-OCR's orient step chose, so every engine reads the same
    upright page), and downscaled to about MAX_PIXELS."""
    import cv2
    from PIL import Image
    arr = cv2.imread(str(path))
    for _ in range((rotation // 90) % 4):
        arr = cv2.rotate(arr, cv2.ROTATE_90_CLOCKWISE)
    img = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB))
    w, h = img.size
    scale = (max_pixels / (w * h)) ** 0.5
    if scale < 1:                                                      # the processors would shrink it anyway
        img = img.resize((max(28, int(w * scale)), max(28, int(h * scale))))
    return img


class _HF:
    model_id = ""
    name = ""

    def __init__(self, device: str = "cuda", vram_fraction: float | None = None, max_pixels: int = MAX_PIXELS):
        self.max_pixels = max_pixels
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor
        if vram_fraction and device == "cuda":
            torch.cuda.set_per_process_memory_fraction(vram_fraction)
        dtype = torch.bfloat16 if device == "cuda" else torch.float32
        self.torch = torch
        self.processor = AutoProcessor.from_pretrained(self.model_id)
        self.model = AutoModelForImageTextToText.from_pretrained(self.model_id, dtype=dtype).to(device).eval()

    def generate(self, image, prompt: str, max_new_tokens: int = 4096, gen_kwargs: dict | None = None,
                 **proc_kwargs) -> str:
        messages = [{"role": "user", "content": [{"type": "image", "image": image}, {"type": "text", "text": prompt}]}]
        inputs = self.processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=True,
                                                    return_dict=True, return_tensors="pt", **proc_kwargs)
        inputs = inputs.to(self.model.device)
        with self.torch.inference_mode():
            # use_cache: PaddleOCR-VL ships with "use_cache": false, which re-reads the whole prompt
            # (about 1300 image tokens) for every new token: 6 min instead of seconds per receipt
            out = self.model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False, use_cache=True,
                                      **(gen_kwargs or {}))
        return self.processor.decode(out[0][inputs["input_ids"].shape[-1]:], skip_special_tokens=True)

    def run(self, task: str, image: Path, rotation: int = 0) -> dict:
        path = cache_path(self.name, self.model_id, task, image, rotation, self.max_pixels)
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        t0 = time.perf_counter()
        raw = self.tasks[task](self, _load_image(Path(image), rotation, self.max_pixels))
        d = {"raw": raw, "latency_ms": (time.perf_counter() - t0) * 1000}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return d


def cache_path(name: str, model_id: str, task: str, image: Path, rotation: int = 0,
               max_pixels: int = MAX_PIXELS) -> Path:
    """Raw model output on disk, keyed by model + task + rotation + resolution + image."""
    st = Path(image).stat()
    key = hashlib.sha1(f"{model_id}|{task}|rot{rotation}|{max_pixels}|{Path(image).resolve()}|{st.st_size}|"
                       f"{st.st_mtime_ns}".encode()).hexdigest()
    return CACHE_DIR / name / f"{key}.json"


def _spotting(m: "_HF", img) -> str:
    ip = m.processor.image_processor                 # transformers 5.17: min pixels live in .size
    size = {"shortest_edge": getattr(ip, "min_pixels", None) or (ip.size or {}).get("shortest_edge"),
            "longest_edge": max(m.max_pixels, 2048 * 28 * 28)}
    # no 30-token span may repeat: stops greedy loops ("n1n1n1...", one line 683 times; 13 of 72 Uzbek
    # dev photos) and cannot touch normal output, where every line carries different box tokens
    return m.generate(img, "Spotting:", gen_kwargs={"no_repeat_ngram_size": 30}, images_kwargs={"size": size})


class XiaomiOCR(_HF):
    model_id = "xiaomi-research/Xiaomi-OCR-0"
    name = "xiaomi-ocr-0"
    tasks = {"kie": lambda m, img: m.generate(img, KIE_PROMPT), "kie2": lambda m, img: m.generate(img, KIE2_PROMPT),
             "kie3": lambda m, img: m.generate(img, KIE3_PROMPT),
             "kie4": lambda m, img: m.generate(img, KIE4_PROMPT),
             "text": lambda m, img: m.generate(img, TEXT_PROMPT)}


class PaddleOCRVL(_HF):
    model_id = "PaddlePaddle/PaddleOCR-VL-1.6"
    name = "paddleocr-vl-1.6"
    tasks = {"spotting": _spotting, "ocr": lambda m, img: m.generate(img, "OCR:")}


MODELS = {"xiaomi": XiaomiOCR, "paddle": PaddleOCRVL}


# ------------------------------------------------------------------ parsing model output (no torch needed)

_PAYMENT = {"card": ("card", "karta", "naqdsiz", "humo", "uzcard", "visa", "master", "debit", "credit", "карт",
                     "безнал", "terminal", "bank"),
            "cash": ("cash", "naqd", "налич", "tunai")}


def _payment(text: str) -> PaymentMethod | None:
    t = (text or "").lower()
    card = any(w in t for w in _PAYMENT["card"])
    cash = any(w in t for w in _PAYMENT["cash"]) and "naqdsiz" not in t
    if card and cash:
        return PaymentMethod.MIXED
    return PaymentMethod.CARD if card else PaymentMethod.CASH if cash else None


_ITEM = re.compile(r'\{\s*"name"\s*:\s*"([^"]*)"\s*,\s*"quantity"\s*:\s*"([^"]*)"\s*,\s*"price"\s*:\s*"([^"]*)"'
                   r'\s*,\s*"total"\s*:\s*"([^"]*)"\s*\}')


def _json_block(raw: str) -> dict:
    """The JSON object in the model output. If it was cut off (token cap) or is malformed, recover
    the top-level "key": "value" pairs and the complete item objects instead of giving up."""
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            pass
    d: dict = {}
    for k, v in re.findall(r'"([^"]+)"\s*:\s*"([^"]*)"', raw):
        if k not in ("name", "quantity", "price", "total") and k not in d:
            d[k] = v
    items = [{"name": a, "quantity": b, "price": c, "total": e} for a, b, c, e in _ITEM.findall(raw)]
    if items:
        d["items"] = items
    return d


def _paid_by(d: dict, total) -> tuple[bool, bool]:
    """(paid by cash, paid by card) from the v3/v4 'paid_*' keys, whatever the model did to them.
    The key name decides cash or card. Card evidence: a positive amount, or words such as
    "UZCARD", "Shaxsiy karta" or a masked card number. The model often copies the total into BOTH
    fields, so it is a mixed payment only when the two amounts add up to the total."""
    amounts = {"cash": Decimal(0), "card": Decimal(0)}
    card_words = False
    for k, v in d.items():
        if not isinstance(k, str) or not k.lower().startswith("paid"):
            continue
        v = str(v or "").strip()
        name, _, hint = k.lower().partition(" (")
        way = "card" if "card" in name or ("cash" not in name and re.search(r"naqdsiz|card|karta", hint)) else "cash"
        amount = parse_amount(v) if re.fullmatch(r"[\d\s.,'’]*(?:uzs|so'?m|сум)?", v.lower()) else None
        if amount:
            amounts[way] = max(amounts[way], amount)
        elif way == "card" and re.search(r"[A-Za-z*]", v):
            card_words = True
    cash, card = amounts["cash"] > 0, amounts["card"] > 0 or card_words
    if cash and card and not (total and amounts["card"] and abs(amounts["cash"] + amounts["card"] - total)
                              <= Decimal("0.01") * total):
        return False, True                         # the total copied into both fields: not a split payment
    return cash, card


def kie_to_receipt(raw: str) -> Receipt:
    """Model JSON -> Receipt. Unparseable values become None (total: 0 = 'not found', as for the rules)."""
    d = _json_block(raw)
    hints = {v for v in KIE2_SCHEMA.values() if isinstance(v, str) and v}

    def s(k: str) -> str:
        """Value of key k. v3 keys carry hints ("seller_tax_id (STIR / INN ...)") and the model
        copies them imperfectly ("paid_cad (Naqd / / Cash)"), so match the part before " (" loosely."""
        from difflib import SequenceMatcher
        keys = [x for x in d if isinstance(x, str)]
        key = next((x for x in keys if x.split(" (")[0] == k), None) or \
            next((x for x in keys if SequenceMatcher(None, x.split(" (")[0], k).ratio() >= 0.85), k)
        v = str(d.get(key) or "").strip()
        return "" if v in hints else v
    items = []
    for it in d.get("items") or []:
        if not isinstance(it, dict):
            continue
        total = parse_amount(str(it.get("total") or it.get("price") or ""))
        if total is not None:
            items.append(LineItem(name=str(it.get("name") or "?"), quantity=parse_amount(str(it.get("quantity") or "")),
                                  unit_price=parse_amount(str(it.get("price") or "")), total_price=total))
    tax = parse_amount(s("total_tax") or s("vat_amount"))
    cash, card = _paid_by(d, parse_amount(s("total_amount")))
    payment = (PaymentMethod.MIXED if cash and card else PaymentMethod.CARD if card else
               PaymentMethod.CASH if cash else _payment(s("payment_method")))
    return Receipt(
        merchant_name=s("seller_name"),
        merchant_tax_id=digits_only(s("seller_tax_id")),
        receipt_number=digits_only(s("receipt_number")),
        date=parse_date(s("date")),
        items=items,
        tax=tax,
        total=parse_amount(s("total_amount")) or 0,
        payment_method=payment,
        fiscal=FiscalInfo(fiscal_sign=digits_only(s("fiscal_sign"))) if s("fiscal_sign") else None,
    )


def text_to_lines(raw: str) -> list[OCRLine]:
    """Plain text -> one OCRLine per text line, stacked boxes (so each line becomes one row)."""
    lines = []
    for i, t in enumerate(x.strip() for x in raw.splitlines()):
        if t:
            y = 30 * len(lines)
            lines.append(OCRLine(t, [[0, y], [600, y], [600, y + 20], [0, y + 20]], 1.0, model="vlm-text"))
    return lines


_LOC = re.compile(r"<\|LOC_(\d+)\|>")


def spotting_to_lines(raw: str) -> list[OCRLine]:
    """PaddleOCR-VL 'Spotting:' output: one line per text line, the text followed by 8 <|LOC_n|>
    tokens = the 4 corners (x, y) clockwise from top-left on a 0-1000 grid of the image.
    The grid is enough for layout.py, which only compares positions within one page."""
    lines = []
    for piece in raw.splitlines():
        locs = [int(v) for v in _LOC.findall(piece)]
        text = _LOC.sub("", piece).strip()
        if text and len(locs) >= 8:
            x = locs[:8:2]
            y = locs[1:8:2]
            lines.append(OCRLine(text, [[x[i], y[i]] for i in range(4)], 1.0, model="paddleocr-vl"))
    return lines


def fill_missing(rules: Receipt, vlm: Receipt) -> Receipt:
    """Hybrid: keep every field the rules found; take the VLM's value only where the rules found
    nothing (empty name, no ID, no date, total 0, no items...). Rules first because on dev they
    are right more often wherever they answer at all."""
    r = rules.model_copy()
    for f in ("merchant_name", "merchant_tax_id", "receipt_number", "date", "time", "tax", "payment_method"):
        if getattr(r, f) in (None, "") and getattr(vlm, f) not in (None, ""):
            setattr(r, f, getattr(vlm, f))
    if not r.total and vlm.total:
        r.total = vlm.total
    if not r.items and vlm.items:
        r.items = vlm.items
    if (r.fiscal is None or not r.fiscal.fiscal_sign) and vlm.fiscal and vlm.fiscal.fiscal_sign:
        r.fiscal = FiscalInfo(fiscal_module=r.fiscal.fiscal_module if r.fiscal else None,
                              fiscal_sign=vlm.fiscal.fiscal_sign)
    return r
