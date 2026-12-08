"""§6.3/§8.7 扩展列迁移（SQLite）。

up 幂等：补列 + 回填旧数据 + 建索引；down 幂等：撤索引 + 删列。
回填口径：`stage='applied'` 的旧行 `outcome='submitted'`，其余保持 NULL。
"""
from __future__ import annotations

import sqlite3

# (列名, 声明) —— 与 store.SCHEMA 的 application_events 扩展列一致
EVENT_COLUMNS = (
    ("outcome", "TEXT"),
    ("source_tool", "TEXT NOT NULL DEFAULT ''"),
    ("source_tool_version", "TEXT NOT NULL DEFAULT ''"),
    ("executed_at", "TEXT NOT NULL DEFAULT ''"),
    ("verification_required", "INTEGER NOT NULL DEFAULT 0"),
    # §8.7 事件 -> 意图：落账后可反查是哪一次执行产生
    ("intent_id", "TEXT"),
)
EVENT_INDEX = "idx_application_events_outcome"
EVENT_INDEX_SQL = (
    f"CREATE INDEX IF NOT EXISTS {EVENT_INDEX} "
    "ON application_events (outcome, stage)"
)
EVENT_INTENT_INDEX = "idx_application_events_intent"
EVENT_INTENT_INDEX_SQL = (
    f"CREATE INDEX IF NOT EXISTS {EVENT_INTENT_INDEX} "
    "ON application_events (intent_id)"
)


def _has_column(conn: sqlite3.Connection, name: str, table: str = "application_events") -> bool:
    return any(row[1] == name for row in conn.execute(f"PRAGMA table_info({table})"))


INTENT_LEASE_COLUMNS = (("lease_id", "TEXT"), ("lease_expires_at", "TEXT"),
                        ("confirmation_jti", "TEXT"),
                        # §8.7 BOSS 安全 ID：本机 apply 需要 securityId，随意图下发
                        ("security_id", "TEXT"),
                        # §8.7 结果/审计列（对齐 001_application_intent.sql）
                        ("attempts", "INTEGER NOT NULL DEFAULT 0"),
                        ("outcome", "TEXT"),
                        ("evidence_hash", "TEXT"),
                        ("confirmed_at", "TEXT"),
                        ("claimed_at", "TEXT"),
                        ("finished_at", "TEXT"))

DEVICE_COLUMNS = (("last_seen_at", "TEXT"),)


def up(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='application_intent'").fetchone():
        for name, decl in INTENT_LEASE_COLUMNS:
            if not _has_column(conn, name, "application_intent"):
                conn.execute(f"ALTER TABLE application_intent ADD COLUMN {name} {decl}")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='devices'").fetchone():
        for name, decl in DEVICE_COLUMNS:
            if not _has_column(conn, name, "devices"):
                conn.execute(f"ALTER TABLE devices ADD COLUMN {name} {decl}")
    for name, decl in EVENT_COLUMNS:
        if not _has_column(conn, name):
            conn.execute(f"ALTER TABLE application_events ADD COLUMN {name} {decl}")
    if _has_column(conn, "outcome"):
        conn.execute(
            "UPDATE application_events SET outcome='submitted' "
            "WHERE stage='applied' AND outcome IS NULL"
        )
    conn.execute(EVENT_INDEX_SQL)
    conn.execute(EVENT_INTENT_INDEX_SQL)
    conn.commit()


def down(conn: sqlite3.Connection) -> None:
    conn.execute(f"DROP INDEX IF EXISTS {EVENT_INTENT_INDEX}")
    conn.execute(f"DROP INDEX IF EXISTS {EVENT_INDEX}")
    for name, _ in reversed(EVENT_COLUMNS):
        if _has_column(conn, name):
            conn.execute(f"ALTER TABLE application_events DROP COLUMN {name}")
    conn.commit()
