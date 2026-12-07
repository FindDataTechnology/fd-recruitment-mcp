"""§2.1 Postgres 迁移契约：001_application_intent.sql 的 DDL 与回滚。

本机无 PG，用 sqlite3 逐语句执行验证结构（CHECK/partial unique index 语义一致）；
生产执行面见 migrations/001_application_intent.sql。
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "migrations" / "001_application_intent.sql"
DOWN = ROOT / "migrations" / "001_application_intent.down.sql"

REQUIRED_COLUMNS = {
    "id", "user_id", "device_id", "source", "job_id", "resume_ref_hash",
    "answers_hash", "payload_hash", "state", "confirmation_jti", "lease_id",
    "lease_expires_at", "attempts", "outcome", "evidence_hash", "error_code",
    "created_at", "confirmed_at", "claimed_at", "finished_at",
}

KEY = ("u1", "boss", "job-1", "resume-hash-1")


def _db():
    return sqlite3.connect(":memory:")


def test_migration_sql_exists():
    assert SQL.is_file() and SQL.stat().st_size > 0
    assert DOWN.is_file() and DOWN.stat().st_size > 0


def test_required_columns():
    sql = SQL.read_text(encoding="utf-8")
    cols = set(line.split()[0] for line in sql.splitlines()
               if line.startswith("    ") and line.split())
    assert not (REQUIRED_COLUMNS - cols), f"缺列 {sorted(REQUIRED_COLUMNS - cols)}"


def test_partial_and_device_unique_indexes():
    sql = SQL.read_text(encoding="utf-8")
    assert "CREATE UNIQUE INDEX" in sql
    assert "WHERE state NOT IN" in sql  # 同岗位非终态唯一
    assert "application_intent_device_active" in sql  # 同设备只允许一个 claimed/running


def _insert(conn, key=KEY, state="queued"):
    conn.execute(
        "INSERT INTO application_intent "
        "(id, user_id, device_id, source, job_id, resume_ref_hash, answers_hash, "
        "payload_hash, state, created_at) VALUES (?,?,?,?,?,?,?,?,?, datetime('now'))",
        (f"id-{conn.total_changes}",) + ("dev-1",) + key + ("ah", "ph", state),
    )


def test_up_creates_table_and_down_drops():
    conn = _db()
    try:
        conn.executescript(SQL.read_text(encoding="utf-8"))
        names = {r[1] for r in conn.execute("PRAGMA table_info(application_intent)")}
        assert REQUIRED_COLUMNS <= names
        conn.executescript(DOWN.read_text(encoding="utf-8"))
        assert conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='application_intent'"
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_duplicate_non_terminal_rejected():
    conn = _db()
    try:
        conn.executescript(SQL.read_text(encoding="utf-8"))
        _insert(conn, state="queued")
        try:
            _insert(conn, state="queued")
            raise AssertionError("同键非终态重复插入未被拒")
        except sqlite3.IntegrityError:
            pass
    finally:
        conn.close()


def test_duplicate_after_terminal_allowed():
    conn = _db()
    try:
        conn.executescript(SQL.read_text(encoding="utf-8"))
        _insert(conn, state="succeeded")
        _insert(conn, state="queued")
    finally:
        conn.close()


def test_distinct_key_allowed():
    conn = _db()
    try:
        conn.executescript(SQL.read_text(encoding="utf-8"))
        _insert(conn, key=("u1", "boss", "job-1", "resume-hash-1"), state="queued")
        _insert(conn, key=("u1", "boss", "job-2", "resume-hash-2"), state="queued")
    finally:
        conn.close()


def test_device_active_unique():
    conn = _db()
    try:
        conn.executescript(SQL.read_text(encoding="utf-8"))
        # 同设备两个 queued 允许（只有 claimed/running 唯一）
        _insert(conn, key=("u1", "boss", "job-1", "resume-hash-1"), state="queued")
        _insert(conn, key=("u1", "boss", "job-2", "resume-hash-2"), state="queued")
        # job-1 claim 后，同设备 job-2 claim 被拒
        conn.execute("UPDATE application_intent SET state='claimed' WHERE job_id='job-1'")
        conn.commit()
        try:
            conn.execute("UPDATE application_intent SET state='claimed' WHERE job_id='job-2'")
            conn.commit()
            raise AssertionError("同设备第二个 claimed 未被拒")
        except sqlite3.IntegrityError:
            pass
    finally:
        conn.close()