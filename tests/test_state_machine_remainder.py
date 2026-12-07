"""§2.4/§2.5/§2.6/§2.8 补充单测：读路径、迁移表全边、租约参数化、并发唯一、限流开关。"""
import asyncio
import json
import sqlite3
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fd_recruitment_mcp import intents, server, store


def _ctx():
    return {"user_id": "u1", "device_id": "d1", "device_online": True,
            "write_enabled": True, "sources_enabled": ["boss", "linkedin"]}


def _job(c, job_id="j1", source="boss"):
    store.upsert_job(c, {"job_id": job_id, "source": source, "source_job_id": None,
                         "raw_hash": f"abc-{job_id}", "title": "Engineer",
                         "company_display_name": "ACME",
                         "created_at": "2026-12-06T00:00:00Z"})


def _seed(tmp_path, state="awaiting_confirmation", result=None, tag="t", user="u1"):
    c = store.connect(str(tmp_path / f"{tag}.db"))
    _job(c)
    created = intents.create(c, "j1", "resume", ctx=_ctx())
    iid = created["intent_id"]
    payload_hash = created["payload_hash"]
    if state != "awaiting_confirmation" or result is not None:
        sets, args = ["state=?"], [state]
        if result is not None:
            sets.append("result=?")
            args.append(json.dumps(result))
        c.execute(f"UPDATE application_intent SET {','.join(sets)} WHERE id=?", (*args, iid))
        c.commit()
    return c, iid, payload_hash


# ---- §2.4 读与取消 ----

def test_get_list_cancel(tmp_path):
    c, iid, _ = _seed(tmp_path)
    got = intents.get(c, iid, ctx=_ctx())
    assert got["status"] == "ok" and got["intent"]["state"] == "awaiting_confirmation"
    assert got["intent"]["preview"]["source"] == "boss"
    assert intents.get(c, "nope", ctx=_ctx())["code"] == "intent_not_found"
    assert intents.get(c, iid, ctx={**_ctx(), "user_id": "u2"})["code"] == "intent_not_found"

    listed = intents.list_for_user(c, ctx=_ctx())
    assert listed["count"] == 1 and listed["intents"][0]["intent_id"] == iid
    assert intents.list_for_user(c, ctx=_ctx(), state="queued")["count"] == 0

    assert intents.cancel(c, iid, ctx=_ctx())["state"] == "cancelled"
    assert intents.cancel(c, iid, ctx=_ctx())["code"] == "too_late_to_cancel"


def test_cancel_draft_and_claimed_gate(tmp_path):
    c, iid, _ = _seed(tmp_path, state="draft")
    assert intents.cancel(c, iid, ctx=_ctx())["state"] == "cancelled"
    c2, iid2, _ = _seed(tmp_path, state="claimed", tag="claimed")
    assert intents.cancel(c2, iid2, ctx=_ctx())["code"] == "too_late_to_cancel"
    assert c2.execute("SELECT state FROM application_intent WHERE id=?", (iid2,)).fetchone()[0] \
        == "claimed"


# ---- §2.5 状态机 ----

def test_all_twelve_transitions():
    assert len(intents.TRANSITIONS) == 5
    edges = {from_st: tuple(targets) for from_st, targets in intents.TRANSITIONS.items()}
    assert edges == {
        "draft": ("awaiting_confirmation", "cancelled"),
        "awaiting_confirmation": ("queued", "cancelled"),
        "queued": ("claimed", "cancelled"),
        "claimed": ("running", "queued"),
        "running": ("succeeded", "failed", "unknown", "queued"),
    }
    assert sum(len(v) for v in edges.values()) == 12


def test_full_happy_path_with_lease_ttl(tmp_path):
    c, iid, payload_hash = _seed(tmp_path)
    assert intents.confirm(c, iid, payload_hash, ctx=_ctx(), acknowledge_risk=True)["state"] == "queued"
    now = datetime.now(timezone.utc)
    claimed = intents.claim(c, iid, ctx=_ctx(), lease_id="l1")
    assert claimed["status"] == "ok"
    exp = datetime.fromisoformat(
        c.execute("SELECT lease_expires_at FROM application_intent WHERE id=?", (iid,)).fetchone()[0])
    assert now < exp <= now + timedelta(seconds=intents.LEASE_TTL_SEC + 1)
    assert intents.start(c, iid, ctx=_ctx())["state"] == "running"
    assert intents.finish(c, iid, "failed", ctx=_ctx(), result={"outcome": "error"})["state"] \
        == "failed"


def test_lease_constants_and_heartbeat(tmp_path):
    assert intents.LEASE_TTL_SEC == 60 and intents.HEARTBEAT_INTERVAL_SEC == 15
    c, iid, _ = _seed(tmp_path, state="claimed", tag="hb")
    c.execute("UPDATE application_intent SET lease_id='l', lease_expires_at=? WHERE id=?",
              ((datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(), iid))
    c.commit()
    before = c.execute("SELECT lease_expires_at FROM application_intent WHERE id=?",
                       (iid,)).fetchone()[0]
    assert intents.heartbeat(c, iid, "wrong", ctx=_ctx())["status"] == "rejected"
    assert intents.heartbeat(c, iid, "l", ctx=_ctx())["status"] == "ok"
    after = c.execute("SELECT lease_expires_at FROM application_intent WHERE id=?",
                      (iid,)).fetchone()[0]
    assert after > before


def test_lease_expiry_conditions(tmp_path):
    old = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    c, iid, _ = _seed(tmp_path, state="running", tag="exp")
    c.execute("UPDATE application_intent SET lease_id='l', lease_expires_at=? WHERE id=?",
              (old, iid))
    c.commit()
    assert intents.expire_leases(c) == [iid]
    assert c.execute("SELECT state FROM application_intent WHERE id=?", (iid,)).fetchone()[0] \
        == "queued"

    c2, iid2, _ = _seed(tmp_path, state="running", result={"outcome": "x"}, tag="exp2")
    c2.execute("UPDATE application_intent SET lease_expires_at=? WHERE id=?", (old, iid2))
    c2.commit()
    assert intents.expire_leases(c2) == []
    c3, iid3, _ = _seed(tmp_path, state="unknown", tag="exp3")
    c3.execute("UPDATE application_intent SET lease_expires_at=? WHERE id=?", (old, iid3))
    c3.commit()
    assert intents.expire_leases(c3) == []


# ---- §2.6 并发与唯一性 ----

def _seed_queued(tmp_path, n, device="d1", tag="q"):
    import uuid as _uuid
    db = str(tmp_path / f"{tag}.db")
    c = store.connect(db)
    ids = []
    for i in range(n):
        jid = f"j{i}"
        _job(c, jid)
        iid = str(_uuid.uuid4())
        c.execute(
            "INSERT INTO application_intent (id, user_id, device_id, source, job_id, "
            "resume_ref_hash, answers_hash, payload_hash, state, preview, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (iid, "u1", device, "boss", jid, f"rh-{i}", f"ah-{i}", f"ph-{i}", "queued",
             "{}", "2026-12-06T00:00:00Z"))
        ids.append(iid)
    c.commit()
    c.close()
    return ids, db


def test_concurrent_claim_one_wins(tmp_path):
    ids, db = _seed_queued(tmp_path, 10)
    barrier = threading.Barrier(10)
    results = [None] * 10

    def _claim(i):
        barrier.wait()
        c = store.connect(db)
        results[i] = intents.claim(c, ids[i], ctx=_ctx())
        c.close()

    ts = [threading.Thread(target=_claim, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    wins = [r for r in results if r and r.get("status") == "ok"]
    busy = [r for r in results if r and r.get("code") == "device_busy"]
    assert len(wins) == 1 and len(busy) == 9


def test_same_device_second_claim_blocked(tmp_path):
    ids, db = _seed_queued(tmp_path, 2)
    c = store.connect(db)
    assert intents.claim(c, ids[0], ctx=_ctx(), lease_id="l")["status"] == "ok"
    assert intents.claim(c, ids[1], ctx=_ctx(), lease_id="l2")["code"] == "device_busy"
    c.close()


def test_same_job_active_unique(tmp_path):
    db = str(tmp_path / "uni.db")
    c = store.connect(db)
    _job(c)
    iid = intents.create(c, "j1", "resume", ctx=_ctx())["intent_id"]
    with pytest.raises(sqlite3.IntegrityError):
        c.execute(
            "INSERT INTO application_intent (id, user_id, device_id, source, job_id, "
            "resume_ref_hash, answers_hash, payload_hash, state, preview, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("dup", "u1", "d2", "boss", "j1",
             c.execute("SELECT resume_ref_hash FROM application_intent WHERE id=?",
                       (iid,)).fetchone()[0],
             "ah", "ph", "awaiting_confirmation", "{}", "2026-12-06T00:00:00Z"))
    c.close()


# ---- §2.8 限流与开关 ----

def test_rate_limit_60s_and_daily_20(tmp_path):
    db = str(tmp_path / "rate.db")
    c = store.connect(db)
    _job(c)
    _job(c, "j2")
    _job(c, "n1")
    assert intents.create(c, "j1", "r1", ctx=_ctx())["status"] == "ok"
    # 不同岗位绕开幂等键，但同一来源 60 秒内第二次创建被限流。
    assert intents.create(c, "j2", "r2", ctx=_ctx())["code"] == "rate_limited"

    # 20 条早于 60s 但仍在今天 → 命中每日 20 次。
    now = datetime.now(timezone.utc)
    for i in range(20):
        c.execute(
            "INSERT INTO application_intent (id, user_id, device_id, source, job_id, "
            "resume_ref_hash, answers_hash, payload_hash, state, preview, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"old-{i}", "u3", "d3", "boss", f"o{i}", f"rh3-{i}", "ah", "ph",
             "cancelled", "{}", (now - timedelta(hours=2)).isoformat()))
    c.commit()
    ctx3 = {**_ctx(), "user_id": "u3", "device_id": "d3"}
    assert intents.create(c, "n1", "r3", ctx=ctx3)["code"] == "daily_limit_reached"
    c.close()


def test_write_disabled_and_source_not_enabled(tmp_path):
    c = store.connect(str(tmp_path / "write.db"))
    _job(c)
    off = {**_ctx(), "write_enabled": False}
    assert intents.create(c, "j1", "r", ctx=off)["code"] == "write_disabled"
    nosrc = {**_ctx(), "sources_enabled": ["linkedin"]}
    assert intents.create(c, "j1", "r", ctx=nosrc)["code"] == "write_disabled"
    c.close()


def test_batch_input_not_supported():
    import inspect
    sig = inspect.signature(server.create_application_intent)
    for pname in ("job_id", "resume_ref"):
        ann = sig.parameters[pname].annotation
        assert ann is str or ann == "str", f"{pname} must be str, got {ann!r}"