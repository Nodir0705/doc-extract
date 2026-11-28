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


class LineItem(BaseModel):
    name: str = Field(description="Product or service name exactly as printed")
    quantity: Decimal | None = Field(default=None, description="Quantity, e.g. 2 or 1.5")
    unit_price: Decimal | None = Field(default=None, description="Price for one unit")
    total_price: Decimal = Field(description="Line total as printed")


class Party(BaseModel):
    name: str = Field(description="Company or person name")
    tax_id: str | None = Field(
        default=None,
        description="Tax ID: Uzbek STIR/INN (9 digits) or Korean business number (10 digits)",
    )
    address: str | None = None


class Receipt(BaseModel):
    merchant_name: str
    merchant_tax_id: str | None = None
    date: dt.date | None = Field(default=None, description="Purchase date, ISO format YYYY-MM-DD")
    items: list[LineItem] = Field(default_factory=list)
    subtotal: Decimal | None = None
    tax: Decimal | None = Field(default=None, description="VAT / QQS amount")
    total: Decimal = Field(description="Final amount paid")
    currency: Currency | None = None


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
