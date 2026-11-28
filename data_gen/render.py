"""Step B: draw a Receipt object as a clean receipt image.

We draw with Pillow instead of HTML + a browser because we place every word
ourselves, so we know each word's exact bounding box. That gives us OCR
detection labels (word boxes) for free, on top of the JSON label.
"""

import datetime as dt
import os
import random
from dataclasses import dataclass, field
from decimal import Decimal

from PIL import Image, ImageDraw, ImageFont

from schemas.documents import Currency, Language, Receipt

DEFAULT_FONTS = [
    os.environ.get("DOC_FONT", ""),
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",           # macOS: Latin + Cyrillic + Hangul
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",         # Linux (fonts-noto-cjk)
]

LABELS = {
    Language.UZ_LATN: dict(total="JAMI", vat="Shu jumladan QQS", date="Sana", no="Chek №", tax_id="STIR",
                           thanks="Xaridingiz uchun rahmat!", cur="so'm"),
    Language.UZ_CYRL: dict(total="ЖАМИ", vat="Шу жумладан ҚҚС", date="Сана", no="Чек №", tax_id="СТИР",
                           thanks="Харидингиз учун раҳмат!", cur="сўм"),
    Language.RU: dict(total="ИТОГО", vat="в т.ч. НДС", date="Дата", no="Чек №", tax_id="ИНН",
                      thanks="Спасибо за покупку!", cur="сум"),
    Language.KO: dict(total="합계", vat="부가세", date="일시", no="영수증 번호", tax_id="사업자번호",
                      thanks="감사합니다", cur="원"),
    Language.EN: dict(total="TOTAL", vat="incl. VAT", date="Date", no="Receipt #", tax_id="Tax ID",
                      thanks="Thank you for shopping!", cur=""),
}

# Same date, many printed formats. The label is always ISO (YYYY-MM-DD):
# the model must learn to NORMALIZE, not just copy.
DATE_FORMATS = {
    Language.UZ_LATN: ["%d.%m.%Y", "%d/%m/%Y"],
    Language.UZ_CYRL: ["%d.%m.%Y"],
    Language.RU: ["%d.%m.%Y", "%d.%m.%y"],
    Language.KO: ["%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d"],
    Language.EN: ["%m/%d/%Y", "%d %b %Y"],
}


def format_money(value: Decimal, currency: Currency, style: int) -> str:
    """Print the same number in different real-world styles: 20 500 / 20,500 / 20500.00"""
    if currency == Currency.USD:
        s = f"{value:,.2f}"
        return f"${s}" if style % 2 else s
    n = int(value)
    if currency == Currency.KRW:
        return f"{n:,}"                         # Korean won: always 26,400 (no decimals)
    if style == 0:
        return f"{n:,}".replace(",", " ")       # 20 500  (common in UZ/RU)
    if style == 1:
        return f"{n:,}"                         # 20,500
    if style == 2:
        return f"{n:,.2f}".replace(",", " ").replace(".", ",")  # 20 500,00
    return f"{n:.2f}"                           # 20500.00


@dataclass
class Canvas:
    width: int
    font_path: str
    size: int
    ink: int
    margin: int = 24
    words: list[dict] = field(default_factory=list)
    segments: list[dict] = field(default_factory=list)   # one entry per drawn text run (a "line" for OCR)

    def __post_init__(self):
        self.img = Image.new("L", (self.width, 4000), 255)   # tall; cropped at the end
        self.draw = ImageDraw.Draw(self.img)
        self.font = ImageFont.truetype(self.font_path, self.size)
        self.big = ImageFont.truetype(self.font_path, int(self.size * 1.35))
        self.y = self.margin

    def _put(self, x: float, text: str, font, bold: bool) -> None:
        stroke = 1 if bold else 0
        self.draw.text((x, self.y), text, font=font, fill=self.ink, stroke_width=stroke, stroke_fill=self.ink)
        # Record a box for every word: offset = width of the text before this word.
        first_word = len(self.words)
        start = 0
        for word in text.split(" "):
            if word:
                offset = font.getlength(text[:start])
                l, t, r, b = font.getbbox(word, stroke_width=stroke)
                self.words.append({"text": word, "box": [round(x + offset + l), round(self.y + t),
                                                         round(x + offset + r), round(self.y + b)]})
            start += len(word) + 1
        # The whole run (e.g. "Sana: 09.09.2026 15:04") = union of its word boxes.
        boxes = [w["box"] for w in self.words[first_word:]]
        if boxes:
            self.segments.append({"text": text.strip(), "box": [min(b[0] for b in boxes), min(b[1] for b in boxes),
                                                                max(b[2] for b in boxes), max(b[3] for b in boxes)]})

    def line(self, text: str, align: str = "left", big: bool = False, bold: bool = False) -> None:
        font = self.big if big else self.font
        w = font.getlength(text)
        x = {"left": self.margin, "center": (self.width - w) / 2, "right": self.width - self.margin - w}[align]
        self._put(x, text, font, bold)
        self.newline(font)

    def row(self, left: str, right: str, big: bool = False, bold: bool = False) -> None:
        """Left text and right-aligned text on the same line (e.g. 'JAMI ....... 20 500')."""
        font = self.big if big else self.font
        self._put(self.margin, left, font, bold)
        self._put(self.width - self.margin - font.getlength(right), right, font, bold)
        self.newline(font)

    def separator(self) -> None:
        y = self.y + self.size // 2
        for x in range(self.margin, self.width - self.margin, 12):   # dashed line, not recorded as words
            self.draw.line([(x, y), (x + 6, y)], fill=self.ink, width=2)
        self.y += self.size + 4

    def newline(self, font) -> None:
        self.y += int(font.size * 1.35)

    def finish(self) -> Image.Image:
        return self.img.crop((0, 0, self.width, self.y + self.margin))


def find_font() -> str:
    for path in DEFAULT_FONTS:
        if path and os.path.exists(path):
            return path
    raise FileNotFoundError("No font with Latin+Cyrillic+Hangul found. Set DOC_FONT=/path/to/font.ttf")


def render_receipt(receipt: Receipt, lang: Language, rng: random.Random, font_path: str | None = None):
    """Return (PIL image, word boxes, segment boxes)."""
    L = LABELS[lang]
    cur = receipt.currency
    money_style = rng.randint(0, 3)
    money = lambda v: format_money(v, cur, money_style)  # noqa: E731

    c = Canvas(width=rng.choice([512, 576]), font_path=font_path or find_font(),
               size=rng.randint(19, 24), ink=rng.randint(0, 60))

    c.line(receipt.merchant_name, align="center", big=True, bold=True)
    if receipt.merchant_tax_id:
        tid = receipt.merchant_tax_id
        if lang == Language.KO:                               # Korean style: 123-45-67890
            tid = f"{tid[:3]}-{tid[3:5]}-{tid[5:]}"
        c.line(f"{L['tax_id']}: {tid}", align="center")
    when = dt.datetime.combine(receipt.date, dt.time(rng.randint(8, 22), rng.randint(0, 59)))
    c.line(f"{L['date']}: {when.strftime(rng.choice(DATE_FORMATS[lang]))} {when:%H:%M}")
    c.line(f"{L['no']} {rng.randint(1, 99999):05d}")
    c.separator()

    for item in receipt.items:
        if item.quantity == 1 and rng.random() < 0.5:
            c.row(item.name, money(item.total_price))         # compact style: one line
        else:
            c.line(item.name)
            c.row(f"  {item.quantity} x {money(item.unit_price)}", money(item.total_price))
    c.separator()

    if receipt.tax is not None:
        rate = {Currency.UZS: "12%", Currency.KRW: "10%", Currency.USD: "8%"}[cur]
        c.row(f"{L['vat']} {rate}", money(receipt.tax))
    total = money(receipt.total) + (f" {L['cur']}" if L["cur"] and rng.random() < 0.5 else "")
    c.row(L["total"], total, big=True, bold=True)
    c.separator()
    c.line(L["thanks"], align="center")

    return c.finish(), c.words, c.segments
