"""§6.3 ApplicationEvent 扩展：迁移 up/down + 旧数据回填 + 事件读视图。"""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import migrations, models as M, store  # noqa: E402


def _old_db(tmp_path):
    """造一张没有 §6.3 扩展列的旧表，塞入 applied 与 viewed 两行。"""
    conn = sqlite3.connect(str(tmp_path / "old.db"))
    conn.executescript("""
    CREATE TABLE job_postings (job_id TEXT PRIMARY KEY, source TEXT NOT NULL,
        source_job_id TEXT, raw_hash TEXT NOT NULL, data TEXT NOT NULL,
        created_at TEXT NOT NULL, UNIQUE (source, source_job_id, raw_hash));
    CREATE TABLE application_events (event_id TEXT PRIMARY KEY, job_id TEXT NOT NULL,
        stage TEXT NOT NULL, occurred_at TEXT NOT NULL, evidence TEXT NOT NULL,
        evidence_hash TEXT NOT NULL, created_at TEXT NOT NULL,
        UNIQUE (job_id, stage, occurred_at, evidence_hash));
    INSERT INTO job_postings VALUES ('j1','boss',NULL,'r','{}','t');
    INSERT INTO application_events VALUES ('e1','j1','applied','t1','e','h1','t');
    INSERT INTO application_events VALUES ('e2','j1','viewed','t2','e','h2','t');
    """)
    conn.commit()
    return conn


def test_up_backfills_only_applied(tmp_path):
    conn = _old_db(tmp_path)
    migrations.up(conn)
    outcomes = dict(conn.execute("SELECT event_id, outcome FROM application_events"))
    assert outcomes == {"e1": "submitted", "e2": None}
    migrations.up(conn)  # 幂等
    assert dict(conn.execute("SELECT event_id, outcome FROM application_events")) == outcomes
    # 索引存在
    idx = {r[1] for r in conn.execute("PRAGMA index_list(application_events)")}
    assert migrations.EVENT_INDEX in idx


def test_down_removes_columns(tmp_path):
    conn = _old_db(tmp_path)
    migrations.up(conn)
    migrations.down(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(application_events)")}
    assert not set(dict(migrations.EVENT_COLUMNS)) & cols
    idx = {r[1] for r in conn.execute("PRAGMA index_list(application_events)")}
    assert migrations.EVENT_INDEX not in idx
    migrations.down(conn)  # 幂等


def test_connect_upgrades_old_db(tmp_path):
    path = str(tmp_path / "old.db")
    conn = _old_db(tmp_path)
    conn.close()
    upgraded = store.connect(path)
    assert dict(upgraded.execute("SELECT event_id, outcome FROM application_events")) == {
        "e1": "submitted", "e2": None}


def test_new_event_roundtrip(tmp_path):
    conn = store.connect(str(tmp_path / "t.db"))
    store.upsert_job(conn, {"job_id": "j1", "source": "boss", "source_job_id": None,
                            "raw_hash": "r", "created_at": "t"})
    store.append_event(conn, {"job_id": "j1", "stage": "applied", "occurred_at": "t1",
                              "evidence": "e", "evidence_hash": "h1", "outcome": "unknown",
                              "source_tool": "boss", "source_tool_version": "2.1",
                              "executed_at": "t1", "verification_required": True})
    ev = store.list_events(conn, "j1")[0]
    assert ev["outcome"] == "unknown" and ev["verification_required"] == 1
    assert ev["source_tool"] == "boss" and ev["source_tool_version"] == "2.1"
    assert ev["executed_at"] == "t1"


def test_model_outcome_stage_consistency():
    base = dict(job_id="j", stage="applied", occurred_at="t", evidence="e",
                evidence_hash="h")
    with pytest.raises(Exception):
        M.ApplicationEvent(source="boss", recorded_at="2026-12-07T00:00:00Z", **base, outcome="blocked")
    with pytest.raises(Exception):
        M.ApplicationEvent(source="boss", recorded_at="2026-12-07T00:00:00Z", **base, outcome="unknown")  # 缺 verification_required
    ev = M.ApplicationEvent(source="boss", recorded_at="2026-12-07T00:00:00Z", **base, outcome="unknown", verification_required=True)
    assert ev.verification_required is True
