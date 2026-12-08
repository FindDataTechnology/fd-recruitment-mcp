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
from datetime import datetime, timezone
from typing import Any, Iterable

from . import migrations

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
    -- §6.3 扩展列；由 migrations.up() 回填旧数据的 outcome
    outcome TEXT,
    source_tool TEXT NOT NULL DEFAULT '',
    source_tool_version TEXT NOT NULL DEFAULT '',
    executed_at TEXT NOT NULL DEFAULT '',
    verification_required INTEGER NOT NULL DEFAULT 0,
    -- §8.7 结果落账：把 application_events 行与产生它的 intent 对上
    intent_id TEXT,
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
-- §1.2 配对码（8 位数字、10 分钟 TTL、一次性、绑定 user_id）
CREATE TABLE IF NOT EXISTS pairing_codes (
    code TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT
);
CREATE INDEX IF NOT EXISTS pairing_codes_user_expires ON pairing_codes (user_id, expires_at);
-- §1.3/§1.6 设备身份：token 只存 sha256(token+pepper)，revoked=1 后该设备一切 token 校验失败（claim 401）
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    -- §4.2/§8.7 设备在线判定：最近一次配对/claim/status/heartbeat 时间
    last_seen_at TEXT
);
CREATE INDEX IF NOT EXISTS devices_user_revoked ON devices (user_id, revoked);
-- §2.2 投递意图（SQLite 开发镜像；列语义对齐 001_application_intent.sql）
CREATE TABLE IF NOT EXISTS application_intent (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    device_id TEXT,
    source TEXT NOT NULL,
    job_id TEXT NOT NULL,
    security_id TEXT,
    resume_ref_hash TEXT NOT NULL,
    answers_hash TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'awaiting_confirmation',
    preview TEXT NOT NULL,
    error_code TEXT,
    result TEXT,
    lease_id TEXT,
    lease_expires_at TEXT,
    confirmation_jti TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    outcome TEXT,
    evidence_hash TEXT,
    confirmed_at TEXT,
    claimed_at TEXT,
    finished_at TEXT,
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS application_intent_one_active
    ON application_intent (user_id, source, job_id, resume_ref_hash)
    WHERE state NOT IN ('succeeded', 'failed', 'unknown', 'cancelled');
-- §2.6 同一设备只允许一个 active 意图（claimed/running）
CREATE UNIQUE INDEX IF NOT EXISTS application_intent_device_active
    ON application_intent (device_id)
    WHERE state IN ('claimed', 'running');
-- §6.5 意图状态迁移留痕（审计时间线）
CREATE TABLE IF NOT EXISTS intent_audit (
    audit_id TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL,
    from_state TEXT,
    to_state TEXT NOT NULL,
    error_code TEXT,
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS intent_audit_intent ON intent_audit (intent_id, occurred_at);
"""


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=5)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    migrations.up(conn)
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
        "INSERT INTO application_events (event_id, job_id, stage, occurred_at, evidence, evidence_hash, source, recorded_at, "
        "created_at, outcome, source_tool, source_tool_version, executed_at, verification_required, intent_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (event_id, event["job_id"], event["stage"], event["occurred_at"],
         event["evidence"], event["evidence_hash"], event.get("source", ""),
         event.get("recorded_at") or event.get("created_at", ""), event.get("created_at", ""),
         event.get("outcome", "submitted"), event.get("source_tool", ""),
         event.get("source_tool_version", ""), event.get("executed_at", ""),
         int(bool(event.get("verification_required", False))), event.get("intent_id")),
    )
    conn.commit()
    return event_id


# §6.3 扩展列的读视图字段（与 migrations.EVENT_COLUMNS 对齐）
EVENT_EXTRA_COLS = ("source", "recorded_at", "outcome", "source_tool", "source_tool_version", "executed_at",
                    "verification_required", "intent_id")


def list_events(conn: sqlite3.Connection, job_id: str | None = None) -> list[dict]:
    cols = ("'event_id', event_id, 'job_id', job_id, 'stage', stage, "
            "'occurred_at', occurred_at, 'evidence', evidence, 'evidence_hash', evidence_hash, "
            + ", ".join(f"'{c}', {c}" for c in EVENT_EXTRA_COLS))
    if job_id:
        rows = conn.execute(
            f"SELECT data FROM (SELECT json_object({cols}) AS data "
            "FROM application_events WHERE job_id=? ORDER BY occurred_at)", (job_id,)).fetchall()
    else:
        rows = conn.execute(
            f"SELECT json_object({cols}) AS data "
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


# ---- §2.2 投递意图持久化 ----

INTENT_COLS = ("id", "user_id", "device_id", "source", "job_id", "security_id",
               "resume_ref_hash", "answers_hash", "payload_hash", "state", "preview",
               "error_code", "result", "lease_id", "lease_expires_at", "confirmation_jti",
               "attempts", "outcome", "evidence_hash", "confirmed_at", "claimed_at",
               "finished_at", "created_at")


def insert_intent(conn: sqlite3.Connection, intent: dict) -> str:
    cols = ",".join(INTENT_COLS)
    marks = ",".join("?" for _ in INTENT_COLS)
    values = {c: intent.get(c) for c in INTENT_COLS}
    values["attempts"] = intent.get("attempts", 0)
    conn.execute(
        f"INSERT INTO application_intent ({cols}) VALUES ({marks})",
        tuple(values[c] for c in INTENT_COLS),
    )
    conn.commit()
    append_intent_audit(conn, intent["id"], None, intent["state"],
                        error_code=intent.get("error_code"),
                        occurred_at=intent.get("created_at", ""))
    return intent["id"]


def append_intent_audit(conn: sqlite3.Connection, intent_id: str,
                        from_state: str | None, to_state: str, *,
                        error_code: str | None = None,
                        occurred_at: str = "") -> None:
    """§6.5 审计：追加一条状态迁移留痕（audit_id 幂等，重复迁移不重复记）。"""
    audit_id = f"{intent_id}:{occurred_at or 'now'}:{to_state}"
    conn.execute(
        "INSERT OR IGNORE INTO intent_audit "
        "(audit_id, intent_id, from_state, to_state, error_code, occurred_at) "
        "VALUES (?,?,?,?,?,?)",
        (audit_id, intent_id, from_state, to_state, error_code,
         occurred_at or datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


def list_intent_audit(conn: sqlite3.Connection, intent_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT audit_id, intent_id, from_state, to_state, error_code, occurred_at "
        "FROM intent_audit WHERE intent_id=? ORDER BY occurred_at, audit_id",
        (intent_id,)).fetchall()
    cols = ("audit_id", "intent_id", "from_state", "to_state", "error_code", "occurred_at")
    return [dict(zip(cols, r)) for r in rows]


def find_active_intent(conn: sqlite3.Connection, user_id: str, source: str,
                       job_id: str, resume_ref_hash: str) -> dict | None:
    row = conn.execute(
        "SELECT " + ",".join(INTENT_COLS) + " FROM application_intent "
        "WHERE user_id=? AND source=? AND job_id=? AND resume_ref_hash=? "
        "AND state NOT IN ('succeeded','failed','unknown','cancelled') "
        "ORDER BY created_at LIMIT 1",
        (user_id, source, job_id, resume_ref_hash),
    ).fetchone()
    return dict(zip(INTENT_COLS, row)) if row else None


#: §8.7 已"投出去过"的意图状态。unknown 也在内：纪律是绝不重试 unknown。
ATTEMPTED_STATES = ("queued", "claimed", "running", "succeeded", "unknown")

#: §8.7 只有这两种事件结果代表平台侧确实收到过一次投递。
APPLIED_OUTCOMES = ("submitted", "already_applied")


def find_prior_attempt(conn: sqlite3.Connection, user_id: str, source: str,
                       job_id: str, resume_ref_hash: str) -> dict | None:
    """同一岗位+简历是否已有过尝试（含 unknown 终态），用于拒绝二次投递。"""
    marks = ",".join("?" for _ in ATTEMPTED_STATES)
    row = conn.execute(
        "SELECT " + ",".join(INTENT_COLS) + " FROM application_intent "
        "WHERE user_id=? AND source=? AND job_id=? AND resume_ref_hash=? "
        f"AND (state IN ({marks}) OR COALESCE(attempts,0) > 0) "
        "ORDER BY created_at DESC LIMIT 1",
        (user_id, source, job_id, resume_ref_hash, *ATTEMPTED_STATES),
    ).fetchone()
    return dict(zip(INTENT_COLS, row)) if row else None


def find_applied_event(conn: sqlite3.Connection, job_id: str) -> dict | None:
    """岗位是否已有 applied 且 outcome 为 submitted/already_applied 的事件。"""
    marks = ",".join("?" for _ in APPLIED_OUTCOMES)
    row = conn.execute(
        "SELECT event_id, job_id, stage, outcome, occurred_at, evidence_hash, intent_id "
        f"FROM application_events WHERE job_id=? AND stage='applied' AND outcome IN ({marks}) "
        "ORDER BY occurred_at DESC LIMIT 1",
        (job_id, *APPLIED_OUTCOMES),
    ).fetchone()
    cols = ("event_id", "job_id", "stage", "outcome", "occurred_at", "evidence_hash", "intent_id")
    return dict(zip(cols, row)) if row else None


def count_intents(conn: sqlite3.Connection, user_id: str, since: str,
                  source: str | None = None) -> int:
    sql = "SELECT COUNT(*) FROM application_intent WHERE user_id=? AND created_at>=?"
    args: list[Any] = [user_id, since]
    if source is not None:
        sql += " AND source=?"
        args.append(source)
    return conn.execute(sql, args).fetchone()[0]


# ---- §2.4 读取与取消 ----

def get_intent(conn: sqlite3.Connection, intent_id: str, user_id: str) -> dict | None:
    row = conn.execute(
        "SELECT " + ",".join(INTENT_COLS) + " FROM application_intent WHERE id=? AND user_id=?",
        (intent_id, user_id),
    ).fetchone()
    return dict(zip(INTENT_COLS, row)) if row else None


def list_intents(conn: sqlite3.Connection, user_id: str,
                 state: str | None = None) -> list[dict]:
    sql = "SELECT " + ",".join(INTENT_COLS) + " FROM application_intent WHERE user_id=?"
    args: list[Any] = [user_id]
    if state is not None:
        sql += " AND state=?"
        args.append(state)
    sql += " ORDER BY created_at DESC"
    return [dict(zip(INTENT_COLS, r)) for r in conn.execute(sql, args).fetchall()]


def cancel_intent(conn: sqlite3.Connection, intent_id: str, user_id: str,
                  from_state: str) -> bool:
    """守卫式取消：只有当前状态仍是 from_state 时才置 cancelled，返回是否改到。"""
    cur = conn.execute(
        "UPDATE application_intent SET state='cancelled' "
        "WHERE id=? AND user_id=? AND state=?",
        (intent_id, user_id, from_state),
    )
    conn.commit()
    return cur.rowcount > 0


# ---- §2.5 状态机持久化 ----

def transition_intent(conn: sqlite3.Connection, intent_id: str, user_id: str,
                      from_state: str, to_state: str, *, lease_id: str | None = None,
                      lease_expires_at: str | None = None, result: str | None = None,
                      confirmation_jti: str | None = None,
                      error_code: str | None = None,
                      outcome: str | None = None,
                      evidence_hash: str | None = None) -> bool:
    """守卫式迁移：仅当当前状态仍是 from_state 才落库，返回是否改到。

    §2.6 并发安全：BEGIN IMMEDIATE 串行化写事务，配合 UPDATE ... WHERE state=?
    守卫实现 check-then-act 的原子性。同一设备的 device_active 唯一索引在
    UPDATE 提交时拦截冲突的 claimed/running。成功迁移同时写 intent_audit 留痕。

    §8.7 结果落账：claimed 时 attempts+1/claimed_at；终态时 finished_at/outcome/evidence_hash。
    """
    now = datetime.now(timezone.utc).isoformat()
    sets, args = ["state=?"], [to_state]
    if lease_id is not None:
        sets.append("lease_id=?")
        args.append(lease_id)
    if lease_expires_at is not None:
        sets.append("lease_expires_at=?")
        args.append(lease_expires_at)
    if result is not None:
        sets.append("result=?")
        args.append(result)
    if confirmation_jti is not None:
        sets.append("confirmation_jti=?")
        args.append(confirmation_jti)
        sets.append("confirmed_at=?")
        args.append(now)
    if error_code is not None:
        sets.append("error_code=?")
        args.append(error_code)
    if to_state == "claimed":
        sets.append("attempts=attempts+1")
        sets.append("claimed_at=?")
        args.append(now)
    if outcome is not None:
        sets.append("outcome=?")
        args.append(outcome)
    if evidence_hash is not None:
        sets.append("evidence_hash=?")
        args.append(evidence_hash)
    if to_state in ("succeeded", "failed", "unknown", "cancelled"):
        sets.append("finished_at=?")
        args.append(now)
    args += [intent_id, user_id, from_state]
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            f"UPDATE application_intent SET {','.join(sets)} "
            "WHERE id=? AND user_id=? AND state=?", args)
        if cur.rowcount > 0:
            append_intent_audit(conn, intent_id, from_state, to_state,
                                error_code=error_code)
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise
    return cur.rowcount > 0


def renew_lease(conn: sqlite3.Connection, intent_id: str, user_id: str,
                lease_id: str, expires_at: str) -> bool:
    """心跳续租：只认同一 lease_id，且未写结果的活动意图。"""
    cur = conn.execute(
        "UPDATE application_intent SET lease_expires_at=? "
        "WHERE id=? AND user_id=? AND lease_id=? "
        "AND state IN ('claimed','running') AND result IS NULL",
        (expires_at, intent_id, user_id, lease_id))
    conn.commit()
    return cur.rowcount > 0


def expire_leases(conn: sqlite3.Connection, now: str) -> list[str]:
    """租约过期且无结果的 claimed/running 回 queued，返回被重排的 id。"""
    rows = conn.execute(
        "SELECT id FROM application_intent "
        "WHERE state IN ('claimed','running') AND lease_expires_at IS NOT NULL "
        "AND lease_expires_at < ? AND result IS NULL", (now,)).fetchall()
    ids = [r[0] for r in rows]
    if ids:
        marks = ",".join("?" for _ in ids)
        conn.execute(
            f"UPDATE application_intent SET state='queued', lease_id=NULL, lease_expires_at=NULL "
            f"WHERE id IN ({marks})", ids)
        conn.commit()
    return ids


# ---- §2.6 队列领取：PG SKIP LOCKED / SQLite BEGIN IMMEDIATE ----

#: PG 生产领取语句：行锁跳过已被别的执行器锁住的候选，设备忙碌时整条查询为空。
PG_CLAIM_SQL = """
SELECT id, user_id, device_id, source, job_id, security_id, resume_ref_hash, answers_hash,
       payload_hash, confirmation_jti, created_at
FROM application_intent
WHERE state = 'queued' AND (device_id = %s OR device_id IS NULL)
  AND NOT EXISTS (
      SELECT 1 FROM application_intent b
      WHERE b.device_id = %s AND b.state IN ('claimed', 'running')
  )
ORDER BY created_at, id
LIMIT 1
FOR UPDATE SKIP LOCKED
"""

PG_CLAIM_UPDATE_SQL = (
    "UPDATE application_intent SET state='claimed', device_id=%s, lease_id=%s, "
    "lease_expires_at=%s, attempts=attempts+1, claimed_at=%s "
    "WHERE id=%s AND state='queued'"
)

PG_CLAIM_COLS = ("id", "user_id", "device_id", "source", "job_id", "security_id",
                 "resume_ref_hash", "answers_hash", "payload_hash", "confirmation_jti",
                 "created_at")


def is_pg(conn) -> bool:
    """True 表示连接来自 psycopg（生产 PG），否则按 SQLite 回退处理。"""
    return type(conn).__module__.startswith("psycopg")


def connect_pg(dsn: str) -> Any:
    import psycopg  # 仅生产 PG 路径需要；缺省不装也能跑 SQLite 与全部单测
    return psycopg.connect(dsn)


def bridge_connect() -> Any:
    """桥端点按环境选库：配了 FD_RECRUITMENT_PG_DSN 走 PG，否则 SQLite。"""
    import os
    dsn = os.environ.get("FD_RECRUITMENT_PG_DSN")
    if dsn:
        return connect_pg(dsn)
    return connect(os.environ.get("FD_RECRUITMENT_DB", "recruitment.db"))


def claim_next_pg(conn: Any, device_id: str, lease_id: str,
                  lease_expires_at: str) -> dict | None:
    """PG 领取一条 queued 意图；同事务内加锁、守卫更新、写租约。"""
    with conn.cursor() as cur:
        cur.execute(PG_CLAIM_SQL, (device_id, device_id))
        row = cur.fetchone()
        if row is None:
            conn.rollback()
            return None
        intent = dict(zip(PG_CLAIM_COLS, row))
        cur.execute(PG_CLAIM_UPDATE_SQL, (device_id, lease_id, lease_expires_at,
                                          datetime.now(timezone.utc).isoformat(), intent["id"]))
        if cur.rowcount == 0:
            conn.rollback()
            return None
        conn.commit()
        intent.update(state="claimed", lease_id=lease_id,
                      lease_expires_at=lease_expires_at)
        return intent


def claim_next_sqlite(conn: sqlite3.Connection, device_id: str, lease_id: str,
                      lease_expires_at: str) -> dict | None:
    """SQLite 回退：BEGIN IMMEDIATE 串行化领取，语义对齐 PG 的 SKIP LOCKED。"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        busy = conn.execute(
            "SELECT 1 FROM application_intent WHERE device_id=? "
            "AND state IN ('claimed','running') LIMIT 1", (device_id,)).fetchone()
        if busy:
            conn.rollback()
            return None
        row = conn.execute(
            "SELECT " + ",".join(INTENT_COLS) + " FROM application_intent "
            "WHERE state='queued' AND (device_id=? OR device_id IS NULL) "
            "ORDER BY created_at, id LIMIT 1", (device_id,)).fetchone()
        if row is None:
            conn.rollback()
            return None
        intent = dict(zip(INTENT_COLS, row))
        cur = conn.execute(
            "UPDATE application_intent SET state='claimed', device_id=?, lease_id=?, "
            "lease_expires_at=?, attempts=attempts+1, claimed_at=? "
            "WHERE id=? AND state='queued'",
            (device_id, lease_id, lease_expires_at,
             datetime.now(timezone.utc).isoformat(), intent["id"]))
        if cur.rowcount == 0:
            conn.rollback()
            return None
        append_intent_audit(conn, intent["id"], "queued", "claimed")
        conn.commit()
        intent.update(state="claimed", lease_id=lease_id,
                      lease_expires_at=lease_expires_at)
        return intent
    except sqlite3.IntegrityError:
        conn.rollback()
        return None


# ---- §1.2 配对码持久化 ----

import random
import string


def _generate_code() -> str:
    """生成 8 位数字配对码。"""
    return "".join(random.choices(string.digits, k=8))


def create_pairing_code(conn: sqlite3.Connection, user_id: str, ttl_seconds: int = 600) -> dict:
    """创建一个新的配对码（8 位数字、10 分钟 TTL、一次性、绑定 user_id）。"""
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=ttl_seconds)
    # 生成唯一码（极小概率碰撞，重试）
    for _ in range(10):
        code = _generate_code()
        row = conn.execute("SELECT 1 FROM pairing_codes WHERE code=?", (code,)).fetchone()
        if not row:
            break
    else:
        raise RuntimeError("failed to generate unique pairing code after retries")
    conn.execute(
        "INSERT INTO pairing_codes (code, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        (code, user_id, now.isoformat(), expires_at.isoformat()),
    )
    conn.commit()
    return {"code": code, "expires_at": expires_at.isoformat()}


def get_pairing_code_user(conn: sqlite3.Connection, code: str) -> str | None:
    """按配对码反查绑定用户（bridge 只带 code 时用）。不泄露码是否已消费。"""
    row = conn.execute("SELECT user_id FROM pairing_codes WHERE code=?", (code,)).fetchone()
    return row[0] if row else None


def validate_pairing_code(conn: sqlite3.Connection, code: str, user_id: str) -> dict | None:
    """校验配对码：存在、未过期、未消费、属于该 user_id。返回行或 None。"""
    from datetime import datetime, timezone
    row = conn.execute(
        "SELECT code, user_id, created_at, expires_at, consumed_at FROM pairing_codes WHERE code=?",
        (code,),
    ).fetchone()
    if not row:
        return None
    code_val, code_user_id, created_at, expires_at, consumed_at = row
    if code_user_id != user_id:
        return None
    if consumed_at is not None:
        return None
    if datetime.fromisoformat(expires_at.replace("Z", "+00:00")) < datetime.now(timezone.utc):
        return None
    return {"code": code_val, "user_id": code_user_id, "created_at": created_at,
            "expires_at": expires_at, "consumed_at": consumed_at}


def consume_pairing_code(conn: sqlite3.Connection, code: str) -> bool:
    """标记配对码为已消费。返回是否成功。"""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "UPDATE pairing_codes SET consumed_at=? WHERE code=? AND consumed_at IS NULL",
        (now, code),
    )
    conn.commit()
    return cur.rowcount > 0


# ---- §1.3/§1.6 设备身份与撤销 ----

import hashlib
import secrets
import uuid


def device_token_hash(token: str, pepper: str = "") -> str:
    """云端只存 sha256(token + pepper)，明文 token 不落盘（与 bridge 侧同口径）。"""
    return hashlib.sha256((token + pepper).encode("utf-8")).hexdigest()


def pair_device(conn: sqlite3.Connection, code: str, user_id: str, pepper: str = "") -> dict:
    """校验一次性配对码并签发设备凭证。

    返回：
    - ok: {"status": "ok", "device_id": UUID, "token": 32 字节 base64url}
    - rejected: pairing_code_used / pairing_code_expired / pairing_code_invalid

    兑换原子化：BEGIN IMMEDIATE + 消费守卫 UPDATE，同一码并发兑换只有先到者成功。
    """
    from datetime import datetime, timezone
    row = conn.execute(
        "SELECT user_id, consumed_at, expires_at FROM pairing_codes WHERE code=?",
        (code,),
    ).fetchone()
    if row is None or row[0] != user_id:
        return {"status": "rejected", "code": "pairing_code_invalid"}
    if row[1] is not None:
        return {"status": "rejected", "code": "pairing_code_used"}
    if datetime.fromisoformat(row[2].replace("Z", "+00:00")) < datetime.now(timezone.utc):
        return {"status": "rejected", "code": "pairing_code_expired"}

    token = secrets.token_urlsafe(32)  # 32 字节 → base64url，一次性返回
    device_id = str(uuid.uuid4())
    token_hash = device_token_hash(token, pepper)
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            "UPDATE pairing_codes SET consumed_at=? WHERE code=? AND consumed_at IS NULL",
            (datetime.now(timezone.utc).isoformat(), code),
        )
        if cur.rowcount == 0:  # 并发兑换：别人先消费了
            conn.rollback()
            return {"status": "rejected", "code": "pairing_code_used"}
        conn.execute(
            "INSERT INTO devices (device_id, user_id, token_hash, revoked, created_at, last_seen_at) "
            "VALUES (?,?,?,0,?,?)",
            (device_id, user_id, token_hash, datetime.now(timezone.utc).isoformat(),
             datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise
    return {"status": "ok", "device_id": device_id, "token": token}


def find_device_by_token(conn: sqlite3.Connection, token: str, pepper: str = "") -> dict | None:
    """按设备 token 查设备（已撤销的一律 None ⇒ claim/status 401）。"""
    row = conn.execute(
        "SELECT device_id, user_id, revoked, created_at FROM devices "
        "WHERE token_hash=? AND revoked=0",
        (device_token_hash(token, pepper),),
    ).fetchone()
    if not row:
        return None
    return {"device_id": row[0], "user_id": row[1], "revoked": row[2], "created_at": row[3]}


def touch_device(conn: sqlite3.Connection, device_id: str) -> None:
    """记录设备最近活动（claim/status/heartbeat）。"""
    conn.execute(
        "UPDATE devices SET last_seen_at=? WHERE device_id=? AND revoked=0",
        (datetime.now(timezone.utc).isoformat(), device_id),
    )
    conn.commit()


def get_active_device(conn: sqlite3.Connection, user_id: str) -> dict | None:
    """取该用户最近活动的未撤销设备（用于 device_online / create 意图上下文）。"""
    row = conn.execute(
        "SELECT device_id, user_id, last_seen_at FROM devices "
        "WHERE user_id=? AND revoked=0 ORDER BY COALESCE(last_seen_at, created_at) DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    if not row:
        return None
    return {"device_id": row[0], "user_id": row[1], "last_seen_at": row[2]}


def revoke_device(conn: sqlite3.Connection, device_id: str) -> bool:
    """标记设备撤销。已撤销的重复调用返回 False（幂等不报错）。"""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "UPDATE devices SET revoked=1, revoked_at=? WHERE device_id=? AND revoked=0",
        (now, device_id),
    )
    conn.commit()
    return cur.rowcount > 0


def cancel_device_intents(conn: sqlite3.Connection, device_id: str) -> dict:
    """撤销后停掉该设备的全部未终态意图。

    未领取（draft/awaiting_confirmation/queued）→ cancelled；
    已领取（claimed/running）→ cancelled 并记 error_code=device_revoked（执行器安全点停止）。
    """
    TERMINAL = ("succeeded", "failed", "unknown", "cancelled")
    rows = conn.execute(
        "SELECT id, state FROM application_intent "
        "WHERE device_id=? AND state NOT IN (%s)" % ",".join("?" * len(TERMINAL)),
        (device_id, *TERMINAL),
    ).fetchall()
    cancelled = stopped = 0
    for iid, state in rows:
        if state in ("claimed", "running"):
            conn.execute(
                "UPDATE application_intent SET state='cancelled', error_code='device_revoked' "
                "WHERE id=?", (iid,))
            stopped += 1
        else:
            conn.execute(
                "UPDATE application_intent SET state='cancelled' WHERE id=?", (iid,))
            cancelled += 1
    conn.commit()
    return {"cancelled": cancelled, "stopped": stopped}
