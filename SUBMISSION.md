**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification
**Candidate Name:** [Dharvathu Sowndarya]
**Institution & Roll Identifier:** [VIT-AP | 23BCE9895]
**GitHub Repository Link:** [https://github.com/Dharavathu-Sowndarya/yubi-challenge-dharavathu-sowndarya]
**Target Commit Hash:** [77b6f7883803e87feb5f025b8f267ff1e1d10d60]

## 1. Problem Definition
Voice agents handle ~100k financial-services calls/day; any call can breach regulation (RBI collections code, SEBI claims rules, data protection). Goal: audit **every** call, explain each finding, and *prove* the auditor never loses, double-counts, or silently passes a call.

## 2. Solution Approach with Use Case
1. Compliance exports a day's transcripts as JSONL and runs one command.
2. Each call gets one verdict: `PASS`, `WARN` (review queue), `FAIL`, `INVALID` or `ERROR`, with rule, severity, turn number and **masked** evidence.
3. Reviewers open `report.html`, triaging FAILs first.

**Key trade-off:** deterministic rules over an LLM judge: fast, free, reproducible, explainable to a regulator, at the cost of recall on novel phrasing. An LLM second pass on a small slice is the planned extension (§7).

## 3. User Interface Design
CLI plus a static, server-free `report.html`: verdict counts, per-rule accuracy, flagged calls with masked evidence.

## 4. System Architecture & Technical Approach
**Formulation:** each rule is a pure function `PreparedCall → [Violation]`. A verdict is `status_for(max severity)`, a monotone map.

- **Normalisation once per turn:** NFKC folds unicode look-alikes; spoken digit runs become digits ("double five" → "55"; "no one" survives).
- **PII via mathematics, not lookups:** card = Luhn + ISO 7812 issuer prefix; Aadhaar = Verhoeff checksum + keyword/4-4-4 shape; PAN = holder-type structure. All digit-group spans are tried (catches "card + CVV", spoken digits).
- **Scope-aware negation:** a negator cancels a match only in the same clause with no new subject pronoun between ("If you don't pay, *we* will send people" stays a threat). Handles Hindi post-negation; insults are deliberately non-negatable.
- **Ordering rule:** no account amounts before the verification-confirmed turn.
- **Runtime:** pure standard library; `ProcessPoolExecutor` with order-preserving `map`.

## 5. Invariants, Concurrency & Edge Conditions
Each invariant has a property-style test over 1,500 calls across 3 seeds × 2 styles:
1. **Exactly-once:** one verdict per unique `call_id`; 300 replayed duplicates leave counts unchanged.
2. **Conservation:** `verdicts + duplicates + conflicts + rejected == received`.
3. **Fail-closed:** malformed record → `INVALID`; crashing detector → `ERROR`; never `PASS`.
4. **Determinism:** byte-identical output across runs and serial vs parallel; a verdict is independent of batch composition.
5. **Monotone severity:** any HIGH/CRITICAL → `FAIL`.
6. **Zero PII egress:** no evidence string contains ≥9-digit runs or a PAN.

Mutation check: disabling masking, dedupe, or fail-closed each makes these tests fail.

**Edge cases tested:** hour boundaries, silent agent, empty/emoji/20k-char text, customer reading own card, Luhn-invalid card-shaped IDs, late/negated recording notice, full-width unicode.

## 6. Empirical Benchmarks
Environment: Windows laptop, 8 logical CPUs, Python 3.13.15, 4 workers, seed 42.

| Dataset | Calls | Precision | Recall | F1 |
|---|---|---|---|---|
| Dev (phrasing used while building) | 10,000 | 1.000 | 1.000 | 1.000 |
| Holdout (unseen phrasing, Hinglish, ASR noise) | 100,000 | 1.000 | 0.970 | 0.985 |
| Hand-written adversarial | 33 | 1.000 | 0.913 | 0.955 |

- Throughput: **3,972 calls/s**. One day's 100k calls is audited in **25 s** (about 3,400× real-time headroom).
- Single-core latency: p50 548 µs, p95 734 µs, p99 964 µs.
- Holdout weakness: `DISCLOSURE_BEFORE_VERIFY` recall is 0.81, because Hinglish "aapka EMI…" lacks an English "your". This is documented, not tuned away.

**Honest caveat:** synthetic data comes from finite templates, so near-perfect synthetic scores measure *implementation correctness*, not real-world accuracy; the adversarial set and known gaps are the realistic signal.

## 7. Trade-Off Analysis & Scalability Limits
- Regex rules: explainable, deterministic, but brittle to paraphrase ("your neighbours will hear about this" is missed).
- At **10×** (1M/day) compute is still ~4 min/day. Real bottlenecks: (a) **detection coverage** on new phrasing, (b) in-memory dedupe set and single-file I/O.
- **Remediation:** stream from Kafka; dedupe via a unique `call_id` constraint in Postgres/Redis; horizontally scaled stateless workers; LLM second pass on WARN plus a 1–2% random sample; reviewer decisions fed back as labels to measure recall.

## 8. AI Assistance Audit Log
**Tools:** Claude (Anthropic) generated most of the code, tests, and this draft. I reviewed, ran, and debugged everything.

**Flaws found and fixed:**
1. **Negation inside the match:** "Returns are **not** guaranteed" was flagged (199 false positives on dev). The negation check only looked *before* the match, but the pattern began at "returns", so the "not" was inside it. Fix: per-pattern flag where a negator inside the match cancels proximity claims but not phrases like "can't lose", where the negator *is* the claim.
2. **Aadhaar false positives:** 16-digit reference numbers were flagged as Aadhaar, because a 4-4-4 *slice* passes Verhoeff about 10% of the time. Fix: 4-4-4 shape counts only if it is the whole number.
3. **Tautological test:** an AI-written CLI assertion was logically always true (`... is False or ...`), so it could never fail. Rewritten to assert the raw card is absent and the masked form is present.
