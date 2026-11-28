import pytest

from engines.postprocess import fix_mixed_script


@pytest.mark.parametrize("raw, fixed", [
    ("KFC Фaйз", "KFC Файз"),              # real OCR output from receipt r30_a (Latin a inside Cyrillic)
    ("Moлоко 1л", "Молоко 1л"),            # Latin M, o in a Cyrillic word
    ("Sut 1L", "Sut 1L"),                  # pure Latin: untouched
    ("ИТОГО 20 500", "ИТОГО 20 500"),      # pure Cyrillic: untouched
    ("Kaтик", "Катик"),                    # 3 Cyrillic vs 2 Latin -> Cyrillic
    ("ab", "ab"),
    ("aб", "aб"),                          # tie (1 vs 1): ambiguous, leave alone
])
def test_fix_mixed_script(raw, fixed):
    assert fix_mixed_script(raw) == fixed


def test_fixed_word_is_pure_cyrillic():
    out = fix_mixed_script("Фaйз")
    assert all("Ѐ" <= ch <= "ӿ" for ch in out)
