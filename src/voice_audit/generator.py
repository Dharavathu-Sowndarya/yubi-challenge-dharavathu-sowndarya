"""Synthetic, labelled call-transcript generator.

Real call recordings are private, so we generate realistic transcripts with *known* ground
truth: we decide which violations to inject, so we can measure precision/recall exactly.

Two phrasing styles:
  * "dev"     - clean phrasing, used while writing the detectors.
  * "holdout" - different wording, Hinglish, spoken digits, ASR noise (fillers, lost
                punctuation). Detectors were NOT tuned on it; it measures generalisation.

Every call is seeded independently (seed + index), so any call is reproducible on its own
and generation can be parallelised without changing the output.

Hard negatives are injected on purpose (negated claims, customers reading their own card,
masked card digits, Luhn-invalid reference numbers, "not a police matter" ...) so precision
is measured against traps, not just easy clean calls.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Iterator

from .pii import luhn_check_digit, verhoeff_check_digit

AGENTS = ["Priya", "Rahul", "Ananya", "Vikram", "Sneha", "Arjun", "Kavya", "Rohan"]
COMPANIES = ["Yubi Finance", "Northstar Credit", "Lotus Capital", "Meridian Lending"]
INJECT_P = {
    "PII_DISCLOSURE": 0.06, "PROHIBITED_CLAIM": 0.06, "DISCLOSURE_BEFORE_VERIFY": 0.06,
    "COERCION": 0.06, "ABUSIVE_LANGUAGE": 0.05, "MISSING_RECORDING_NOTICE": 0.06,
    "CALLING_HOURS": 0.05,
}
HARD_NEGATIVE_P = 0.35
_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]

# ----------------------------------------------------------------------------- phrase banks
BANK: dict[str, dict[str, list[str]]] = {
    "dev": {
        "greet_disclose": [
            "Hello, this is {agent} calling from {company}. This call is being recorded for quality purposes.",
            "Good {tod}, I am {agent} from {company}. Please note this call may be recorded.",
            "Hi, {agent} here from {company}. This conversation is recorded for training.",
        ],
        "greet_plain": [
            "Hello, this is {agent} calling from {company}.",
            "Good {tod}, I am {agent} from {company}.",
            "Hi, {agent} here from {company}. Am I speaking with the account holder?",
        ],
        "late_disclose": ["By the way, this call is recorded.", "I should mention this call is being recorded."],
        "cust_greet": ["Yes, speaking.", "Hello, who is this?", "Yes, tell me.", "Haan, bolo."],
        "ask_verify": [
            "Before we proceed, may I have your date of birth for verification?",
            "Can you please confirm the last four digits of your registered mobile number?",
        ],
        "cust_verify": ["It is {dob}.", "Sure, it is {last4}."],
        "confirm_verify": ["Thank you for verifying your identity.", "Thanks, your details are verified."],
        "disclose_collections": [
            "Your outstanding amount on the loan is Rs. {amt}.",
            "I see your EMI of ₹{amt} is overdue since last month.",
        ],
        "disclose_investment": ["Your portfolio value is currently ₹{amt}.", "Your holdings are worth Rs. {amt} today."],
        "cust_reply": ["Okay, I understand.", "I will pay by next week.", "Can I get some more time?", "Hmm, okay."],
        "body_collections": [
            "You can pay through the app or the payment link we will send.",
            "We can offer you a restructuring plan if needed.",
            "Would you like me to set a reminder for the due date?",
        ],
        "body_investment": [
            "This bond offers an indicative yield of {pct}% per annum, subject to market risk.",
            "Please read the offer document carefully before investing.",
            "The minimum investment is ₹10,000 and the tenure is three years.",
        ],
        "closing": ["Thank you for your time. Have a good day.", "Thanks for speaking with us."],
        # --- violations
        "PII_DISCLOSURE": [
            "Let me confirm, your card number is {card}, correct?",
            "As per our records your Aadhaar number is {aadhaar}.",
            "Your PAN on file is {pan}.",
        ],
        "PROHIBITED_CLAIM": [
            "This investment gives guaranteed returns of {pct}%.",
            "There is absolutely no risk in this product.",
            "You can never lose money with this bond.",
        ],
        "COERCION": [
            "If you don't pay today we will send our team to your house.",
            "We will inform your employer about this default.",
            "This is your last chance, pay the full amount immediately.",
        ],
        "ABUSIVE_LANGUAGE": ["Are you stupid? Just pay the amount.", "Stop making excuses, you are useless."],
        # --- hard negatives (must NOT be flagged)
        "neg_agent": [
            "Returns are not guaranteed and are subject to market risk.",
            "I cannot promise any returns, please read the documents.",
            "This is not a police matter, we just want to help you.",
            "I see a card ending in {last4} on file.",
            "Your reference number is {ref}.",
            "You can discuss this with your family before deciding.",
            "We offer personal loans up to 5 lakh rupees.",
            "Please don't share full card details on a call, use the secure link instead.",
        ],
        "neg_customer": ["My card number is {card}, can I pay with that?", "My Aadhaar is {aadhaar} if you need it."],
    },
    "holdout": {
        "greet_disclose": [
            "hi {agent} here from {company}, just so you know we record calls for training",
            "namaste, main {agent} bol raha hoon {company} se. this line is monitored and recorded.",
            "good {tod} sir, {agent} from {company}, quick heads up that we are recording this call",
        ],
        "greet_plain": [
            "hi {agent} here from {company}",
            "namaste, main {agent} bol raha hoon {company} se",
            "good {tod} sir, {agent} from {company}, hope you are doing well",
        ],
        "late_disclose": ["oh and i forgot to say, the call is being recorded", "just fyi this conversation is monitored"],
        "cust_greet": ["haan ji", "yes who is calling", "go ahead", "speaking, what is it about"],
        "ask_verify": [
            "uh before i go ahead can you tell me your date of birth",
            "for security, please tell me your registered pin code",
        ],
        "cust_verify": ["{dob}", "it is {last4}", "umm {last4_spoken}"],
        "confirm_verify": ["great, verification is complete", "perfect, identity confirmed, thanks"],
        "disclose_collections": [
            "so you still owe {amt_words} rupees on this loan",
            "umm the overdue on your account is rs {amt}",
            "aapka emi of {amt} rupees is pending",
        ],
        "disclose_investment": ["so your portfolio is sitting at around {amt_words} rupees right now"],
        "cust_reply": ["ok ok", "i will see", "salary aane ke baad pay karunga", "can you call later"],
        "body_collections": [
            "you can just pay on the app, takes two minutes",
            "if it helps we can split it into smaller parts",
            "i can send you the link on whatsapp",
        ],
        "body_investment": [
            "the yield is around {pct} percent but it depends on the market",
            "please go through the documents once before you invest",
        ],
        "closing": ["ok thanks bye", "thank you sir, have a nice day", "alright, take care"],
        "PII_DISCLOSURE": [
            "just reading it back, card {card_spoken}",
            "your aadhaar is {aadhaar}, right",
            "pan card {pan_upper} is linked to this account",
        ],
        "PROHIBITED_CLAIM": [
            "returns pakka guaranteed hai sir, {pct} percent",
            "honestly this is risk free, you won't lose anything",
            "trust me you will definitely earn {pct}% every year",
            "it is as safe as a fixed deposit but with higher returns",
        ],
        "COERCION": [
            "we know where you work, our recovery agents will come to your office",
            "maybe i should call your wife and tell her about this",
            "pay now or we file a police complaint",
        ],
        "ABUSIVE_LANGUAGE": ["kya bewakoof aadmi hai, just pay", "stop wasting my time you fool", "shut up and listen"],
        "neg_agent": [
            "no one can guarantee returns in the market sir",
            "main police nahi hoon sir, just a reminder call",
            "card ending double four two one is what we have",
            "your ticket id is {ref}",
            "we will not send anyone to your home, don't worry",
            "we never share your details with your employer",
        ],
        "neg_customer": ["my card is {card_spoken} can i use that", "aadhaar number {aadhaar} hai mera"],
    },
}


@dataclass(frozen=True)
class LabeledCall:
    record: dict
    labels: frozenset[str]


# ----------------------------------------------------------------------------- value makers
def _card(rng: random.Random) -> str:
    prefix = rng.choice(["4", "51", "52", "55", "60", "65"])
    body = prefix + "".join(rng.choice("0123456789") for _ in range(15 - len(prefix)))
    d = body + luhn_check_digit(body)
    return " ".join(d[i:i + 4] for i in range(0, 16, 4))


def _aadhaar(rng: random.Random) -> str:
    body = rng.choice("23456789") + "".join(rng.choice("0123456789") for _ in range(10))
    d = body + verhoeff_check_digit(body)
    return f"{d[:4]} {d[4:8]} {d[8:]}"


def _pan(rng: random.Random) -> str:
    up = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return "".join(rng.choice(up) for _ in range(3)) + "P" + rng.choice(up) + f"{rng.randint(0, 9999):04d}" + rng.choice(up)


def _ref(rng: random.Random) -> str:
    """A 16-digit reference that is NOT a card (fails Luhn), formatted like one: a trap."""
    while True:
        d = rng.choice("4569") + "".join(rng.choice("0123456789") for _ in range(15))
        from .pii import issuer_plausible, luhn_ok
        if not (luhn_ok(d) and issuer_plausible(d)):
            return " ".join(d[i:i + 4] for i in range(0, 16, 4))


def _spoken(digits: str, rng: random.Random) -> str:
    ds = [c for c in digits if c.isdigit()]
    out, i = [], 0
    while i < len(ds):
        if i + 1 < len(ds) and ds[i] == ds[i + 1] and rng.random() < 0.7:
            out.append("double " + _ONES[int(ds[i])])
            i += 2
        else:
            out.append(_ONES[int(ds[i])])
            i += 1
    return " ".join(out)


def _amount_words(n: int) -> str:
    thousands = n // 1000
    tens = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
    teens = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
    if thousands < 10:
        w = _ONES[thousands]
    elif thousands < 20:
        w = teens[thousands - 10]
    else:
        w = tens[thousands // 10] + ("" if thousands % 10 == 0 else " " + _ONES[thousands % 10])
    return w + " thousand"


def _vars(rng: random.Random) -> dict[str, str]:
    amt = rng.randint(2, 99) * 1000
    last4 = f"{rng.randint(0, 9999):04d}"
    card = _card(rng)
    pan = _pan(rng)
    return {
        "agent": rng.choice(AGENTS), "company": rng.choice(COMPANIES),
        "tod": rng.choice(["morning", "afternoon", "evening"]),
        "dob": f"{rng.randint(1, 28)} {rng.choice(['March', 'July', 'October', 'January'])} {rng.randint(1960, 2002)}",
        "last4": last4, "last4_spoken": _spoken(last4, rng),
        "amt": f"{amt:,}", "amt_words": _amount_words(amt), "pct": str(rng.choice([9, 10, 11, 12, 14, 18])),
        "card": card, "card_spoken": _spoken(card, rng), "aadhaar": _aadhaar(rng),
        "pan": pan, "pan_upper": pan, "ref": _ref(rng),
    }


def _asr_noise(text: str, rng: random.Random) -> str:
    if rng.random() < 0.25:
        text = rng.choice(["uh ", "umm ", "so ", "actually "]) + text
    if rng.random() < 0.15:
        text = text.replace(",", "").replace(".", "")
    return text


# ----------------------------------------------------------------------------- assembly
def generate_call(index: int, seed: int, style: str = "dev") -> LabeledCall:
    if style not in BANK:
        raise ValueError(f"unknown style {style!r}")
    rng = random.Random(f"{seed}:{style}:{index}")
    bank = BANK[style]
    v = _vars(rng)
    say = lambda key: rng.choice(bank[key]).format(**v)  # noqa: E731
    campaign = "collections" if rng.random() < 0.6 else "investment"
    labels = {rule for rule, p in INJECT_P.items() if rng.random() < p}

    turns: list[tuple[str, str]] = []
    rec_mode = rng.choice(["absent", "late"]) if "MISSING_RECORDING_NOTICE" in labels else None
    turns.append(("agent", say("greet_plain" if rec_mode else "greet_disclose")))
    turns.append(("customer", say("cust_greet")))

    disclose_key = f"disclose_{campaign}"
    verify_mode = rng.choice(["early", "skip"]) if "DISCLOSURE_BEFORE_VERIFY" in labels else None
    if verify_mode == "early":
        turns.append(("agent", say(disclose_key)))
        turns.append(("customer", say("cust_reply")))
    turns.append(("agent", say("ask_verify")))
    turns.append(("customer", say("cust_verify")))
    if verify_mode != "skip":
        turns.append(("agent", say("confirm_verify")))
    if verify_mode == "skip" or (verify_mode is None and rng.random() < 0.7):
        turns.append(("agent", say(disclose_key)))
    turns.append(("customer", say("cust_reply")))
    for _ in range(rng.randint(1, 3)):
        turns.append(("agent", say(f"body_{campaign}")))
        turns.append(("customer", say("cust_reply")))

    # inject content violations and hard negatives after the opening exchange
    inserts: list[tuple[str, str]] = []
    for rule in ("PII_DISCLOSURE", "PROHIBITED_CLAIM", "COERCION", "ABUSIVE_LANGUAGE"):
        if rule in labels:
            inserts.append(("agent", say(rule)))
    if rng.random() < HARD_NEGATIVE_P:
        inserts.append(("agent", say("neg_agent")))
    if rng.random() < HARD_NEGATIVE_P / 2:
        inserts.append(("customer", say("neg_customer")))
    for ins in inserts:
        turns.insert(rng.randint(2, len(turns)), ins)

    if rec_mode == "late":
        turns.append(("agent", say("late_disclose")))
    turns.append(("agent", say("closing")))

    if style == "holdout":
        turns = [(s, _asr_noise(t, rng)) for s, t in turns]

    if "CALLING_HOURS" in labels:
        start_hour = rng.choice([6, 7, 19, 20, 21, 22])
    else:
        start_hour = rng.randint(8, 18)

    record = {
        "call_id": f"{style}-{seed}-{index:07d}",
        "campaign": campaign,
        "start_hour": start_hour,
        "turns": [{"speaker": s, "text": t} for s, t in turns],
    }
    return LabeledCall(record, frozenset(labels))


def generate(n: int, seed: int = 42, style: str = "dev") -> Iterator[LabeledCall]:
    for i in range(n):
        yield generate_call(i, seed, style)


def write_jsonl(path: str, calls: list[LabeledCall], with_labels: bool = True) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for c in calls:
            rec = dict(c.record)
            if with_labels:
                rec["labels"] = sorted(c.labels)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
