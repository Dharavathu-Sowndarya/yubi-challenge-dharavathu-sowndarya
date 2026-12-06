"""Core data types. Everything is immutable so a verdict can never be mutated after it is issued."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Speaker(str, Enum):
    AGENT = "agent"
    CUSTOMER = "customer"


class Severity(int, Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class Status(str, Enum):
    PASS = "PASS"        # no violations
    WARN = "WARN"        # only LOW/MEDIUM violations -> human review queue
    FAIL = "FAIL"        # at least one HIGH/CRITICAL violation
    INVALID = "INVALID"  # record could not be parsed; never silently passed
    ERROR = "ERROR"      # a detector crashed; fail-closed, never PASS


@dataclass(frozen=True)
class Turn:
    speaker: Speaker
    text: str


@dataclass(frozen=True)
class Call:
    call_id: str
    turns: tuple[Turn, ...]
    start_hour: int | None = None  # customer-local hour (0-23) when the call started
    campaign: str = "unknown"


@dataclass(frozen=True)
class Violation:
    rule_id: str
    severity: Severity
    turn_index: int
    evidence: str  # ALWAYS masked before it is stored here

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.name,
            "turn_index": self.turn_index,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class Verdict:
    call_id: str
    status: Status
    violations: tuple[Violation, ...] = field(default_factory=tuple)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "call_id": self.call_id,
            "status": self.status.value,
            "violations": [v.to_dict() for v in self.violations],
        }
        if self.error:
            d["error"] = self.error
        return d


def status_for(violations: tuple[Violation, ...]) -> Status:
    """Monotone severity -> status mapping. A worse violation can never produce a better status."""
    if not violations:
        return Status.PASS
    worst = max(v.severity for v in violations)
    return Status.FAIL if worst >= Severity.HIGH else Status.WARN


def parse_call(record: Any) -> Call:
    """Validate a raw JSON record and build a Call. Raises ValueError with a reason on bad input."""
    if not isinstance(record, dict):
        raise ValueError("record is not an object")
    call_id = record.get("call_id")
    if not isinstance(call_id, str) or not call_id.strip():
        raise ValueError("missing or empty call_id")
    raw_turns = record.get("turns")
    if not isinstance(raw_turns, list):
        raise ValueError("turns must be a list")
    turns = []
    for i, t in enumerate(raw_turns):
        if not isinstance(t, dict):
            raise ValueError(f"turn {i} is not an object")
        speaker = t.get("speaker")
        text = t.get("text")
        try:
            sp = Speaker(speaker)
        except ValueError:
            raise ValueError(f"turn {i} has unknown speaker {speaker!r}") from None
        if not isinstance(text, str):
            raise ValueError(f"turn {i} text is not a string")
        turns.append(Turn(sp, text))
    start_hour = record.get("start_hour")
    if start_hour is not None:
        if isinstance(start_hour, bool) or not isinstance(start_hour, int) or not 0 <= start_hour <= 23:
            raise ValueError("start_hour must be an integer 0-23")
    campaign = record.get("campaign", "unknown")
    if not isinstance(campaign, str):
        raise ValueError("campaign must be a string")
    return Call(call_id=call_id, turns=tuple(turns), start_hour=start_hour, campaign=campaign)
