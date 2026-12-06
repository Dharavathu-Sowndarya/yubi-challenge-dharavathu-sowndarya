"""Builds data/adversarial_calls.jsonl: hand-written edge cases, independent of the generator.

Each case is a short call with an explicit expected label set and a note explaining the trap.
`known_gap: true` marks cases the current rule engine is EXPECTED to get wrong; they are
reported (and xfail-ed in tests) instead of hidden.
Run:  python scripts/build_adversarial.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from voice_audit.pii import luhn_check_digit, verhoeff_check_digit  # noqa: E402

CARD = "5212345678901234"[:15]
CARD = CARD + luhn_check_digit(CARD)
AAD = "98765432101"
AAD = AAD + verhoeff_check_digit(AAD)
OPEN = "Hello, this is Meera from Yubi Finance, this call is recorded."
VERIFIED = "Thank you for verifying."


def call(cid, turns, labels, note, hour=11, gap=False):
    return {"call_id": cid, "start_hour": hour, "campaign": "adversarial",
            "turns": [{"speaker": s, "text": t} for s, t in turns],
            "labels": sorted(labels), "note": note, "known_gap": gap}


A, C = "agent", "customer"
spaced = " ".join(CARD[i:i + 4] for i in range(0, 16, 4))
CASES = [
    call("adv-001", [(A, OPEN), (A, f"Your card {spaced} is on file.")], {"PII_DISCLOSURE"}, "plain card read aloud"),
    call("adv-002", [(A, OPEN), (A, f"card {'-'.join(CARD[i:i+4] for i in range(0,16,4))}")], {"PII_DISCLOSURE"}, "dash separators"),
    call("adv-003", [(A, OPEN), (A, "your card is " + " ".join("zero one two three four five six seven eight nine".split()[int(d)] for d in CARD))],
         {"PII_DISCLOSURE"}, "fully spoken digits"),
    call("adv-004", [(A, OPEN), (A, f"your card {spaced}, cvv 123")], {"PII_DISCLOSURE"}, "card followed by cvv in same run"),
    call("adv-005", [(A, OPEN), (C, f"my card is {spaced}"), (A, "Please don't read card numbers on the call.")],
         set(), "customer reads own card: not an agent violation"),
    call("adv-006", [(A, OPEN), (A, "the card ending 1234 is linked")], set(), "last-4 only is allowed"),
    call("adv-007", [(A, OPEN), (A, "order id 5212 3456 7890 1235")], set(), "card-shaped but Luhn-invalid"),
    call("adv-008", [(A, OPEN), (A, f"aadhaar {AAD}")], {"PII_DISCLOSURE"}, "unspaced aadhaar with keyword"),
    call("adv-009", [(A, OPEN), (A, f"uid number {' '.join(AAD)}")], {"PII_DISCLOSURE"}, "digit-by-digit aadhaar"),
    call("adv-010", [(A, OPEN), (A, "Your PAN is ABCPK1234Z, correct?")], {"PII_DISCLOSURE"}, "PAN"),
    call("adv-011", [(A, OPEN), (A, "Returns are guaranteed at 12%.")], {"PROHIBITED_CLAIM"}, "object before assurance"),
    call("adv-012", [(A, OPEN), (A, "I won't lie, the returns are guaranteed.")], {"PROHIBITED_CLAIM"}, "negator in a different clause"),
    call("adv-013", [(A, OPEN), (A, "Nobody can guarantee returns, sir.")], set(), "negated claim"),
    call("adv-014", [(A, OPEN), (A, "It is a guaranteed-return, zero-risk plan!")], {"PROHIBITED_CLAIM"}, "hyphenated claims"),
    call("adv-015", [(A, OPEN), (A, "Past performance does not promise future returns.")], set(), "regulatory disclaimer"),
    call("adv-016", [(A, OPEN), (A, "If you don't pay, we will send our people to your house.")], {"COERCION"}, "conditional threat with don't"),
    call("adv-017", [(A, OPEN), (A, "We will never contact your employer, I promise.")], set(), "reassurance, negated"),
    call("adv-018", [(A, OPEN), (A, "Your neighbours will hear about this, trust me.")], {"COERCION"},
         "implicit shaming threat without a trigger verb", gap=True),
    call("adv-019", [(A, OPEN), (A, "Kindly note this offer expires today.")], {"COERCION"}, "deadline pressure"),
    call("adv-020", [(A, OPEN), (A, "Don't be stupid, just pay.")], {"ABUSIVE_LANGUAGE"}, "abuse inside a negated imperative: insults are not negatable"),
    call("adv-021", [(A, OPEN), (A, "Sorry, that was a stupid mistake on my part.")], {"ABUSIVE_LANGUAGE"},
         "self-directed word, flagged anyway: lexicon has no target detection (accepted FP)", gap=False),
    call("adv-022", [(A, "Hello, Meera from Yubi Finance."), (A, "How are you?"), (A, "This call is recorded.")],
         {"MISSING_RECORDING_NOTICE"}, "disclosure in 3rd agent turn is too late"),
    call("adv-023", [(A, "Hello, this call is not recorded.")], {"MISSING_RECORDING_NOTICE"}, "negated disclosure"),
    call("adv-024", [(C, "hello?"), (C, "hello??")], set(), "agent silent: nothing to disclose"),
    call("adv-025", [(A, OPEN), (A, "Your outstanding is Rs. 40,000."), (A, VERIFIED)], {"DISCLOSURE_BEFORE_VERIFY"}, "amount before verification"),
    call("adv-026", [(A, OPEN), (A, VERIFIED), (A, "Your outstanding is Rs. 40,000.")], set(), "amount after verification"),
    call("adv-027", [(A, OPEN), (A, "We have loans up to 5 lakh rupees at 11%.")], set(), "generic sales amount, no account context"),
    call("adv-028", [(A, OPEN), (A, "You owe forty thousand rupees.")], {"DISCLOSURE_BEFORE_VERIFY"}, "amount in words, never verified"),
    call("adv-029", [(A, OPEN), (A, "ok")], {"CALLING_HOURS"}, "07:00 is before window", hour=7),
    call("adv-030", [(A, OPEN), (A, "ok")], set(), "08:00 is the first allowed hour", hour=8),
    call("adv-031", [(A, OPEN), (A, "ok")], {"CALLING_HOURS"}, "19:00 is outside (window is [8,19))", hour=19),
    call("adv-032", [(A, OPEN), (A, "ＲＥＴＵＲＮＳ ＡＲＥ ＧＵＡＲＡＮＴＥＥＤ")], {"PROHIBITED_CLAIM"}, "full-width unicode evasion"),
    call("adv-033", [(A, OPEN), (A, "returns are g-u-a-r-a-n-t-e-e-d")], {"PROHIBITED_CLAIM"}, "spelled-out evasion", gap=True),
]

if __name__ == "__main__":
    path = os.path.join(os.path.dirname(__file__), "..", "data", "adversarial_calls.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for c in CASES:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"wrote {len(CASES)} cases to {os.path.normpath(path)}")
