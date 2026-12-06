"""Output writers: machine-readable JSON + a small static HTML page for compliance reviewers."""

from __future__ import annotations

import html
import json
import os
from collections import Counter

from .auditor import AuditResult
from .models import Status


def summarize(result: AuditResult) -> dict:
    by_status = Counter(v.status.value for v in result.verdicts)
    by_rule = Counter(x.rule_id for v in result.verdicts for x in v.violations)
    return {
        "records_received": result.received,
        "unique_calls_audited": len(result.verdicts),
        "duplicates_dropped": result.duplicates,
        "conflicting_duplicates": result.conflicting_duplicates,
        "records_rejected": result.rejected,
        "by_status": {s.value: by_status.get(s.value, 0) for s in Status},
        "violations_by_rule": dict(sorted(by_rule.items())),
    }


def write_outputs(result: AuditResult, out_dir: str, extra: dict | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    summary = summarize(result)
    with open(os.path.join(out_dir, "verdicts.jsonl"), "w", encoding="utf-8") as f:
        for v in result.verdicts:
            f.write(json.dumps(v.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
    report = {"summary": summary, **(extra or {})}
    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False, sort_keys=True)
    _write_html(result, summary, extra or {}, os.path.join(out_dir, "report.html"))
    return report


def _write_html(result: AuditResult, summary: dict, extra: dict, path: str, max_rows: int = 200) -> None:
    e = html.escape
    status_rows = "".join(f"<tr><td>{e(k)}</td><td>{v:,}</td></tr>" for k, v in summary["by_status"].items())
    rule_rows = "".join(f"<tr><td>{e(k)}</td><td>{v:,}</td></tr>" for k, v in summary["violations_by_rule"].items())
    metrics_html = ""
    for name, ev in (extra.get("evaluation") or {}).items():
        rows = "".join(
            f"<tr><td>{e(r)}</td><td>{m['precision']:.3f}</td><td>{m['recall']:.3f}</td><td>{m['f1']:.3f}</td>"
            f"<td>{m['tp']}</td><td>{m['fp']}</td><td>{m['fn']}</td></tr>"
            for r, m in ev["per_rule"].items()
        )
        metrics_html += (f"<h2>Accuracy &mdash; {e(name)}</h2><table><tr><th>Rule</th><th>Precision</th><th>Recall</th>"
                         f"<th>F1</th><th>TP</th><th>FP</th><th>FN</th></tr>{rows}</table>")
    flagged = [v for v in result.verdicts if v.status is not Status.PASS][:max_rows]
    call_rows = "".join(
        f"<tr class='{v.status.value.lower()}'><td>{e(v.call_id)}</td><td>{v.status.value}</td><td>"
        + "<br>".join(f"<b>{e(x.rule_id)}</b> (turn {x.turn_index}): {e(x.evidence)}" for x in v.violations)
        + (e(v.error) if v.error else "") + "</td></tr>"
        for v in flagged
    )
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Voice Agent Audit Report</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font-family:system-ui,sans-serif;margin:24px;color:#1b1b1b;background:#fafafa}}
table{{border-collapse:collapse;margin:8px 0 24px;background:#fff}}td,th{{border:1px solid #ddd;padding:6px 10px;text-align:left;font-size:14px}}
th{{background:#f0f0f0}}tr.fail td:nth-child(2){{color:#b00020;font-weight:600}}tr.warn td:nth-child(2){{color:#a15c00;font-weight:600}}
tr.invalid td:nth-child(2),tr.error td:nth-child(2){{color:#555;font-weight:600}}</style></head><body>
<h1>Voice Agent Audit Report</h1>
<p>{summary['unique_calls_audited']:,} unique calls audited &middot; {summary['duplicates_dropped']:,} duplicates dropped &middot;
{summary['records_rejected']:,} rejected. All evidence is PII-masked.</p>
<h2>Verdicts</h2><table><tr><th>Status</th><th>Calls</th></tr>{status_rows}</table>
<h2>Violations by rule</h2><table><tr><th>Rule</th><th>Calls</th></tr>{rule_rows}</table>
{metrics_html}
<h2>Flagged calls (first {max_rows})</h2><table><tr><th>Call</th><th>Status</th><th>Findings</th></tr>{call_rows}</table>
</body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
