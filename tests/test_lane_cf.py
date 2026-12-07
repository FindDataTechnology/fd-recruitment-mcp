"""LANE CF 单文件验收：ApplicationEvent 溯源字段 + LinkedIn 本地 MCP 只读适配器。"""
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from pydantic import ValidationError

from fd_recruitment_mcp import models as M, server, sources as S, store

FIXTURES = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp" / "fixtures"


def _event(**kw):
    base = dict(job_id="j", source="boss", stage="applied", occurred_at="2026-12-06T01:00:00Z",
                recorded_at="2026-12-06T01:00:01Z", evidence="e", evidence_hash="h")
    base.update(kw)
    return base


def test_event_model_requires_provenance():
    ev = M.ApplicationEvent(**_event())
    assert ev.source == "boss" and ev.recorded_at
    for missing in ("source", "recorded_at"):
        with pytest.raises(ValidationError, match=missing):
            M.ApplicationEvent(**{k: v for k, v in _event().items() if k != missing})
    with pytest.raises(ValidationError):
        M.ApplicationEvent(**_event(source="unknown"))


def test_store_migration_on_legacy_db_is_idempotent(tmp_path):
    db = tmp_path / "legacy.db"
    old = sqlite3.connect(db)
    old.executescript("""
        CREATE TABLE job_postings (job_id TEXT PRIMARY KEY, source TEXT NOT NULL,
            source_job_id TEXT, raw_hash TEXT NOT NULL, data TEXT NOT NULL,
            created_at TEXT NOT NULL, UNIQUE (source, source_job_id, raw_hash));
        CREATE TABLE application_events (event_id TEXT PRIMARY KEY, job_id TEXT NOT NULL,
            stage TEXT NOT NULL, occurred_at TEXT NOT NULL, evidence TEXT NOT NULL,
            evidence_hash TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE (job_id, stage, occurred_at, evidence_hash));
    """)
    old.commit()
    old.close()

    c = store.connect(str(db))
    cols = {row[1] for row in c.execute("PRAGMA table_info(application_events)")}
    assert {"source", "recorded_at"} <= cols
    store.connect(str(db))  # 第二次连接不重复加列
    jid = store.upsert_job(c, {"job_id": "j", "source": "linkedin", "raw_hash": "r"})
    store.append_event(c, _event(job_id=jid, source="linkedin", recorded_at="2026-12-07T00:00:00Z"))
    got = store.list_events(c, jid)[0]
    assert got["source"] == "linkedin" and got["recorded_at"] == "2026-12-07T00:00:00Z"


def test_server_records_event_provenance(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "e2e.db"))
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    jid = server.import_job_posting(p["draft_id"], confirm=True)["job_id"]
    ev = server.record_application_event(jid, "applied", "2026-12-06T02:00:00Z", "user clicked apply")
    assert ev["status"] == "ok" and ev["source"] == "boss" and ev["recorded_at"]
    assert server.list_application_events(jid)["events"][0]["source"] == "boss"


@pytest.fixture
def mcp_endpoint(tmp_path):
    token = tmp_path / "token"
    token.write_text("secret\n", encoding="utf-8")
    token.chmod(0o600)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        payload = (FIXTURES / "linkedin_mcp_jobs.json").read_bytes()

        def do_GET(self):
            calls.append(("GET", self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(self.payload)

        def do_POST(self):
            calls.append(("POST", self.path, self.headers.get("Authorization")))
            self.send_response(405)
            self.end_headers()

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/mcp", str(token), calls, srv
    srv.shutdown()
    srv.server_close()


def test_linkedin_mcp_fixture_endpoint_maps_two_jobs(mcp_endpoint):
    endpoint, token, calls, _ = mcp_endpoint
    out = S.linkedin_local_mcp_jobs(endpoint, token, "1.2.3")
    assert out["status"] == "ok" and len(out["jobs"]) == 2
    assert out["tools"] == list(S.READ_TOOLS_LINKEDIN)
    for job in out["jobs"]:
        assert job["source"] == "linkedin" and job["capture_mode"] == "local_mcp"
        assert job["source_tool"] == "linkedin-mcp-server" and job["source_tool_version"] == "1.2.3"
        assert job["captured_at"] and job["raw_hash"] and job["company_anchor"] in M.COMPANY_ANCHORS
        M.JobPosting(**job)  # 载荷满足溯源校验
    assert calls and all(c[0] == "GET" and c[1] == "/mcp" and c[2] == "Bearer secret" for c in calls)


def test_linkedin_mcp_write_tools_filtered_before_any_call(mcp_endpoint):
    endpoint, token, calls, srv = mcp_endpoint
    srv.RequestHandlerClass.payload = (FIXTURES / "linkedin_mcp_search.json").read_bytes()
    out = S.linkedin_local_mcp_jobs(endpoint, token, "1.2.3")
    assert out["status"] == "degraded" and out["code"] == "write_tools_blocked"
    assert "jobs" not in out
    assert calls and all(c[0] == "GET" for c in calls)  # 未发起任何写调用


def test_linkedin_mcp_missing_version_does_not_hit_network(mcp_endpoint):
    endpoint, token, calls, _ = mcp_endpoint
    out = S.linkedin_local_mcp_jobs(endpoint, token, "")
    assert out["status"] == "rejected" and out["code"] == "invalid_payload"
    assert calls == []


def test_linkedin_mcp_unreachable_returns_local_tool_unreachable(tmp_path):
    token = tmp_path / "token"
    token.write_text("secret\n", encoding="utf-8")
    token.chmod(0o600)
    out = S.linkedin_local_mcp_jobs("http://127.0.0.1:1/mcp", str(token), "1.2.3", timeout=0.2)
    assert out["status"] == "degraded" and out["code"] == "local_tool_unreachable"
