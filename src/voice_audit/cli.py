"""Command-line entry point.

  python -m voice_audit run                      # full demo: generate -> audit -> evaluate -> benchmark
  python -m voice_audit audit --input calls.jsonl --out out/   # audit ANY external JSONL file
  python -m voice_audit generate --n 1000 --style holdout --out data/x.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time

from . import __version__
from .auditor import Auditor, audit_records
from .generator import generate, write_jsonl
from .metrics import evaluate, percentiles
from .report import write_outputs


def _read_jsonl(path: str) -> list:
    out = []
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                out.append({"__malformed_line__": line_no})  # becomes a rejected record, not a crash
    return out


def _latency_sample(records: list, n: int = 5000) -> dict:
    a = Auditor()
    samples = []
    for r in records[:n]:
        t0 = time.perf_counter_ns()
        a.audit_record(r)
        samples.append(time.perf_counter_ns() - t0)
    return percentiles(samples)


def cmd_run(args: argparse.Namespace) -> int:
    t_start = time.perf_counter()
    env = {"python": platform.python_version(), "platform": platform.platform(), "cpu_count": os.cpu_count(),
           "workers": args.workers, "seed": args.seed, "version": __version__}
    print(f"voice_audit {__version__} | python {env['python']} | cpus {env['cpu_count']} | seed {args.seed}")

    evaluation, throughput = {}, {}
    all_verdicts_result = None
    for style, n in (("dev", args.dev_calls), ("holdout", args.calls)):
        t0 = time.perf_counter()
        labeled = list(generate(n, seed=args.seed, style=style))
        gen_s = time.perf_counter() - t0
        records = [c.record for c in labeled]
        t0 = time.perf_counter()
        result = audit_records(records, workers=args.workers)
        audit_s = time.perf_counter() - t0
        ev = evaluate(result.verdicts, {c.record["call_id"]: c.labels for c in labeled})
        evaluation[style] = ev
        throughput[style] = {"calls": n, "generate_s": round(gen_s, 2), "audit_s": round(audit_s, 2),
                             "calls_per_sec": round(n / audit_s) if audit_s else None}
        m = ev["micro"]
        print(f"\n[{style}] {n:,} calls audited in {audit_s:.2f}s ({throughput[style]['calls_per_sec']:,} calls/s)"
              f"  micro P={m['precision']:.3f} R={m['recall']:.3f} F1={m['f1']:.3f}")
        print(f"  {'rule':<26}{'prec':>7}{'recall':>8}{'tp':>7}{'fp':>6}{'fn':>6}")
        for rule, c in ev["per_rule"].items():
            print(f"  {rule:<26}{c['precision']:>7.3f}{c['recall']:>8.3f}{c['tp']:>7}{c['fp']:>6}{c['fn']:>6}")
        if style == "holdout":
            all_verdicts_result = result
            os.makedirs(args.data_dir, exist_ok=True)
            write_jsonl(os.path.join(args.data_dir, "holdout_sample.jsonl"), labeled[:200])

    latency = _latency_sample([c.record for c in generate(5000, seed=args.seed + 1, style="holdout")])
    daily = 100_000
    hp = throughput["holdout"]["calls_per_sec"] or 1
    capacity = {"daily_target_calls": daily, "seconds_to_audit_daily_volume": round(daily / hp, 2),
                "headroom_x_vs_realtime": round(hp / (daily / 86400), 1)}
    print(f"\nper-call latency (single core): {latency}")
    print(f"100k calls/day = {daily / 86400:.2f} calls/s; measured {hp:,} calls/s -> "
          f"{capacity['headroom_x_vs_realtime']:,}x headroom, full day audited in {capacity['seconds_to_audit_daily_volume']}s")

    report = write_outputs(all_verdicts_result, args.out, {
        "environment": env, "evaluation": evaluation, "throughput": throughput,
        "latency_single_core": latency, "capacity": capacity,
    })
    s = report["summary"]
    print(f"\nholdout verdicts: {s['by_status']}")
    print(f"outputs written to {args.out}/ (report.json, report.html, verdicts.jsonl)")
    print(f"total wall time {time.perf_counter() - t_start:.1f}s")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    records = _read_jsonl(args.input)
    t0 = time.perf_counter()
    result = audit_records(records, workers=args.workers)
    dt = time.perf_counter() - t0
    extra = {}
    if all(isinstance(r, dict) and "labels" in r for r in records):  # labelled file -> also score it
        extra["evaluation"] = {os.path.basename(args.input): evaluate(
            result.verdicts, {r["call_id"]: r["labels"] for r in records if "call_id" in r})}
    report = write_outputs(result, args.out, extra)
    print(json.dumps(report["summary"], indent=2))
    if "evaluation" in extra:
        print(json.dumps(next(iter(extra["evaluation"].values()))["micro"], indent=2))
    print(f"audited in {dt:.2f}s -> {args.out}/")
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    calls = list(generate(args.n, seed=args.seed, style=args.style))
    write_jsonl(args.out, calls, with_labels=not args.no_labels)
    print(f"wrote {len(calls):,} calls to {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="voice_audit", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="end-to-end demo on generated data")
    r.add_argument("--calls", type=int, default=100_000, help="holdout calls (default: one day of traffic)")
    r.add_argument("--dev-calls", type=int, default=10_000)
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--workers", type=int, default=max(1, min(4, os.cpu_count() or 1)))
    r.add_argument("--out", default="out")
    r.add_argument("--data-dir", default="data")
    r.set_defaults(fn=cmd_run)

    a = sub.add_parser("audit", help="audit an external JSONL file")
    a.add_argument("--input", required=True)
    a.add_argument("--out", default="out")
    a.add_argument("--workers", type=int, default=1)
    a.set_defaults(fn=cmd_audit)

    g = sub.add_parser("generate", help="write synthetic labelled calls")
    g.add_argument("--n", type=int, default=1000)
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--style", choices=["dev", "holdout"], default="dev")
    g.add_argument("--no-labels", action="store_true")
    g.add_argument("--out", required=True)
    g.set_defaults(fn=cmd_generate)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
