"""§6.3 ApplicationEvent 扩展列迁移（SQLite）。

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
)
EVENT_INDEX = "idx_application_events_outcome"
EVENT_INDEX_SQL = (
    f"CREATE INDEX IF NOT EXISTS {EVENT_INDEX} "
    "ON application_events (outcome, stage)"
)


def _has_column(conn: sqlite3.Connection, name: str, table: str = "application_events") -> bool:
    return any(row[1] == name for row in conn.execute(f"PRAGMA table_info({table})"))


INTENT_LEASE_COLUMNS = (("lease_id", "TEXT"), ("lease_expires_at", "TEXT"),
                        ("confirmation_jti", "TEXT"))


def up(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='application_intent'").fetchone():
        for name, decl in INTENT_LEASE_COLUMNS:
            if not _has_column(conn, name, "application_intent"):
                conn.execute(f"ALTER TABLE application_intent ADD COLUMN {name} {decl}")
    for name, decl in EVENT_COLUMNS:
        if not _has_column(conn, name):
            conn.execute(f"ALTER TABLE application_events ADD COLUMN {name} {decl}")
    if _has_column(conn, "outcome"):
        conn.execute(
            "UPDATE application_events SET outcome='submitted' "
            "WHERE stage='applied' AND outcome IS NULL"
        )
    conn.execute(EVENT_INDEX_SQL)
    conn.commit()


def down(conn: sqlite3.Connection) -> None:
    conn.execute(f"DROP INDEX IF EXISTS {EVENT_INDEX}")
    for name, _ in reversed(EVENT_COLUMNS):
        if _has_column(conn, name):
            conn.execute(f"ALTER TABLE application_events DROP COLUMN {name}")
    conn.commit()
