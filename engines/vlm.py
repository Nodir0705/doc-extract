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


def _load_image(path: Path, rotation: int = 0):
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
    scale = (MAX_PIXELS / (w * h)) ** 0.5
    if scale < 1:                                                      # the processors would shrink it anyway
        img = img.resize((max(28, int(w * scale)), max(28, int(h * scale))))
    return img


class _HF:
    model_id = ""
    name = ""

    def __init__(self, device: str = "cuda", vram_fraction: float | None = None):
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor
        if vram_fraction and device == "cuda":
            torch.cuda.set_per_process_memory_fraction(vram_fraction)
        dtype = torch.bfloat16 if device == "cuda" else torch.float32
        self.torch = torch
        self.processor = AutoProcessor.from_pretrained(self.model_id)
        self.model = AutoModelForImageTextToText.from_pretrained(self.model_id, dtype=dtype).to(device).eval()

    def generate(self, image, prompt: str, max_new_tokens: int = 2048, **proc_kwargs) -> str:
        messages = [{"role": "user", "content": [{"type": "image", "image": image}, {"type": "text", "text": prompt}]}]
        inputs = self.processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=True,
                                                    return_dict=True, return_tensors="pt", **proc_kwargs)
        inputs = inputs.to(self.model.device)
        with self.torch.inference_mode():
            # use_cache: PaddleOCR-VL ships with "use_cache": false, which re-reads the whole prompt
            # (about 1300 image tokens) for every new token: 6 min instead of seconds per receipt
            out = self.model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False, use_cache=True)
        return self.processor.decode(out[0][inputs["input_ids"].shape[-1]:], skip_special_tokens=True)

    def run(self, task: str, image: Path, rotation: int = 0) -> dict:
        path = cache_path(self.name, self.model_id, task, image, rotation)
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        t0 = time.perf_counter()
        raw = self.tasks[task](self, _load_image(Path(image), rotation))
        d = {"raw": raw, "latency_ms": (time.perf_counter() - t0) * 1000}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return d


def cache_path(name: str, model_id: str, task: str, image: Path, rotation: int = 0) -> Path:
    """Raw model output on disk, keyed by model + task + rotation + image, like engines/cache.py."""
    st = Path(image).stat()
    key = hashlib.sha1(f"{model_id}|{task}|rot{rotation}|{MAX_PIXELS}|{Path(image).resolve()}|{st.st_size}|"
                       f"{st.st_mtime_ns}".encode()).hexdigest()
    return CACHE_DIR / name / f"{key}.json"


def _spotting(m: "_HF", img) -> str:
    ip = m.processor.image_processor                 # transformers 5.17: min pixels live in .size
    size = {"shortest_edge": getattr(ip, "min_pixels", None) or (ip.size or {}).get("shortest_edge"),
            "longest_edge": 2048 * 28 * 28}
    return m.generate(img, "Spotting:", images_kwargs={"size": size})


class XiaomiOCR(_HF):
    model_id = "xiaomi-research/Xiaomi-OCR-0"
    name = "xiaomi-ocr-0"
    tasks = {"kie": lambda m, img: m.generate(img, KIE_PROMPT), "text": lambda m, img: m.generate(img, TEXT_PROMPT)}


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


def _json_block(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group())
    except json.JSONDecodeError:
        return {}


def kie_to_receipt(raw: str) -> Receipt:
    """Model JSON -> Receipt. Unparseable values become None (total: 0 = 'not found', as for the rules)."""
    d = _json_block(raw)
    s = lambda k: str(d.get(k) or "").strip()            # noqa: E731
    items = []
    for it in d.get("items") or []:
        if not isinstance(it, dict):
            continue
        total = parse_amount(str(it.get("total") or it.get("price") or ""))
        if total is not None:
            items.append(LineItem(name=str(it.get("name") or "?"), quantity=parse_amount(str(it.get("quantity") or "")),
                                  unit_price=parse_amount(str(it.get("price") or "")), total_price=total))
    tax = parse_amount(s("total_tax"))
    return Receipt(
        merchant_name=s("seller_name"),
        merchant_tax_id=digits_only(s("seller_tax_id")),
        receipt_number=digits_only(s("receipt_number")),
        date=parse_date(s("date")),
        items=items,
        tax=tax,
        total=parse_amount(s("total_amount")) or 0,
        payment_method=_payment(s("payment_method")),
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
