"""§8.7 桥端点落账的单测：设备注册表鉴权、心跳、结果→终态、事件带 intent_id。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import intents as I, server, store

PEPPER = "test-pepper"


def _conn(tmp_path):
    return store.connect(str(tmp_path / "bridge.db"))


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "bridge.db"))
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_PEPPER", PEPPER)
    monkeypatch.setenv("FD_RECRUITMENT_USER_ID", "u1")
    monkeypatch.setenv("FD_RECRUITMENT_WRITE_ENABLED", "1")
    monkeypatch.setenv("FD_RECRUITMENT_WRITE_BOSS", "1")
    monkeypatch.delenv("FD_RECRUITMENT_DEVICE_ID", raising=False)
    monkeypatch.delenv("FD_RECRUITMENT_DEVICE_ONLINE", raising=False)
    c = _conn(tmp_path)
    code = store.create_pairing_code(c, "u1")["code"]
    paired = store.pair_device(c, code, "u1", PEPPER)
    assert paired["status"] == "ok"
    return c, paired


def _job(c, job_id="j1"):
    store.upsert_job(c, {
        "job_id": job_id, "source": "boss", "source_job_id": "sec-1",
        "title": "SRE", "company_display_name": "测试公司",
        "raw_hash": "raw-1", "created_at": "2026-12-08T00:00:00Z",
    })


def _intent(c, device_id, state="queued", lease_id="lease-1"):
    iid = f"i-{state}"
    store.insert_intent(c, {
        "id": iid, "user_id": "u1", "device_id": device_id, "source": "boss",
        "job_id": "j1", "resume_ref_hash": "r1", "answers_hash": "a1",
        "payload_hash": "p1", "state": state, "preview": json.dumps({
            "job_id": "j1", "title": "SRE", "company_display_name": "测试公司",
            "source": "boss", "resume_ref": "default", "answers_hash": "a1",
            "answers_fields": [],
        }), "error_code": None, "result": None,
        "lease_id": lease_id if state in ("claimed", "running") else None,
        "lease_expires_at": None,
        "created_at": "2026-12-08T00:00:00Z",
    })
    return iid


def test_verify_device_token_uses_devices_table_and_touches(tmp_path, monkeypatch):
    c, paired = _seed(tmp_path, monkeypatch)
    device = server.verify_device_token(paired["token"])
    assert device == {"device_id": paired["device_id"], "user_id": "u1"}
    assert store.get_active_device(c, "u1")["last_seen_at"]
    # 错 device_id 拒绝
    assert server.verify_device_token(paired["token"], "other") is None
    # 撤销后一律拒绝
    store.revoke_device(c, paired["device_id"])
    assert server.verify_device_token(paired["token"]) is None


def test_ctx_derives_device_and_online_from_last_seen(tmp_path, monkeypatch):
    c, paired = _seed(tmp_path, monkeypatch)
    ctx = server._ctx()
    assert ctx["device_id"] == paired["device_id"]
    assert ctx["device_online"] is True
    assert ctx["write_enabled"] is True
    assert "boss" in ctx["sources_enabled"]


def test_heartbeat_then_result_lands_event_with_intent_id(tmp_path, monkeypatch):
    c, paired = _seed(tmp_path, monkeypatch)
    _job(c)
    iid = _intent(c, paired["device_id"], state="queued")
    ctx = {"user_id": "u1", "device_id": paired["device_id"]}

    claimed = I.claim(c, iid, ctx=ctx, lease_id="lease-1")
    assert claimed["status"] == "ok" and claimed["state"] == "claimed"
    hb = I.heartbeat(c, iid, "lease-1", ctx=ctx)
    assert hb["status"] == "ok"
    # 错误 lease 不得续租
    assert I.heartbeat(c, iid, "other", ctx=ctx)["status"] == "rejected"

    started = I.start(c, iid, ctx=ctx)
    assert started["status"] == "ok"
    result = {
        "outcome": "submitted", "error_code": None,
        "evidence_hash": "e" * 64, "source_tool": "boss",
        "source_tool_version": "1", "executed_at": "2026-12-08T01:00:00+00:00",
        "lease_id": "lease-1",
    }
    finished = I.finish(c, iid, server._result_state(result["outcome"]), ctx=ctx, result=result)
    assert finished["status"] == "ok" and finished["state"] == "succeeded"

    intent = store.get_intent(c, iid, "u1")
    assert intent["attempts"] == 1
    assert intent["outcome"] == "submitted"
    assert intent["evidence_hash"] == "e" * 64
    assert intent["claimed_at"] and intent["finished_at"]

    event_id = server._append_result_event(c, intent, result, "succeeded")
    events = store.list_events(c, "j1")
    assert len(events) == 1
    ev = events[0]
    assert ev["event_id"] == event_id
    assert ev["intent_id"] == iid
    assert ev["evidence_hash"] == "e" * 64
    assert ev["outcome"] == "submitted"
    assert ev["verification_required"] == 0


def test_result_state_never_infers_success(tmp_path):
    assert server._result_state("already_applied") == "succeeded"
    assert server._result_state("blocked") == "failed"
    assert server._result_state("failed") == "failed"
    assert server._result_state("unknown") == "unknown"
    assert server._result_state("something-new") == "unknown"
    assert server._result_state(None) == "unknown"
