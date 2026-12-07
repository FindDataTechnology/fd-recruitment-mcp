import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fd_recruitment_mcp import server, store

FIXTURES = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp" / "fixtures"


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "e2e.db"))


def test_full_flow():
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    assert p["status"] == "ok" and p["job"]["company_anchor"] == "unresolved"
    assert p["job"]["salary_min"] is None

    imp = server.import_job_posting(p["draft_id"], confirm=True)
    assert imp["status"] == "ok"
    jid = imp["job_id"]

    got = server.get_job_posting(jid)
    assert got["status"] == "ok" and got["job"]["capture_mode"] == "manual_paste"

    ev = server.record_application_event(jid, "applied", "2026-12-06T02:00:00Z", "user clicked apply")
    assert ev["status"] == "ok"

    events = server.list_application_events(jid)
    assert len(events["events"]) == 1 and events["events"][0]["stage"] == "applied"


def test_unconfirmed_not_written():
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    out = server.import_job_posting(p["draft_id"], confirm=False)
    assert out["code"] == "confirmation_required"
    assert server.get_job_posting(p["draft_id"])["status"] == "not_found"


def test_import_idempotent_three_times():
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    ids = {server.import_job_posting(p["draft_id"], confirm=True)["job_id"] for _ in range(3)}
    assert len(ids) == 1


def test_expired_draft(tmp_path, monkeypatch):
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    from fd_recruitment_mcp import store
    c = store.connect(str(tmp_path / "e2e.db"))
    d = store.load_draft(c, p["draft_id"])
    d["expires_at"] = "2000-01-01T00:00:00Z"
    store.save_draft(c, d)
    out = server.import_job_posting(p["draft_id"], confirm=True)
    assert out["code"] == "draft_expired"


def test_linkedin_export_preview_single():
    single = ("Title,Company,Location,Date Applied,Status,URL\n"
              "Backend,Acme,S,2026-11-20,Applied,https://www.linkedin.com/jobs/view/3901234567\n")
    p = server.preview_job_posting(single, "linkedin", "user_export")
    assert p["status"] == "ok" and p["job"]["source"] == "linkedin"
    assert p["job"]["capture_mode"] == "user_export"


def test_preview_batch_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "e2e.db"))
    csv = (FIXTURES / "linkedin_jobs.csv").read_text(encoding="utf-8")
    p = server.preview_job_posting(csv, "linkedin", "user_export")
    assert p["status"] == "rejected" and p["code"] == "single_job_only"


def test_preview_writes_no_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "e2e.db"))
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    server.preview_job_posting(text, "boss", "manual_paste")
    c = store.connect(str(tmp_path / "e2e.db"))
    assert c.execute("SELECT COUNT(*) FROM job_postings").fetchone()[0] == 0


def test_list_sources_tool():
    out = server.list_recruitment_sources()
    assert out["status"] == "ok" and len(out["sources"]) == 7


def test_record_event_requires_evidence():
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    imp = server.import_job_posting(p["draft_id"], confirm=True)
    jid = imp["job_id"]
    out = server.record_application_event(jid, "applied", "2026-12-06T02:00:00Z", "")
    assert out["code"] == "evidence_required"