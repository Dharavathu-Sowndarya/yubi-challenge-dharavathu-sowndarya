"""Text normalisation for speech-to-text (ASR) transcripts.

ASR output is messy: digits may be spoken ("four one one one"), repeated ("double five"),
cased randomly, or contain unicode look-alikes. Detectors run on normalised text so they
reason about meaning rather than surface form.
"""

from __future__ import annotations

import re
import unicodedata

_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_REPEATERS = {"double": 2, "triple": 3}
_TOKEN = re.compile(r"^([a-z0-9]+)([^a-z0-9]*)$")
_WS = re.compile(r"\s+")


def _numeric_kind(tok: str) -> str | None:
    m = _TOKEN.match(tok)
    if not m:
        return None
    core = m.group(1)
    if core in _DIGIT_WORDS or core in _REPEATERS or core.isdigit():
        return core
    return None


def _convert_spoken_digits(text: str) -> str:
    """Convert runs of >=2 spoken-digit tokens to digits.

    Only runs are converted so ordinary words survive: "no one", "one moment" stay as-is,
    while "four one one one" -> "4 1 1 1" and "double five" -> "55".
    """
    toks = text.split(" ")
    kinds = [_numeric_kind(t) for t in toks]
    out = list(toks)
    i = 0
    while i < len(toks):
        if kinds[i] is None:
            i += 1
            continue
        j = i
        while j < len(toks) and kinds[j] is not None:
            j += 1
        if j - i >= 2:
            k = i
            while k < j:
                core = kinds[k]
                suffix = _TOKEN.match(toks[k]).group(2)  # type: ignore[union-attr]
                if core in _REPEATERS and k + 1 < j:
                    nxt = kinds[k + 1]
                    digit = _DIGIT_WORDS.get(nxt, nxt if nxt and len(nxt) == 1 and nxt.isdigit() else None)
                    if digit is not None:
                        nsuffix = _TOKEN.match(toks[k + 1]).group(2)  # type: ignore[union-attr]
                        out[k] = ""
                        out[k + 1] = digit * _REPEATERS[core] + nsuffix
                        k += 2
                        continue
                if core in _DIGIT_WORDS:
                    out[k] = _DIGIT_WORDS[core] + suffix
                k += 1
        i = j
    return " ".join(t for t in out if t != "")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    t = t.replace("’", "'").replace("‘", "'")
    t = _WS.sub(" ", t).strip()
    t = _convert_spoken_digits(t)
    return t
