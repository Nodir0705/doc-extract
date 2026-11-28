"""Text clean-up applied to raw OCR lines.

fix_mixed_script: the Cyrillic recognizer knows BOTH alphabets, so it sometimes mixes them
inside one word: "Фaйз" (Latin a in a Cyrillic word). The two a's look identical but are
different characters, so search, matching and dictionaries fail on them.

Rule: inside ONE word, if letters of both scripts appear, convert lookalike letters of the
minority script into the majority script. Only letters that have a true lookalike are touched;
a tie (equal counts) is left alone because we cannot tell which script was meant.
"""

import re

_LATIN = "aeopcxyAEKMHOPCTXB"
_CYRILLIC = "аеорсхуАЕКМНОРСТХВ"           # same shapes, Cyrillic code points
LAT_TO_CYR = str.maketrans(_LATIN, _CYRILLIC)
CYR_TO_LAT = str.maketrans(_CYRILLIC, _LATIN)


def _script_counts(word: str) -> tuple[int, int]:
    cyr = sum("Ѐ" <= ch <= "ӿ" for ch in word)
    lat = sum(ch.isascii() and ch.isalpha() for ch in word)
    return cyr, lat


def fix_mixed_script(text: str) -> str:
    def fix(match: re.Match) -> str:
        word = match.group()
        cyr, lat = _script_counts(word)
        if cyr and lat:
            if cyr > lat:
                return word.translate(LAT_TO_CYR)
            if lat > cyr:
                return word.translate(CYR_TO_LAT)
        return word

    return re.sub(r"\S+", fix, text)
