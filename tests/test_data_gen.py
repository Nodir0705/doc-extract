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
    clean, words, _ = render_receipt(receipt, lang, rng)
    photo, new_words = augment(clean, words, rng)
    h, w = photo.shape[:2]
    assert len(new_words) == len(words)                 # no word lost
    for word in new_words:
        for x, y in word["poly"]:
            assert -1 <= x <= w + 1 and -1 <= y <= h + 1


def test_rendered_text_contains_the_total():
    rng = random.Random(3)
    receipt = make_receipt(rng, Language.KO)
    _, words, segments = render_receipt(receipt, Language.KO, rng)
    text = " ".join(w["text"] for w in words)
    assert f"{int(receipt.total):,}" in text


def test_segments_join_their_words():
    rng = random.Random(5)
    receipt = make_receipt(rng, Language.UZ_LATN)
    _, words, segments = render_receipt(receipt, Language.UZ_LATN, rng)
    assert " ".join(s["text"] for s in segments).split() == [w["text"] for w in words]


def test_rot90_point_mapping_matches_numpy():
    # A single bright pixel must land exactly where our formula says after np.rot90.
    import numpy as np
    img = np.zeros((4, 6), np.uint8)          # H=4, W=6
    img[1, 4] = 255                           # pixel at x=4, y=1
    rot = np.rot90(img)
    y_new, x_new = map(int, np.argwhere(rot == 255)[0])
    # formula for pixel CENTERS: (x + .5, y + .5) -> (y + .5, W - (x + .5))
    assert (x_new + 0.5, y_new + 0.5) == (1 + 0.5, 6 - (4 + 0.5))


def test_some_samples_are_rotated():
    import numpy as np
    shapes = []
    for seed in range(20):
        rng = random.Random(seed)
        receipt = make_receipt(rng, Language.EN)
        clean, words, _ = render_receipt(receipt, Language.EN, rng)
        photo, _ = augment(clean, words, rng)
        shapes.append(photo.shape[0] < photo.shape[1])     # landscape = receipt turned sideways
    assert any(shapes) and not all(shapes)
