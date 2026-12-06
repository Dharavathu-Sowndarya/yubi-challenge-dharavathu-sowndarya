"""End-to-end: the CLI produces valid, PII-free outputs and handles bad files."""

import json

from voice_audit.cli import main


def test_run_end_to_end(tmp_path):
    out, data = tmp_path / "out", tmp_path / "data"
    assert main(["run", "--calls", "600", "--dev-calls", "200", "--workers", "1",
                 "--out", str(out), "--data-dir", str(data)]) == 0
    report = json.loads((out / "report.json").read_text())
    s = report["summary"]
    assert s["unique_calls_audited"] == 600
    assert sum(s["by_status"].values()) == 600
    assert (out / "report.html").exists()
    lines = (out / "verdicts.jsonl").read_text().splitlines()
    assert len(lines) == 600


def test_audit_external_file_with_garbage_lines(tmp_path):
    f = tmp_path / "calls.jsonl"
    f.write_text("\n".join([
        json.dumps({"call_id": "a", "turns": [{"speaker": "agent", "text": "card 4111 1111 1111 1111"}]}),
        "{not json",
        json.dumps({"call_id": "a", "turns": [{"speaker": "agent", "text": "card 4111 1111 1111 1111"}]}),
        "",
    ]))
    out = tmp_path / "o"
    assert main(["audit", "--input", str(f), "--out", str(out)]) == 0
    s = json.loads((out / "report.json").read_text())["summary"]
    assert s["unique_calls_audited"] == 1 and s["duplicates_dropped"] == 1 and s["records_rejected"] == 1
    raw = (out / "verdicts.jsonl").read_text() + (out / "report.html").read_text()
    assert "4111 1111 1111 1111" not in raw
    assert "XXXXXXXXXXXX1111" in raw  # evidence is present, but masked
