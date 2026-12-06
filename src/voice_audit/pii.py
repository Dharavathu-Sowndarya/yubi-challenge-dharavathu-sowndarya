"""PII detection and masking.

Detection uses the *mathematical structure* of identifiers instead of lookup lists:
  * Payment cards: 13-19 digits, valid Luhn checksum, plausible issuer prefix (ISO/IEC 7812).
  * Aadhaar: 12 digits, first digit 2-9, valid Verhoeff checksum (as specified by UIDAI),
    plus either an Aadhaar keyword in the turn or 4-4-4 grouping (to cut false positives).
  * PAN: AAAAA9999A where the 4th letter encodes the holder type.

A random 16-digit number passes Luhn only ~10% of the time; combined with the issuer
check this keeps order IDs / reference numbers from being flagged as cards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_RUN = re.compile(r"\d+(?:[ \-.]\d+)*")
_SEP = re.compile(r"[ \-.]")
_PAN = re.compile(r"\b[a-z]{3}[pcfhatbljg][a-z]\d{4}[a-z]\b", re.IGNORECASE)
_AADHAAR_CTX = re.compile(r"\b(?:aadhaar|aadhar|adhaar|adhar|uid|uidai)\b")

# Verhoeff tables (dihedral group D5)
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = ord(ch) - 48
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def luhn_check_digit(partial: str) -> str:
    for d in "0123456789":
        if luhn_ok(partial + d):
            return d
    raise AssertionError("unreachable")


def verhoeff_ok(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][ord(ch) - 48]]
    return c == 0


def verhoeff_check_digit(partial: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(partial)):
        c = _D[c][_P[(i + 1) % 8][ord(ch) - 48]]
    return str(_INV[c])


def issuer_plausible(d: str) -> bool:
    """ISO/IEC 7812 major issuer ranges: Visa, Mastercard, Amex, RuPay/Discover."""
    if d[0] == "4":
        return len(d) in (13, 16, 19)
    if len(d) == 16 and (51 <= int(d[:2]) <= 55 or 2221 <= int(d[:4]) <= 2720):
        return True
    if len(d) == 15 and d[:2] in ("34", "37"):
        return True
    if len(d) == 16 and (d[0] == "6" or d[:2] in ("81", "82") or d[:3] == "508"):
        return True
    return False


@dataclass(frozen=True)
class PiiHit:
    kind: str  # "card" | "aadhaar" | "pan"
    start: int
    end: int


def find_pii(text: str) -> list[PiiHit]:
    """Find PII in *normalised* text."""
    hits: list[PiiHit] = []
    has_aadhaar_ctx = bool(_AADHAAR_CTX.search(text))
    for m in _RUN.finditer(text):
        groups = _SEP.split(m.group(0))
        # Try every contiguous span of groups: handles "card + cvv" runs and spoken digits.
        for a in range(len(groups)):
            digits = ""
            for b in range(a, len(groups)):
                digits += groups[b]
                n = len(digits)
                if n > 19:
                    break
                if n == 12 and digits[0] in "23456789" and verhoeff_ok(digits):
                    span = groups[a:b + 1]
                    # 4-4-4 grouping only counts if it is the WHOLE number: a 16-digit
                    # reference "1234 5678 9012 3456" contains 4-4-4 slices that pass
                    # Verhoeff ~10% of the time.
                    whole_run = a == 0 and b == len(groups) - 1
                    four_four_four = whole_run and len(span) == 3 and all(len(g) == 4 for g in span)
                    if has_aadhaar_ctx or four_four_four:
                        hits.append(PiiHit("aadhaar", m.start(), m.end()))
                elif 13 <= n <= 19 and issuer_plausible(digits) and luhn_ok(digits):
                    hits.append(PiiHit("card", m.start(), m.end()))
    for m in _PAN.finditer(text):
        hits.append(PiiHit("pan", m.start(), m.end()))
    return hits


def _mask_run(m: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", m.group(0))
    if len(digits) < 9:
        return m.group(0)
    return "X" * (len(digits) - 4) + digits[-4:]


def mask(text: str) -> str:
    """Mask every long digit run (keeps last 4, like a bank statement) and every PAN.

    Applied to ALL evidence before it leaves a detector, so reports can never leak PII,
    even for numbers the detectors did not classify.
    """
    out = _RUN.sub(_mask_run, text)
    return _PAN.sub("[PAN]", out)
