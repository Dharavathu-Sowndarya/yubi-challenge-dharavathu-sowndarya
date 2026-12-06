import pytest

from voice_audit.normalize import normalize
from voice_audit.pii import find_pii, luhn_ok, mask, verhoeff_check_digit, verhoeff_ok


# ---------------------------------------------------------------- normalisation
@pytest.mark.parametrize("raw, expected", [
    ("four one one one", "4 1 1 1"),
    ("double five six", "55 6"),
    ("triple nine", "999"),
    ("no one can help", "no one can help"),        # single digit-words are left alone
    ("one moment please", "one moment please"),
    ("HELLO   World", "hello world"),
    ("ＲＥＴＵＲＮＳ", "returns"),                     # NFKC folds full-width letters
    ("I can’t", "i can't"),                    # curly apostrophe
    ("", ""),
])
def test_normalize(raw, expected):
    assert normalize(raw) == expected


# ---------------------------------------------------------------- checksums
@pytest.mark.parametrize("num, ok", [
    ("4111111111111111", True), ("4111111111111112", False),
    ("5555555555554444", True), ("378282246310005", True),
])
def test_luhn(num, ok):
    assert luhn_ok(num) is ok


def test_verhoeff_roundtrip_and_single_digit_error_detection():
    base = "23456789012"
    full = base + verhoeff_check_digit(base)
    assert verhoeff_ok(full)
    # Verhoeff detects every single-digit substitution
    for i in range(12):
        for d in "0123456789":
            if d != full[i]:
                assert not verhoeff_ok(full[:i] + d + full[i + 1:])


# ---------------------------------------------------------------- detection
def test_card_detected_in_many_formats():
    for text in ["4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111",
                 "4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1", "card 4111 1111 1111 1111 cvv 123"]:
        assert any(h.kind == "card" for h in find_pii(text)), text


def test_luhn_invalid_or_bad_issuer_not_card():
    assert not find_pii("ref 4111 1111 1111 1112")
    assert not find_pii("ref 9111 1111 1111 1116")  # Luhn-valid but no issuer starts with 9


def test_aadhaar_needs_context_or_whole_444_grouping():
    a = "23456789012" + verhoeff_check_digit("23456789012")
    assert find_pii(f"{a[:4]} {a[4:8]} {a[8:]}")              # whole 4-4-4 number
    assert find_pii(f"aadhaar {a}")                            # keyword context
    assert not find_pii(f"number {a}")                         # bare 12 digits: too ambiguous
    assert not find_pii(f"9999 {a[:4]} {a[4:8]} {a[8:]}")      # 4-4-4 slice of a longer number


def test_aadhaar_first_digit_rule():
    body = "13456789012"
    a = body + verhoeff_check_digit(body)
    assert not find_pii(f"aadhaar {a}")  # Aadhaar never starts with 0 or 1


def test_pan():
    assert find_pii("pan abcpk1234z")[0].kind == "pan"
    assert not find_pii("abcqk1234z")  # 4th char must be a valid holder type


# ---------------------------------------------------------------- masking
def test_mask_keeps_last_four_only():
    assert mask("card 4111 1111 1111 1111") == "card XXXXXXXXXXXX1111"
    assert mask("pan abcpk1234z") == "pan [PAN]"
    assert mask("pay 25,000 by 5th") == "pay 25,000 by 5th"   # short numbers untouched


def test_mask_is_idempotent():
    t = "card 4111 1111 1111 1111 and aadhaar 2345 6789 0124"
    assert mask(mask(t)) == mask(t)
