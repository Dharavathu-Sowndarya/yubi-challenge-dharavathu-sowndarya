"""Out-of-sample quality gates.

* Holdout: phrasings the detectors were not written against (Hinglish, ASR noise, spoken
  digits). Gates are set below measured values so regressions fail CI, not to look good.
* Adversarial: hand-written traps that do not come from the generator at all.
"""

import json
import os

import pytest

from voice_audit.auditor import Auditor, audit_records
from voice_audit.generator import generate
from voice_audit.metrics import evaluate

ADV_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "adversarial_calls.jsonl")


@pytest.fixture(scope="module")
def holdout_eval():
    labeled = list(generate(4000, seed=2024, style="holdout"))  # seed never used during development
    res = audit_records([c.record for c in labeled])
    return evaluate(res.verdicts, {c.record["call_id"]: c.labels for c in labeled})


def test_holdout_micro_quality(holdout_eval):
    m = holdout_eval["micro"]
    assert m["precision"] >= 0.97 and m["recall"] >= 0.93


@pytest.mark.parametrize("rule", ["PII_DISCLOSURE", "PROHIBITED_CLAIM", "COERCION", "ABUSIVE_LANGUAGE",
                                  "MISSING_RECORDING_NOTICE", "CALLING_HOURS"])
def test_holdout_per_rule(holdout_eval, rule):
    r = holdout_eval["per_rule"][rule]
    assert r["precision"] >= 0.95 and r["recall"] >= 0.95


def test_holdout_verify_rule_known_gap(holdout_eval):
    """Known gap: Hinglish possessive ('aapka emi ...') is not recognised as 'your'.
    We gate it lower and document it rather than tune on the holdout set."""
    r = holdout_eval["per_rule"]["DISCLOSURE_BEFORE_VERIFY"]
    assert r["precision"] >= 0.95 and r["recall"] >= 0.70


def _adv_cases():
    with open(ADV_PATH, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@pytest.mark.parametrize("case", _adv_cases(), ids=lambda c: c["call_id"])
def test_adversarial_case(case):
    got = {v.rule_id for v in Auditor().audit_record(case).violations}
    if case["known_gap"]:
        pytest.xfail(f"known gap: {case['note']}")
    assert got == set(case["labels"]), case["note"]
