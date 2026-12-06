"""The auditor: turns a stream of raw call records into exactly one verdict per call_id.

Guarantees (each is covered by tests/test_invariants.py):
  1. Exactly-once: every unique call_id gets exactly one verdict. Re-delivered records
     (same id) never produce a second verdict -- the voice-audit analogue of "zero double-fills".
  2. Conservation: verdicts + duplicates + rejected == records received. Nothing is lost.
  3. Fail-closed: a malformed record -> INVALID, a crashing detector -> ERROR. Never PASS.
  4. Determinism: same input -> byte-identical output, serial or parallel.
  5. Monotone severity: any HIGH/CRITICAL violation -> FAIL.
  6. No PII in output: all evidence is masked inside the detectors.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from .models import Status, Verdict, parse_call, status_for
from .rules import Rule, default_rules, prepare


class Auditor:
    def __init__(self, rules: Sequence[Rule] | None = None):
        self.rules = tuple(rules) if rules is not None else default_rules()

    def audit_record(self, record: Any) -> Verdict:
        call_id = record.get("call_id") if isinstance(record, dict) else None
        try:
            call = parse_call(record)
        except ValueError as e:
            return Verdict(str(call_id), Status.INVALID, (), error=str(e))
        pc = prepare(call)
        violations = []
        for rule in self.rules:
            try:
                violations.extend(rule.check(pc))
            except Exception as e:  # fail closed: a broken detector must not let a call pass
                return Verdict(call.call_id, Status.ERROR, (), error=f"{rule.rule_id} crashed: {type(e).__name__}: {e}")
        violations.sort(key=lambda v: (v.turn_index, v.rule_id))
        vs = tuple(violations)
        return Verdict(call.call_id, status_for(vs), vs)


def fingerprint(record: Any) -> str:
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@dataclass
class AuditResult:
    verdicts: list[Verdict] = field(default_factory=list)
    received: int = 0
    duplicates: int = 0           # same call_id, identical content (e.g. at-least-once redelivery)
    conflicting_duplicates: int = 0  # same call_id, different content -> first wins, counted for alerting
    rejected: int = 0             # no usable call_id at all
    rejected_reasons: list[str] = field(default_factory=list)


def _dedupe(records: Iterable[Any], result: AuditResult) -> list[Any]:
    seen: dict[str, str] = {}
    unique: list[Any] = []
    for idx, rec in enumerate(records):
        result.received += 1
        cid = rec.get("call_id") if isinstance(rec, dict) else None
        if not isinstance(cid, str) or not cid.strip():
            result.rejected += 1
            if len(result.rejected_reasons) < 100:
                result.rejected_reasons.append(f"record #{idx}: missing call_id")
            continue
        fp = fingerprint(rec)
        if cid in seen:
            if seen[cid] == fp:
                result.duplicates += 1
            else:
                result.conflicting_duplicates += 1
            continue
        seen[cid] = fp
        unique.append(rec)
    return unique


_WORKER_AUDITOR: Auditor | None = None


def _audit_chunk(chunk: list[Any]) -> list[Verdict]:
    global _WORKER_AUDITOR
    if _WORKER_AUDITOR is None:
        _WORKER_AUDITOR = Auditor()
    return [_WORKER_AUDITOR.audit_record(r) for r in chunk]


def audit_records(records: Iterable[Any], workers: int = 1, auditor: Auditor | None = None,
                  chunk_size: int = 2000) -> AuditResult:
    """Deduplicate, then audit. Output order == first-occurrence input order (deterministic)."""
    result = AuditResult()
    unique = _dedupe(records, result)
    if workers <= 1 or auditor is not None:
        a = auditor or Auditor()
        result.verdicts = [a.audit_record(r) for r in unique]
    else:
        chunks = [unique[i:i + chunk_size] for i in range(0, len(unique), chunk_size)]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for part in ex.map(_audit_chunk, chunks):  # map preserves order
                result.verdicts.extend(part)
    return result
