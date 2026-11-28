"""Text clean-up applied to raw OCR lines.

fix_mixed_script: the Cyrillic recognizer knows BOTH alphabets, so it sometimes mixes them
inside one word: "Фaйз" (Latin a in a Cyrillic word). The two a's look identical but are
different characters, so search, matching and dictionaries fail on them.

Rule, inside ONE word that mixes both scripts:
1. Letters WITHOUT a lookalike decide first: "ИHH" contains И, which has no Latin twin,
   so the word is Cyrillic -> "ИНН" (a plain majority vote would wrongly pick Latin, 2 vs 1).
2. Otherwise the majority script inside the word wins.
3. A tie ("кr" = 1 vs 1) is decided by the rest of the LINE: in "Сахар 1кr" the line is
   Cyrillic, so -> "1кг". With no context, the word is left alone.
Only letters with a true lookalike are ever changed.
"""

import re

_LATIN = "aeopcxykrAEKMHOPCTXB"
_CYRILLIC = "аеорсхукгАЕКМНОРСТХВ"         # same shapes in print, Cyrillic code points
LAT_TO_CYR = str.maketrans(_LATIN, _CYRILLIC)
CYR_TO_LAT = str.maketrans(_CYRILLIC, _LATIN)


def _is_cyr(ch: str) -> bool:
    return "Ѐ" <= ch <= "ӿ"          # the Cyrillic Unicode block


def _is_lat(ch: str) -> bool:
    return ch.isascii() and ch.isalpha()


def _script_counts(word: str) -> tuple[int, int]:
    return sum(map(_is_cyr, word)), sum(map(_is_lat, word))


def fix_mixed_script(text: str) -> str:
    line_cyr, line_lat = _script_counts(text)

    def fix(match: re.Match) -> str:
        word = match.group()
        cyr, lat = _script_counts(word)
        if cyr and lat:
            only_cyr = any(_is_cyr(ch) and ch not in _CYRILLIC for ch in word)   # e.g. И, Ж, ў, қ
            only_lat = any(_is_lat(ch) and ch not in _LATIN for ch in word)      # e.g. s, h, i, q
            if only_cyr and not only_lat:
                return word.translate(LAT_TO_CYR)
            if only_lat and not only_cyr:
                return word.translate(CYR_TO_LAT)
            if cyr > lat:
                return word.translate(LAT_TO_CYR)
            if lat > cyr:
                return word.translate(CYR_TO_LAT)
            rest_cyr, rest_lat = line_cyr - cyr, line_lat - lat          # tie: look at the line
            if rest_cyr > rest_lat:
                return word.translate(LAT_TO_CYR)
            if rest_lat > rest_cyr:
                return word.translate(CYR_TO_LAT)
        return word

    return re.sub(r"\S+", fix, text)
