"""Evaluation metrics: per-rule precision / recall / F1 at call level, plus latency stats."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from .models import Verdict
from .rules import RULE_IDS


@dataclass
class Confusion:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def to_dict(self) -> dict:
        return {
            "tp": self.tp, "fp": self.fp, "fn": self.fn, "tn": self.tn,
            "precision": round(self.precision, 4), "recall": round(self.recall, 4), "f1": round(self.f1, 4),
            "recall_95ci": [round(x, 4) for x in wilson(self.tp, self.tp + self.fn)],
        }


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval: honest error bars on recall for small positive counts."""
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def evaluate(verdicts: Sequence[Verdict], truth: Mapping[str, Iterable[str]]) -> dict:
    per_rule = {r: Confusion() for r in RULE_IDS}
    overall = Confusion()  # call-level: "should this call be flagged at all?"
    for v in verdicts:
        expected = set(truth.get(v.call_id, ()))
        predicted = {x.rule_id for x in v.violations}
        for r in RULE_IDS:
            c = per_rule[r]
            if r in expected and r in predicted:
                c.tp += 1
            elif r in predicted:
                c.fp += 1
            elif r in expected:
                c.fn += 1
            else:
                c.tn += 1
        e, p = bool(expected), bool(predicted)
        overall.tp += e and p
        overall.fp += (not e) and p
        overall.fn += e and (not p)
        overall.tn += (not e) and (not p)
    micro = Confusion(sum(c.tp for c in per_rule.values()), sum(c.fp for c in per_rule.values()),
                      sum(c.fn for c in per_rule.values()), sum(c.tn for c in per_rule.values()))
    return {
        "per_rule": {r: c.to_dict() for r, c in per_rule.items()},
        "micro": micro.to_dict(),
        "call_level": overall.to_dict(),
    }


def percentiles(samples_ns: Sequence[int]) -> dict:
    if not samples_ns:
        return {}
    s = sorted(samples_ns)

    def pct(q: float) -> float:
        return s[min(len(s) - 1, int(q * len(s)))] / 1000.0  # microseconds

    return {"p50_us": round(pct(0.50), 1), "p95_us": round(pct(0.95), 1),
            "p99_us": round(pct(0.99), 1), "max_us": round(s[-1] / 1000.0, 1)}
