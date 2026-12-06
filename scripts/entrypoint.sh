#!/bin/sh
# One-command evaluation: tests (incl. invariants) must pass before the pipeline runs.
set -e
echo "=== 1/3 test suite ==="
python -m pytest -q
echo
echo "=== 2/3 end-to-end pipeline (100,000 holdout calls = one day of traffic) ==="
python -m voice_audit run "$@"
echo
echo "=== 3/3 hand-written adversarial set ==="
python -m voice_audit audit --input data/adversarial_calls.jsonl --out out/adversarial
