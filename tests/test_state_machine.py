"""§2.5 状态机单测：迁移表、非法迁移、租约/心跳、过期回队与终态。"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import intents, store


def _ctx():
    return {"user_id": "u1", "device_id": "d1", "device_online": True,
            "write_enabled": True, "sources_enabled": ["boss", "linkedin"]}


def _seed(tmp_path, state="awaiting_confirmation", result=None, tag="t"):
    c = store.connect(str(tmp_path / f"{tag}.db"))
    store.upsert_job(c, {"job_id": "j1", "source": "boss", "source_job_id": None,
                         "raw_hash": "abc-j1", "title": "Engineer",
                         "company_display_name": "ACME", "created_at": "2026-12-06T00:00:00Z"})
    iid = intents.create(c, "j1", "resume", ctx=_ctx())["intent_id"]
    if state != "awaiting_confirmation" or result is not None:
        sets, args = ["state=?"], [state]
        if result is not None:
            sets.append("result=?")
            args.append(json.dumps(result))
        c.execute(f"UPDATE application_intent SET {','.join(sets)} WHERE id=?", (*args, iid))
        c.commit()
    return c, iid


def _state(c, iid):
    return c.execute("SELECT state FROM application_intent WHERE id=?", (iid,)).fetchone()[0]


def _ph(c, iid):
    return store.get_intent(c, iid, "u1")["payload_hash"]


def test_transition_table_full_path(tmp_path):
    c, iid = _seed(tmp_path)
    assert intents.confirm(c, iid, _ph(c, iid), ctx=_ctx(),
                           acknowledge_risk=True)["state"] == "queued"
    claimed = intents.claim(c, iid, ctx=_ctx(), lease_id="lease-1")
    assert claimed["state"] == "claimed"
    row = c.execute("SELECT lease_id, lease_expires_at FROM application_intent WHERE id=?",
                    (iid,)).fetchone()
    assert row[0] == "lease-1"
    assert datetime.fromisoformat(row[1]) > datetime.now(timezone.utc)
    assert intents.start(c, iid, ctx=_ctx())["state"] == "running"
    assert intents.finish(c, iid, "succeeded", ctx=_ctx(),
                          result={"outcome": "submitted"})["state"] == "succeeded"
    assert _state(c, iid) == "succeeded"


def test_illegal_transitions_rejected(tmp_path):
    c, iid = _seed(tmp_path)
    bad = intents.claim(c, iid, ctx=_ctx())  # awaiting_confirmation -> claimed
    assert bad["status"] == "rejected" and bad["code"] == "invalid_transition"
    assert _state(c, iid) == "awaiting_confirmation"
    intents.confirm(c, iid, _ph(c, iid), ctx=_ctx(), acknowledge_risk=True)
    assert intents.confirm(c, iid, _ph(c, iid), ctx=_ctx(),
                           acknowledge_risk=True)["code"] == "invalid_transition"
    assert intents.finish(c, iid, "succeeded", ctx=_ctx())["code"] == "invalid_transition"
    intents.claim(c, iid, ctx=_ctx(), lease_id="l")
    assert intents.claim(c, iid, ctx=_ctx())["code"] == "invalid_transition"
    intents.start(c, iid, ctx=_ctx())
    assert intents.start(c, iid, ctx=_ctx())["code"] == "invalid_transition"


def test_terminal_states_have_no_outgoing_edges(tmp_path):
    for st in intents.TERMINAL_STATES:
        c, iid = _seed(tmp_path, state=st, tag=st)
        assert intents.transition(c, iid, "queued", ctx=_ctx())["code"] == "invalid_transition"
        assert _state(c, iid) == st


def test_heartbeat_renews_lease_only_for_owner(tmp_path):
    c, iid = _seed(tmp_path, state="claimed", tag="hb")
    c.execute("UPDATE application_intent SET lease_id='l', lease_expires_at=? WHERE id=?",
              ((datetime.now(timezone.utc) + timedelta(seconds=10)).isoformat(), iid))
    c.commit()
    before = c.execute("SELECT lease_expires_at FROM application_intent WHERE id=?",
                       (iid,)).fetchone()[0]
    assert intents.heartbeat(c, iid, "wrong-lease", ctx=_ctx())["status"] == "rejected"
    assert intents.heartbeat(c, iid, "l", ctx=_ctx())["status"] == "ok"
    after = c.execute("SELECT lease_expires_at FROM application_intent WHERE id=?",
                      (iid,)).fetchone()[0]
    assert after > before


def test_expired_lease_without_result_requeues(tmp_path):
    c, iid = _seed(tmp_path, state="running", tag="expire")
    c.execute("UPDATE application_intent SET lease_id='l', lease_expires_at=? WHERE id=?",
              ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), iid))
    c.commit()
    assert intents.expire_leases(c) == [iid]
    row = c.execute("SELECT state, lease_id, lease_expires_at FROM application_intent WHERE id=?",
                    (iid,)).fetchone()
    assert row == ("queued", None, None)


def test_expired_lease_with_result_stays(tmp_path):
    c, iid = _seed(tmp_path, state="running", result={"outcome": "submitted"},
                   tag="result")
    c.execute("UPDATE application_intent SET lease_expires_at=? WHERE id=?",
              ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), iid))
    c.commit()
    assert intents.expire_leases(c) == []
    assert _state(c, iid) == "running"


def test_unknown_never_requeued(tmp_path):
    c, iid = _seed(tmp_path, state="unknown", tag="unknown")
    c.execute("UPDATE application_intent SET lease_expires_at=? WHERE id=?",
              ((datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat(), iid))
    c.commit()
    assert intents.expire_leases(c) == []
    assert _state(c, iid) == "unknown"


# ---- §2.6 并发与单设备约束（ported from lane-hf，confirm 用 payload_hash API）----

def _seed_queued(tmp_path, tag="q"):
    """种子一个 queued 意图，返回 (conn, intent_id)。"""
    c = store.connect(str(tmp_path / f"{tag}.db"))
    store.upsert_job(c, {"job_id": "j1", "source": "boss", "source_job_id": None,
                         "raw_hash": "abc-j1", "title": "Engineer",
                         "company_display_name": "ACME", "created_at": "2026-12-06T00:00:00Z"})
    iid = intents.create(c, "j1", "resume", ctx=_ctx())["intent_id"]
    intents.confirm(c, iid, _ph(c, iid), ctx=_ctx(), acknowledge_risk=True)
    return c, iid


def test_same_device_single_active(tmp_path):
    """同一设备只允许一个 claimed/running 意图。"""
    c, iid1 = _seed_queued(tmp_path)
    assert intents.claim(c, iid1, ctx=_ctx())["state"] == "claimed"
    store.upsert_job(c, {"job_id": "j2", "source": "boss", "source_job_id": None,
                         "raw_hash": "abc-j2", "title": "Other",
                         "company_display_name": "ACME", "created_at": "2026-12-06T00:00:00Z"})
    # 直插 queued 绕过限流
    import json, uuid
    iid2 = str(uuid.uuid4())
    c.execute(
        "INSERT INTO application_intent (id, user_id, device_id, source, job_id, "
        "resume_ref_hash, answers_hash, payload_hash, state, preview, result, created_at) "
        "VALUES (?, 'u1', 'd1', 'boss', 'j2', 'h2', 'a2', 'p2', 'queued', ?, NULL, ?)",
        (iid2, json.dumps({"job_id": "j2"}), "2026-12-07T00:00:00Z"))
    c.commit()
    got = intents.claim(c, iid2, ctx=_ctx())
    assert got["status"] == "rejected"
    assert _state(c, iid1) == "claimed"


def test_concurrent_claims_only_one_succeeds(tmp_path):
    """10 并发 claim 只有一个成功（BEGIN IMMEDIATE 序列化 + 守卫更新）。"""
    import threading
    db = str(tmp_path / "conc.db")
    c = store.connect(db)
    store.upsert_job(c, {"job_id": "j1", "source": "boss", "source_job_id": None,
                         "raw_hash": "abc-j1", "title": "Engineer",
                         "company_display_name": "ACME", "created_at": "2026-12-06T00:00:00Z"})
    iid = intents.create(c, "j1", "resume", ctx=_ctx())["intent_id"]
    intents.confirm(c, iid, _ph(c, iid), ctx=_ctx(), acknowledge_risk=True)
    c.close()

    results = []
    barrier = threading.Barrier(10)

    def _claim():
        c2 = store.connect(db)
        barrier.wait()
        r = intents.claim(c2, iid, ctx=_ctx())
        results.append(r)
        c2.close()

    threads = [threading.Thread(target=_claim) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    ops = [r for r in results if r.get("status") == "ok"]
    assert len(ops) == 1, f"expected 1 ok, got {len(ops)}: {results}"
