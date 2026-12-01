"""Output schemas: the contract between every engine, the API and the evaluator.

Every engine (PaddleOCR, VLM, fine-tuned VLM) must return one of these models.
Because they all share one format, we can compare them fairly.
"""

import datetime as dt
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field


class Language(str, Enum):
    UZ_LATN = "uz-Latn"   # Uzbek, Latin script
    UZ_CYRL = "uz-Cyrl"   # Uzbek, Cyrillic script
    RU = "ru"
    KO = "ko"
    EN = "en"


class Currency(str, Enum):
    UZS = "UZS"
    KRW = "KRW"
    USD = "USD"
    RUB = "RUB"
    IDR = "IDR"   # Indonesian rupiah (CORD dataset)
    MYR = "MYR"   # Malaysian ringgit (SROIE dataset)


TAX_ID_DESCRIPTION = (
    "Tax ID, digits only. Uzbekistan: STIR (9 digits, company) or PINFL (14 digits, "
    "individual entrepreneur). Korea: business registration number (10 digits)."
)


class LineItem(BaseModel):
    name: str = Field(description="Product or service name exactly as printed")
    quantity: Decimal | None = Field(default=None, description="Quantity, e.g. 2 or 1.5")
    unit_price: Decimal | None = Field(default=None, description="Price for one unit")
    total_price: Decimal = Field(description="Line total as printed")


class Party(BaseModel):
    name: str = Field(description="Company or person name")
    tax_id: str | None = Field(
        default=None,
        description=TAX_ID_DESCRIPTION,
    )
    address: str | None = None


class PaymentMethod(str, Enum):
    CASH = "cash"
    CARD = "card"
    MIXED = "mixed"


class FiscalInfo(BaseModel):
    """Uzbek fiscal receipt fields (printed + inside the ofd.soliq.uz QR code)."""
    fiscal_module: str | None = Field(default=None, description="Fiscal module ID, e.g. NA000000006920")
    fiscal_sign: str | None = Field(default=None, description="Fiscal sign, 12 digits")
    qr_url: str | None = None


class Receipt(BaseModel):
    merchant_name: str = Field(description="Legal name of the seller as registered for tax "
                                           "(e.g. 'FAST FOOD SYSTEM MCHJ'); for synthetic receipts, the printed name")
    merchant_brand: str | None = Field(default=None, description="Brand customers see, usually the top line "
                                                                  "(e.g. 'BURGER KING')")
    merchant_tax_id: str | None = Field(default=None, description=TAX_ID_DESCRIPTION)
    merchant_address: str | None = None
    receipt_number: str | None = Field(default=None, description="FISCAL receipt number registered with the tax "
                                                                 "office (also in the soliq.uz QR link), not the "
                                                                 "shop's own counter")
    date: dt.date | None = Field(default=None, description="Purchase date, ISO format YYYY-MM-DD")
    time: dt.time | None = Field(default=None, description="Purchase time, HH:MM[:SS]")
    items: list[LineItem] = Field(default_factory=list)
    subtotal: Decimal | None = None
    tax: Decimal | None = Field(default=None, description="VAT / QQS amount")
    service_charge: Decimal | None = Field(default=None, description="Service charge (restaurants)")
    discount: Decimal | None = Field(default=None, description="Total discount as a POSITIVE number")
    total: Decimal = Field(description="Final amount paid")
    currency: Currency | None = None
    payment_method: PaymentMethod | None = None
    fiscal: FiscalInfo | None = None


class Invoice(BaseModel):
    invoice_number: str
    invoice_date: dt.date | None = None
    seller: Party
    buyer: Party
    items: list[LineItem] = Field(default_factory=list)
    subtotal: Decimal | None = None
    vat_amount: Decimal | None = None
    total: Decimal
    currency: Currency | None = None
