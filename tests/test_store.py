import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import store


def _conn(tmp_path):
    return store.connect(str(tmp_path / "t.db"))


def _job(job_id="j1", raw="abc"):
    return {"job_id": job_id, "source": "boss", "source_job_id": None, "raw_hash": raw,
            "created_at": "2026-12-06T00:00:00Z"}


def test_idempotent_job_insert(tmp_path):
    c = _conn(tmp_path)
    a = store.upsert_job(c, _job())
    b = store.upsert_job(c, _job("j2", "abc"))  # same source_job_id(None)+raw_hash
    assert a == b
    assert store.get_job(c, a)["source"] == "boss"


def test_idempotent_event(tmp_path):
    c = _conn(tmp_path)
    jid = store.upsert_job(c, _job())
    ev = {"job_id": jid, "stage": "applied", "occurred_at": "2026-12-06T01:00:00Z",
          "evidence": "x", "evidence_hash": "h1"}
    e1 = store.append_event(c, ev)
    e2 = store.append_event(c, dict(ev, evidence="x-again"))
    assert e1 == e2
    assert len(store.list_events(c, jid)) == 1


def test_cascade_delete(tmp_path):
    c = _conn(tmp_path)
    jid = store.upsert_job(c, _job())
    store.append_event(c, {"job_id": jid, "stage": "viewed", "occurred_at": "t",
                           "evidence": "e", "evidence_hash": "h2"})
    assert store.delete_job(c, jid) == 1
    assert store.list_events(c, jid) == []


def test_draft_roundtrip(tmp_path):
    c = _conn(tmp_path)
    draft = {"draft_id": "d1", "job": _job(), "missing": ["company_display_name"],
             "raw_hash": "abc", "capture_mode": "manual_paste",
             "created_at": "2026-12-06T00:00:00Z", "expires_at": "2099-01-01T00:00:00Z"}
    store.save_draft(c, draft)
    got = store.load_draft(c, "d1")
    assert got["job"]["source"] == "boss" and got["missing"] == ["company_display_name"]