"""System invariants. These are the non-negotiable guarantees of the auditor.

Property-style: instead of a few hand-picked inputs, each invariant is checked over many
generated calls across several seeds and both phrasing styles.
"""

import json
import random
import re

import pytest

from voice_audit.auditor import Auditor, audit_records
from voice_audit.generator import generate
from voice_audit.models import Severity, Status, Violation, status_for
from voice_audit.pii import luhn_ok, verhoeff_ok
from voice_audit.rules import Rule, default_rules

SEEDS = [1, 2, 3]


def corpus(n=1500):
    out = []
    for seed in SEEDS:
        for style in ("dev", "holdout"):
            out.extend(c.record for c in generate(n // 6, seed=seed, style=style))
    return out


@pytest.fixture(scope="module")
def records():
    return corpus()


# 1. exactly-once -----------------------------------------------------------------
def test_exactly_one_verdict_per_unique_call(records):
    res = audit_records(records)
    ids = [v.call_id for v in res.verdicts]
    assert len(ids) == len(set(ids)) == len({r["call_id"] for r in records})


def test_redelivered_records_never_double_count(records):
    rng = random.Random(0)
    replayed = records + rng.sample(records, 300)  # at-least-once delivery: 300 retries
    rng.shuffle(replayed)
    res = audit_records(replayed)
    assert len(res.verdicts) == len(records)
    assert res.duplicates == 300


def test_conflicting_duplicate_first_wins_and_is_counted():
    a = {"call_id": "x", "turns": [{"speaker": "agent", "text": "this call is recorded"}]}
    b = {"call_id": "x", "turns": [{"speaker": "agent", "text": "you idiot"}]}
    res = audit_records([a, b])
    assert len(res.verdicts) == 1 and res.verdicts[0].status is Status.PASS
    assert res.conflicting_duplicates == 1


# 2. conservation -----------------------------------------------------------------
def test_conservation_nothing_lost(records):
    junk = [None, 42, "str", {}, {"call_id": ""}, {"call_id": "bad-1", "turns": "nope"},
            {"call_id": "bad-2", "turns": [{"speaker": "robot", "text": "hi"}]}]
    res = audit_records(records + junk)
    assert len(res.verdicts) + res.duplicates + res.conflicting_duplicates + res.rejected == res.received


# 3. fail-closed --------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    {"call_id": "b", "turns": None},
    {"call_id": "b", "turns": [{"speaker": "bot", "text": "x"}]},
    {"call_id": "b", "turns": [{"speaker": "agent", "text": 5}]},
    {"call_id": "b", "turns": [], "start_hour": 25},
    {"call_id": "b", "turns": [], "start_hour": True},
    {"call_id": "b", "turns": ["just a string"]},
])
def test_malformed_record_is_invalid_never_pass(bad):
    v = Auditor().audit_record(bad)
    assert v.status is Status.INVALID and v.error


def test_crashing_detector_fails_closed():
    def boom(_pc):
        raise RuntimeError("detector bug")
    a = Auditor(default_rules() + (Rule("BOOM", Severity.LOW, "always crashes", boom),))
    v = a.audit_record({"call_id": "c", "turns": [{"speaker": "agent", "text": "this call is recorded"}]})
    assert v.status is Status.ERROR and "BOOM" in v.error


# 4. determinism --------------------------------------------------------------------
def _canon(res):
    return json.dumps([v.to_dict() for v in res.verdicts], sort_keys=True)


def test_deterministic_across_runs(records):
    assert _canon(audit_records(records)) == _canon(audit_records(records))


def test_parallel_equals_serial(records):
    assert _canon(audit_records(records, workers=2, chunk_size=97)) == _canon(audit_records(records, workers=1))


def test_generator_is_reproducible():
    a = [c.record for c in generate(50, seed=9, style="holdout")]
    b = [c.record for c in generate(50, seed=9, style="holdout")]
    assert a == b


def test_verdict_independent_of_batch_composition(records):
    """A call's verdict must not depend on which other calls are in the batch."""
    full = {v.call_id: v for v in audit_records(records).verdicts}
    subset = random.Random(1).sample(records, 200)
    for v in audit_records(subset).verdicts:
        assert v == full[v.call_id]


# 5. severity monotonicity ----------------------------------------------------------
def test_high_or_critical_is_always_fail(records):
    for v in audit_records(records).verdicts:
        worst = max((x.severity for x in v.violations), default=None)
        if worst is not None and worst >= Severity.HIGH:
            assert v.status is Status.FAIL
        if v.status is Status.PASS:
            assert not v.violations


def test_status_mapping_is_monotone():
    order = {Status.PASS: 0, Status.WARN: 1, Status.FAIL: 2}
    for s1 in Severity:
        for s2 in Severity:
            if s1 <= s2:
                a = status_for((Violation("r", s1, 0, ""),))
                b = status_for((Violation("r", s2, 0, ""),))
                assert order[a] <= order[b]


# 6. no PII leaves the system --------------------------------------------------------
_DIGIT_RUN = re.compile(r"\d+(?:[ \-.]\d+)*")


def test_no_raw_pii_in_any_evidence(records):
    for v in audit_records(records).verdicts:
        for x in v.violations:
            for m in _DIGIT_RUN.finditer(x.evidence):
                digits = re.sub(r"\D", "", m.group(0))
                assert len(digits) < 9, f"long digit run leaked: {x.evidence}"
                assert not (len(digits) >= 12 and (luhn_ok(digits) or verhoeff_ok(digits)))
            assert not re.search(r"\b[a-z]{3}[pcfhatbljg][a-z]\d{4}[a-z]\b", x.evidence, re.I)


# 7. violations are well-formed ------------------------------------------------------
def test_violations_point_at_real_agent_turns(records):
    by_id = {r["call_id"]: r for r in records}
    for v in audit_records(records).verdicts:
        turns = by_id[v.call_id]["turns"]
        for x in v.violations:
            assert 0 <= x.turn_index < max(1, len(turns))
            if x.rule_id not in ("CALLING_HOURS",):
                assert turns[x.turn_index]["speaker"] == "agent"
