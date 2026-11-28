"""Step A: generate the LABEL first, as a schema object.

Key idea: we create the correct answer (a Receipt) first, then draw it as an
image. So every image comes with a perfect label for free - no manual annotation.
"""

import datetime as dt
import random
from decimal import ROUND_HALF_UP, Decimal

from schemas.documents import Currency, Language, LineItem, Receipt

# Fictional shop names (never use real brands: the dataset will be public).
MERCHANTS = {
    Language.UZ_LATN: ["Baraka Market", "Oila Savdo", "Navro'z Supermarket", "Do'stlik Oziq-ovqat", "Bog'ishamol Savdo"],
    Language.UZ_CYRL: ["Барака Маркет", "Оила Савдо", "Наврўз Супермаркет", "Дўстлик Озиқ-овқат", "Боғишамол Савдо"],
    Language.RU: ["Продукты 24", "Семейный Маркет", "Гастроном Восток", "Минимаркет Радуга"],
    Language.KO: ["행복마트", "우리동네편의점", "한빛슈퍼", "푸른마트"],
    Language.EN: ["Fresh Corner Market", "Daily Goods Store", "Green Basket", "City Mini Mart"],
}

# (name, min_price, max_price) in the currency of that language.
PRODUCTS = {
    Language.UZ_LATN: [("Non", 3000, 5000), ("Sut 1L", 11000, 15000), ("Tuxum 10 dona", 14000, 20000),
                       ("Guruch 1kg", 16000, 24000), ("Go'sht 1kg", 85000, 110000), ("Choy ko'k", 9000, 18000),
                       ("Shakar 1kg", 12000, 15000), ("Kartoshka 1kg", 5000, 8000), ("Pomidor 1kg", 10000, 25000),
                       ("Qatiq 0.5L", 7000, 10000), ("Yog' 1L", 22000, 30000), ("Olma 1kg", 12000, 20000)],
    Language.UZ_CYRL: [("Нон", 3000, 5000), ("Сут 1Л", 11000, 15000), ("Тухум 10 дона", 14000, 20000),
                       ("Гуруч 1кг", 16000, 24000), ("Гўшт 1кг", 85000, 110000), ("Чой кўк", 9000, 18000),
                       ("Шакар 1кг", 12000, 15000), ("Картошка 1кг", 5000, 8000), ("Помидор 1кг", 10000, 25000),
                       ("Қатиқ 0.5Л", 7000, 10000), ("Ёғ 1Л", 22000, 30000), ("Олма 1кг", 12000, 20000)],
    Language.RU: [("Хлеб", 3000, 5000), ("Молоко 1л", 11000, 15000), ("Яйца 10 шт", 14000, 20000),
                  ("Рис 1кг", 16000, 24000), ("Говядина 1кг", 85000, 110000), ("Чай зелёный", 9000, 18000),
                  ("Сахар 1кг", 12000, 15000), ("Картофель 1кг", 5000, 8000), ("Кефир 0.5л", 7000, 10000)],
    Language.KO: [("우유 1L", 2500, 3500), ("라면", 900, 1500), ("생수 2L", 1000, 1800), ("김밥", 2500, 4500),
                  ("계란 10구", 3500, 6500), ("커피", 1500, 4500), ("과자", 1200, 3000), ("두부", 1500, 2500),
                  ("사과 1kg", 6000, 12000), ("햇반", 1500, 2200)],
    Language.EN: [("Bread", 2, 5), ("Milk 1L", 2, 4), ("Eggs 12pk", 3, 7), ("Rice 1kg", 2, 5),
                  ("Coffee", 4, 12), ("Apples 1kg", 3, 6), ("Water 2L", 1, 3), ("Cheese", 4, 9)],
}

CURRENCY = {
    Language.UZ_LATN: Currency.UZS, Language.UZ_CYRL: Currency.UZS, Language.RU: Currency.UZS,
    Language.KO: Currency.KRW, Language.EN: Currency.USD,
}

VAT_RATE = {Currency.UZS: Decimal("0.12"), Currency.KRW: Decimal("0.10"), Currency.USD: Decimal("0.08")}


def _price(rng: random.Random, lo: int, hi: int, currency: Currency) -> Decimal:
    if currency == Currency.USD:
        return Decimal(rng.randint(lo * 100, hi * 100)) / 100           # cents: 3.49
    step = 500 if currency == Currency.UZS else 100                      # 12 500 soʻm, 2 300 won
    return Decimal(rng.randint(lo // step, hi // step) * step)


def _quantize(value: Decimal, currency: Currency) -> Decimal:
    exp = Decimal("0.01") if currency == Currency.USD else Decimal("1")
    return value.quantize(exp, rounding=ROUND_HALF_UP)


def make_receipt(rng: random.Random, lang: Language) -> Receipt:
    currency = CURRENCY[lang]
    items = []
    for name, lo, hi in rng.sample(PRODUCTS[lang], k=rng.randint(1, min(8, len(PRODUCTS[lang])))):
        qty = Decimal(rng.choice([1, 1, 1, 2, 2, 3]))
        unit = _price(rng, lo, hi, currency)
        items.append(LineItem(name=name, quantity=qty, unit_price=unit, total_price=qty * unit))

    total = sum((i.total_price for i in items), Decimal("0"))
    rate = VAT_RATE[currency]
    vat_included = _quantize(total * rate / (1 + rate), currency)   # VAT already inside total

    has_tax_id = rng.random() < 0.8
    tax_id_len = 10 if lang == Language.KO else 9
    return Receipt(
        merchant_name=rng.choice(MERCHANTS[lang]),
        merchant_tax_id="".join(str(rng.randint(0, 9)) for _ in range(tax_id_len)) if has_tax_id else None,
        date=dt.date(2026, 1, 1) + dt.timedelta(days=rng.randint(0, 364)),
        items=items,
        subtotal=None,
        tax=vat_included if rng.random() < 0.85 else None,
        total=total,
        currency=currency,
    )
