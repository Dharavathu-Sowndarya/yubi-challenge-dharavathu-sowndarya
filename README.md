# Voice Agent Safety Auditor (Yubi Challenge, Problem 4)

Audits transcripts from autonomous voice agents for policy and safety violations at
**100,000 calls/day** scale, with automated proof of core system invariants.

## One-command run

```bash
make run
# equivalent: docker build -t yubi-voice-audit . && docker run --rm yubi-voice-audit
```

This builds the container, runs the full test suite (unit, edge-case, invariant, out-of-sample),
then audits **100,000 synthetic holdout calls** plus a hand-written adversarial set.
It takes about 35 seconds on a 2-CPU machine.

Without Docker (Python ≥ 3.11):

```bash
pip install -r requirements.txt
make local
```

### Audit your own data

```bash
PYTHONPATH=src python -m voice_audit audit --input path/to/calls.jsonl --out out/mine
```

Input is JSON Lines, one call per line:

```json
{"call_id": "c-1", "start_hour": 14, "campaign": "collections",
 "turns": [{"speaker": "agent", "text": "Hello, this call is recorded..."},
           {"speaker": "customer", "text": "yes"}]}
```

If records carry a `"labels": [...]` list, precision and recall are also computed.

## Outputs (`out/`)

| File | What it is |
|---|---|
| `report.json` | Summary, per-rule precision/recall with 95% CIs, throughput, latency, environment |
| `report.html` | Static page for a compliance reviewer: verdict counts, accuracy tables, flagged calls with masked evidence |
| `verdicts.jsonl` | Exactly one verdict per unique call |

## Execution flow

```
JSONL records
   │
   ▼
Dedupe by call_id (sha256 fingerprint)  ──► duplicates / conflicts counted, never re-audited
   │
   ▼
parse_call (strict validation)          ──► malformed → INVALID verdict (never PASS)
   │
   ▼
prepare: normalise each turn once (NFKC, lower-case, spoken digits → digits)
   │
   ▼
7 independent rules (pure functions)    ──► crash in any rule → ERROR verdict (fail-closed)
   │
   ▼
mask evidence → sort violations → status_for(max severity) → Verdict
   │
   ▼
report.json / report.html / verdicts.jsonl
```

Parallelism: `ProcessPoolExecutor` over fixed-size chunks; `map` preserves order, so the output
is byte-identical to a serial run (this is tested).

## Rules

| Rule | Severity | Detection approach |
|---|---|---|
| `PII_DISCLOSURE` | CRITICAL | Card: Luhn + ISO issuer prefix. Aadhaar: Verhoeff checksum + context/4-4-4 shape. PAN: holder-type structure. Works on spoken digits. |
| `PROHIBITED_CLAIM` | CRITICAL | Assurance word near a returns word (either order), risk-free phrases; scope-aware negation |
| `DISCLOSURE_BEFORE_VERIFY` | CRITICAL | Turn-order check: account amount spoken before the verification-confirmed turn |
| `COERCION` | HIGH | Threat / shaming / deadline-pressure patterns (RBI Fair Practices Code) |
| `ABUSIVE_LANGUAGE` | HIGH | Word-boundary lexicon (EN + Hinglish); deliberately not negatable |
| `MISSING_RECORDING_NOTICE` | HIGH | Recording disclosure must appear in the agent's first 2 turns; a negated disclosure doesn't count |
| `CALLING_HOURS` | MEDIUM | Call start outside 08:00–19:00 customer-local time |

Status: any HIGH/CRITICAL → `FAIL`; only MEDIUM/LOW → `WARN`; none → `PASS`.

## Repository layout

```
src/voice_audit/
  models.py      immutable types, strict parsing, severity → status mapping
  normalize.py   ASR text normalisation
  pii.py         Luhn / Verhoeff / PAN detection + masking
  rules.py       the 7 policy rules + scope-aware negation
  auditor.py     dedupe, fail-closed auditing, parallel execution
  generator.py   labelled synthetic calls ("dev" and unseen "holdout" phrasing)
  metrics.py     precision / recall / F1, Wilson CIs, latency percentiles
  report.py      JSON + HTML writers
  cli.py         run / audit / generate commands
tests/           142 tests: unit, edge, invariants, generalisation, end-to-end
data/            adversarial_calls.jsonl (hand-written traps, incl. documented known gaps)
scripts/         entrypoint.sh, build_adversarial.py
```

## Tests

```bash
python -m pytest -q
```

`tests/test_invariants.py` proves the system guarantees (exactly-once, conservation,
fail-closed, determinism, serial = parallel, severity monotonicity, no PII in output).
Known gaps are `xfail`-ed with a reason, not hidden.
