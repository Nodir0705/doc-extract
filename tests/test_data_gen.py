import random
from decimal import Decimal

import pytest

from data_gen.augment import augment
from data_gen.fake_data import make_receipt
from data_gen.render import format_money, render_receipt
from schemas.checks import check_document
from schemas.documents import Currency, Language


@pytest.mark.parametrize("lang", list(Language))
def test_generated_labels_are_consistent(lang):
    rng = random.Random(0)
    for _ in range(50):
        assert check_document(make_receipt(rng, lang)) == []


def test_same_seed_gives_same_sample():
    a = make_receipt(random.Random(7), Language.UZ_LATN)
    b = make_receipt(random.Random(7), Language.UZ_LATN)
    assert a == b


def test_korean_won_has_no_decimals():
    for style in range(4):
        assert format_money(Decimal("26400"), Currency.KRW, style) == "26,400"


@pytest.mark.parametrize("lang", list(Language))
def test_boxes_stay_inside_image_after_augment(lang):
    rng = random.Random(1)
    receipt = make_receipt(rng, lang)
    clean, words = render_receipt(receipt, lang, rng)
    photo, new_words = augment(clean, words, rng)
    h, w = photo.shape[:2]
    assert len(new_words) == len(words)                 # no word lost
    for word in new_words:
        for x, y in word["poly"]:
            assert -1 <= x <= w + 1 and -1 <= y <= h + 1


def test_rendered_text_contains_the_total():
    rng = random.Random(3)
    receipt = make_receipt(rng, Language.KO)
    _, words = render_receipt(receipt, Language.KO, rng)
    text = " ".join(w["text"] for w in words)
    assert f"{int(receipt.total):,}" in text
