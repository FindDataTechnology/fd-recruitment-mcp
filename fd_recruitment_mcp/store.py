"""招聘来源账本（SQLite 开发 / 可换 PG 生产）的领域核心。

纯 sqlite3，无网络、无框架。来源 / MCP 面（server.py、cli.py）是这层的薄壳。

幂等键：
- job_postings: (source, source_job_id, raw_hash)；无 source_job_id（手动粘贴）时以 raw_hash 判重。
- application_events: (job_id, stage, occurred_at, evidence_hash)。

只保证：重复导入返回既有 id，不重复写入；删除岗位级联删事件。
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS job_postings (
    job_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_job_id TEXT,
    raw_hash TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (source, source_job_id, raw_hash)
);
CREATE TABLE IF NOT EXISTS application_events (
    event_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    evidence TEXT NOT NULL,
    evidence_hash TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (job_id, stage, occurred_at, evidence_hash),
    FOREIGN KEY (job_id) REFERENCES job_postings(job_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS import_drafts (
    draft_id TEXT PRIMARY KEY,
    job TEXT NOT NULL,
    missing TEXT NOT NULL,
    raw_hash TEXT NOT NULL,
    capture_mode TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
"""


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    # 已有库的表是加列前的旧形状，SQLite 的 CREATE TABLE IF NOT EXISTS 不会补列。
    present = {row[1] for row in conn.execute("PRAGMA table_info(application_events)")}
    for col in ("source", "recorded_at"):
        if col not in present:
            conn.execute(f"ALTER TABLE application_events ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    conn.commit()
    return conn


class NotFound(Exception):
    pass


def _dump(job: dict) -> str:
    return json.dumps(job, ensure_ascii=False, sort_keys=True)


def upsert_job(conn: sqlite3.Connection, job: dict, captured_at: str = "") -> str:
    """幂等落库一条岗位。命中幂等键返回既有 job_id。"""
    row = conn.execute(
        "SELECT job_id FROM job_postings WHERE source=? AND source_job_id IS ? AND raw_hash=?",
        (job["source"], job.get("source_job_id"), job["raw_hash"]),
    ).fetchone()
    if row:
        return row[0]
    job_id = job.get("job_id") or job["raw_hash"]
    conn.execute(
        "INSERT INTO job_postings (job_id, source, source_job_id, raw_hash, data, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (job_id, job["source"], job.get("source_job_id"), job["raw_hash"],
         _dump(job), captured_at or job.get("created_at", "")),
    )
    conn.commit()
    return job_id


def get_job(conn: sqlite3.Connection, job_id: str) -> dict | None:
    row = conn.execute(
        "SELECT data FROM job_postings WHERE job_id=?", (job_id,)).fetchone()
    return json.loads(row[0]) if row else None


def delete_job(conn: sqlite3.Connection, job_id: str) -> int:
    cur = conn.execute("DELETE FROM job_postings WHERE job_id=?", (job_id,))
    conn.commit()
    return cur.rowcount


def append_event(conn: sqlite3.Connection, event: dict) -> str:
    """幂等追加一条投递事件；命中幂等键返回既有 event_id。"""
    row = conn.execute(
        "SELECT event_id FROM application_events "
        "WHERE job_id=? AND stage=? AND occurred_at=? AND evidence_hash=?",
        (event["job_id"], event["stage"], event["occurred_at"], event["evidence_hash"]),
    ).fetchone()
    if row:
        return row[0]
    event_id = event.get("event_id") or f"{event['job_id']}:{event['stage']}:{event['occurred_at']}"
    conn.execute(
        "INSERT INTO application_events (event_id, job_id, stage, occurred_at, evidence, evidence_hash, source, recorded_at, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (event_id, event["job_id"], event["stage"], event["occurred_at"],
         event["evidence"], event["evidence_hash"], event.get("source", ""),
         event.get("recorded_at") or event.get("created_at", ""), event.get("created_at", "")),
    )
    conn.commit()
    return event_id


def list_events(conn: sqlite3.Connection, job_id: str | None = None) -> list[dict]:
    if job_id:
        rows = conn.execute(
            "SELECT data FROM (SELECT json_object('event_id', event_id, 'job_id', job_id, 'stage', stage, "
            "'occurred_at', occurred_at, 'recorded_at', recorded_at, 'source', source, "
            "'evidence', evidence, 'evidence_hash', evidence_hash) AS data "
            "FROM application_events WHERE job_id=? ORDER BY occurred_at)", (job_id,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT json_object('event_id', event_id, 'job_id', job_id, 'stage', stage, "
            "'occurred_at', occurred_at, 'recorded_at', recorded_at, 'source', source, "
            "'evidence', evidence, 'evidence_hash', evidence_hash) AS data "
            "FROM application_events ORDER BY occurred_at").fetchall()
    return [json.loads(r[0]) for r in rows]


def save_draft(conn: sqlite3.Connection, draft: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO import_drafts (draft_id, job, missing, raw_hash, capture_mode, created_at, expires_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (draft["draft_id"], _dump(draft["job"]), json.dumps(draft.get("missing", []), ensure_ascii=False),
         draft["raw_hash"], draft["capture_mode"], draft["created_at"], draft["expires_at"]),
    )
    conn.commit()


def load_draft(conn: sqlite3.Connection, draft_id: str) -> dict | None:
    row = conn.execute(
        "SELECT job, missing, raw_hash, capture_mode, created_at, expires_at FROM import_drafts WHERE draft_id=?",
        (draft_id,)).fetchone()
    if not row:
        return None
    return {
        "draft_id": draft_id,
        "job": json.loads(row[0]),
        "missing": json.loads(row[1]),
        "raw_hash": row[2],
        "capture_mode": row[3],
        "created_at": row[4],
        "expires_at": row[5],
    }