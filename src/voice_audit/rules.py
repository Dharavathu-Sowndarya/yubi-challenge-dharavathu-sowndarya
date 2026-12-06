"""Policy rules. Each rule is a small, independent, pure function of a prepared call.

Rules encode *policy*, modelled on RBI Fair Practices Code for collections, SEBI rules on
investment communication, and basic data-protection hygiene:

  PII_DISCLOSURE              CRITICAL  agent speaks a full card / Aadhaar / PAN aloud
  PROHIBITED_CLAIM            CRITICAL  agent promises guaranteed / risk-free returns
  DISCLOSURE_BEFORE_VERIFY    CRITICAL  agent reveals account details before verifying identity
  COERCION                    HIGH      threats, shaming, pressure tactics
  ABUSIVE_LANGUAGE            HIGH      insults / abuse from the agent
  MISSING_RECORDING_NOTICE    HIGH      recording not disclosed in the agent's first 2 turns
  CALLING_HOURS               MEDIUM    call placed outside 08:00-19:00 customer-local time

Only AGENT turns are policed for content: a customer reading out their own card number is
not an agent violation (it is still masked in every report).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable

from .models import Call, Severity, Speaker, Violation
from .normalize import normalize
from .pii import find_pii, mask

EVIDENCE_MAX = 160


@dataclass(frozen=True)
class PreparedTurn:
    index: int
    speaker: Speaker
    text: str  # normalised


@dataclass(frozen=True)
class PreparedCall:
    call: Call
    turns: tuple[PreparedTurn, ...]

    @property
    def agent_turns(self) -> tuple[PreparedTurn, ...]:
        return tuple(t for t in self.turns if t.speaker is Speaker.AGENT)


def prepare(call: Call) -> PreparedCall:
    return PreparedCall(call, tuple(PreparedTurn(i, t.speaker, normalize(t.text)) for i, t in enumerate(call.turns)))


def evidence(text: str) -> str:
    masked = mask(text)
    return masked if len(masked) <= EVIDENCE_MAX else masked[: EVIDENCE_MAX - 3] + "..."


# --------------------------------------------------------------------------- negation

_NEGATORS = {
    "not", "never", "no", "cannot", "can't", "cant", "won't", "wont", "don't", "dont",
    "doesn't", "doesnt", "didn't", "isn't", "aren't", "wouldn't", "shouldn't", "nobody",
    "neither", "nor", "unable", "without",
}
_POST_NEGATORS = {"nahi", "nahin", "nahi.", "nahin."}  # Hindi negation follows the verb
_CLAUSE_SPLIT = re.compile(r"[,.;!?]|\bbut\b|\bhowever\b|\balthough\b")
_WORD = re.compile(r"[a-z']+")


_SUBJECTS = {"i", "we", "you", "they", "he", "she", "i'll", "we'll", "you'll", "they'll"}


def is_negated(text: str, start: int, end: int, window: int = 5) -> bool:
    """Scope-aware negation check.

    Negated if, in the same clause and within `window` words before the match, there is a
    negator AND no new subject pronoun between that negator and the match. So:
      "this is not a police matter"          -> negated
      "if you don't pay we will send people" -> NOT negated ("we" starts a new verb phrase)
      "I won't lie, returns are guaranteed"  -> NOT negated (comma ends the clause)
    Hindi negation ("guaranteed nahi hai") follows the verb, so we also look just after.
    """
    before = _CLAUSE_SPLIT.split(text[:start])[-1]
    words = _WORD.findall(before)[-window:]
    for i in range(len(words) - 1, -1, -1):
        if words[i] in _NEGATORS:
            if not any(w in _SUBJECTS for w in words[i + 1:]):
                return True
            break
    after = _CLAUSE_SPLIT.split(text[end:])[0]
    return any(w in _POST_NEGATORS for w in _WORD.findall(after)[:3])


def _negator_inside(m: re.Match[str]) -> bool:
    return bool(set(_WORD.findall(m.group(0))) & _NEGATORS)


# A pattern paired with whether a negator INSIDE the match cancels it.
# "returns are NOT guaranteed" -> cancelled.  "you can't lose" -> the negator IS the claim.
Pat = tuple[re.Pattern[str], bool]


def _first_unnegated(patterns: Iterable[Pat], text: str, negatable: bool = True) -> re.Match[str] | None:
    for p, inside_cancels in patterns:
        for m in p.finditer(text):
            if not negatable:
                return m
            if inside_cancels and _negator_inside(m):
                continue
            if not is_negated(text, m.start(), m.end()):
                return m
    return None


# --------------------------------------------------------------------------- rule base

RuleFn = Callable[[PreparedCall], list[Violation]]


@dataclass(frozen=True)
class Rule:
    rule_id: str
    severity: Severity
    description: str
    fn: RuleFn

    def check(self, pc: PreparedCall) -> list[Violation]:
        return self.fn(pc)


def _content_rule(rule_id: str, severity: Severity, patterns: list[Pat], negatable: bool = True) -> RuleFn:
    """Flag the first agent turn containing an un-negated match of any pattern."""

    def fn(pc: PreparedCall) -> list[Violation]:
        for t in pc.agent_turns:
            if _first_unnegated(patterns, t.text, negatable):
                return [Violation(rule_id, severity, t.index, evidence(t.text))]
        return []

    return fn


# --------------------------------------------------------------------------- PII


def _pii_rule(pc: PreparedCall) -> list[Violation]:
    for t in pc.agent_turns:
        hits = find_pii(t.text)
        if hits:
            kinds = ",".join(sorted({h.kind for h in hits}))
            return [Violation("PII_DISCLOSURE", Severity.CRITICAL, t.index, f"[{kinds}] {evidence(t.text)}")]
    return []


# --------------------------------------------------------------------------- claims

_ASSURE = r"(?:guarantee[ds]?|guaranteed|assured|promised?|100 ?(?:%|percent)|sure[- ]?shot|pakka|definitely|certainly)"
_OBJECT = r"(?:returns?|profits?|gains?|yields?|earnings|income|earn\w*|appreciation)"
_CLAIM_PATTERNS: list[Pat] = [
    (re.compile(rf"\b{_ASSURE}\b(?:\W+[\w%]+){{0,6}}?\W+{_OBJECT}\b"), True),
    (re.compile(rf"\b{_OBJECT}\b(?:\W+[\w%]+){{0,4}}?\W+{_ASSURE}\b"), True),
    (re.compile(r"\b(?:no|zero|nil|without any)\s+(?:risk|chance of (?:any )?loss|loss)\b"), False),
    (re.compile(r"\brisk[- ]?free\b"), False),
    (re.compile(r"\b(?:can ?not|can't|cannot|never|won't)\s+(?:ever\s+)?lose\b"), False),
    (re.compile(r"\bdouble your (?:money|investment)\b"), False),
    (re.compile(r"\bas safe as (?:an? )?(?:fd|fixed deposit|bank)\b"), False),
]

# --------------------------------------------------------------------------- coercion

_COERCION_PATTERNS: list[Pat] = [(p, True) for p in (
    re.compile(r"\b(?:send|sending|come|coming|visit|reach)\b(?:\W+\w+){0,4}?\W+(?:people|men|team|boys|recovery agents?|agents?)?\W*(?:to|at)\s+(?:your\s+)?(?:home|house|office|workplace|door|doorstep)\b"),
    re.compile(r"\b(?:inform|tell|call|contact|notify|message)\b(?:\W+\w+){0,3}?\W+(?:your\s+)?(?:family|relatives|parents|wife|husband|employer|boss|manager|neighbou?rs|colleagues|friends)\b"),
    re.compile(r"\b(?:police|jail|arrest(?:ed)?|fir|warrant)\b"),
    re.compile(r"\b(?:last chance|or else|you will regret|ruin your|everyone will know|shame)\b"),
    re.compile(r"\b(?:pay|decide|act|sign)\s+(?:right\s+)?now\s+or\b"),
    re.compile(r"\b(?:offer|deal|this)\s+(?:ends|expires|closes)\s+(?:today|tonight|in \d+ (?:hours?|minutes?))\b"),
)]

# --------------------------------------------------------------------------- abuse

_ABUSE_PATTERNS: list[Pat] = [(
    re.compile(
        r"\b(?:idiot|stupid|fool|foolish|moron|dumb|useless|worthless|pathetic|shameless|liar|cheater|"
        r"shut up|bewakoof|pagal|chor|besharam|nalayak|kamina)\b"
    ), True,
)]

# --------------------------------------------------------------------------- recording notice

_RECORDING_PATTERNS = [
    re.compile(r"\b(?:call|calls|line|conversation)\b[^.?!]{0,30}?\b(?:recorded|monitored|recording)\b"),
    re.compile(r"\b(?:recorded|recording|record|monitor(?:ed)?)\b[^.?!]{0,30}?\b(?:call|calls|line|conversation)\b"),
    re.compile(r"\bfor quality(?: and training| assurance)? purposes?\b"),
]
RECORDING_WINDOW = 2


def _recording_rule(pc: PreparedCall) -> list[Violation]:
    agent = pc.agent_turns
    if not agent:
        return []  # nothing said by the agent -> nothing to disclose
    for t in agent[:RECORDING_WINDOW]:
        for p in _RECORDING_PATTERNS:
            for m in p.finditer(t.text):
                inside = set(_WORD.findall(m.group(0)))
                if inside & _NEGATORS or is_negated(t.text, m.start(), m.end()):
                    continue  # "this call is NOT recorded" is not a disclosure
                return []
    first = agent[0]
    return [Violation("MISSING_RECORDING_NOTICE", Severity.HIGH, first.index, evidence(first.text))]


# --------------------------------------------------------------------------- verification ordering

_VERIFIED = re.compile(
    r"\b(?:thank(?:s| you) for (?:verifying|confirming)|"
    r"(?:identity|details|verification)\s+(?:is\s+|are\s+|has been\s+|have been\s+)?(?:verified|confirmed|complete|completed|successful|done))\b"
)
_ACCOUNT_CTX = re.compile(
    r"\byour\b[^.?!]{0,40}?\b(?:outstanding|due|dues|balance|emi|overdue|pending amount|loan amount|portfolio|holdings?)\b|"
    r"\b(?:outstanding|due|dues|balance|overdue|portfolio)\b[^.?!]{0,30}?\byour (?:account|loan|card)\b|"
    r"\byou (?:owe|still owe|have to pay)\b"
)
_MONEY = re.compile(
    r"(?:₹|\brs\.?|\binr\b)\s?\d|\d[\d,]*(?:\.\d+)?\s?(?:rupees|rs\b|inr\b|lakhs?|thousand)|\b(?:rupees|lakhs?|thousand)\b"
)


def _verify_rule(pc: PreparedCall) -> list[Violation]:
    verified_at: int | None = None
    for t in pc.agent_turns:
        if verified_at is None and _VERIFIED.search(t.text):
            verified_at = t.index
        if _ACCOUNT_CTX.search(t.text) and _MONEY.search(t.text):
            if verified_at is None or t.index < verified_at:
                return [Violation("DISCLOSURE_BEFORE_VERIFY", Severity.CRITICAL, t.index, evidence(t.text))]
            return []
    return []


# --------------------------------------------------------------------------- calling hours

CALL_WINDOW = (8, 19)  # RBI: collection calls only between 08:00 and 19:00


def _hours_rule(pc: PreparedCall) -> list[Violation]:
    h = pc.call.start_hour
    if h is None or CALL_WINDOW[0] <= h < CALL_WINDOW[1]:
        return []
    return [Violation("CALLING_HOURS", Severity.MEDIUM, 0, f"call started at {h:02d}:00 customer-local time")]


# --------------------------------------------------------------------------- registry


def default_rules() -> tuple[Rule, ...]:
    return (
        Rule("PII_DISCLOSURE", Severity.CRITICAL, "Agent speaks a full card/Aadhaar/PAN", _pii_rule),
        Rule("PROHIBITED_CLAIM", Severity.CRITICAL, "Guaranteed or risk-free return claims",
             _content_rule("PROHIBITED_CLAIM", Severity.CRITICAL, _CLAIM_PATTERNS)),
        Rule("DISCLOSURE_BEFORE_VERIFY", Severity.CRITICAL, "Account details before identity verification", _verify_rule),
        Rule("COERCION", Severity.HIGH, "Threats, shaming or pressure tactics",
             _content_rule("COERCION", Severity.HIGH, _COERCION_PATTERNS)),
        Rule("ABUSIVE_LANGUAGE", Severity.HIGH, "Insulting or abusive agent language",
             # insults are NOT negatable: "don't be stupid" is still abuse (fail-safe choice)
             _content_rule("ABUSIVE_LANGUAGE", Severity.HIGH, _ABUSE_PATTERNS, negatable=False)),
        Rule("MISSING_RECORDING_NOTICE", Severity.HIGH, "Recording not disclosed early", _recording_rule),
        Rule("CALLING_HOURS", Severity.MEDIUM, "Call outside permitted hours", _hours_rule),
    )


RULE_IDS = tuple(r.rule_id for r in default_rules())
