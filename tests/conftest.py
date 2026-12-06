import pytest

from voice_audit.auditor import Auditor

OPEN = "Hello, this is Meera from Yubi Finance, this call is recorded."


def make(turns, call_id="t-1", start_hour=11, **extra):
    """Build a raw record. `turns` is a list of (speaker, text); first agent turn discloses recording."""
    return {"call_id": call_id, "start_hour": start_hour,
            "turns": [{"speaker": s, "text": t} for s, t in turns], **extra}


def rules_hit(auditor, turns, **kw):
    return {v.rule_id for v in auditor.audit_record(make(turns, **kw)).violations}


@pytest.fixture(scope="session")
def auditor():
    return Auditor()
