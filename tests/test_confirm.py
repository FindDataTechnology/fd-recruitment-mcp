"""§2.3 UI-only confirm 单测：payload 未变、风险已勾选、设备在线，签发 5 分钟一次性 token。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SECRET = "test-secret"
os.environ["FD_RECRUITMENT_CONFIRMATION_SECRET"] = SECRET

from fd_recruitment_mcp import confirmation as C
from fd_recruitment_mcp import intents, store

STORE = C.InMemoryUsedStore()


def _ctx(**over):
    ctx = {"user_id": "u1", "device_id": "d1", "device_online": True,
           "write_enabled": True, "sources_enabled": ["boss", "linkedin"]}
    ctx.update(over)
    return ctx


def _seed(tmp_path, source="boss"):
    c = store.connect(str(tmp_path / "t.db"))
    store.upsert_job(c, {"job_id": "j1", "source": source, "source_job_id": None,
                         "raw_hash": f"abc-j1", "title": "Engineer",
                         "company_display_name": "ACME",
                         "created_at": "2026-12-06T00:00:00Z"})
    got = intents.create(c, "j1", "resume-main", {"q1": "x"}, ctx=_ctx())
    return c, got["intent_id"], got["payload_hash"]


def test_confirm_issues_token_and_queues(tmp_path):
    c, iid, ph = _seed(tmp_path)
    got = intents.confirm(c, iid, ph, ctx=_ctx(), acknowledge_risk=True)
    assert got["status"] == "ok" and got["state"] == "queued"
    assert got["token_expires_in_sec"] == 300
    token = got["confirmation_token"]
    assert token.startswith("v1.")
    row = store.get_intent(c, iid, "u1")
    assert row["state"] == "queued" and row["confirmation_jti"]
    # token 载荷字段齐全（design.md D5）
    pl = C.verify_token(SECRET, token, {"job_id": "j1", "source": "boss",
                                        "resume_ref_hash": row["resume_ref_hash"],
                                        "answers_hash": row["answers_hash"]},
                        "d1", STORE)
    for f in ("v", "intent_id", "user_id", "device_id", "source", "job_id",
              "resume_ref_hash", "answers_hash", "payload_hash", "exp", "jti"):
        assert f in pl, f
    assert pl["intent_id"] == iid and pl["device_id"] == "d1"


def test_confirm_wrong_payload_rejected(tmp_path):
    c, iid, _ph = _seed(tmp_path)
    got = intents.confirm(c, iid, "deadbeef", ctx=_ctx(), acknowledge_risk=True)
    assert got["code"] == "confirmation_invalid"
    assert store.get_intent(c, iid, "u1")["state"] == "awaiting_confirmation"


def test_confirm_without_risk_rejected(tmp_path):
    c, iid, ph = _seed(tmp_path)
    got = intents.confirm(c, iid, ph, ctx=_ctx(), acknowledge_risk=False)
    assert got["code"] == "risk_not_acknowledged"
    assert store.get_intent(c, iid, "u1")["state"] == "awaiting_confirmation"


def test_confirm_device_offline_rejected(tmp_path):
    c, iid, ph = _seed(tmp_path)
    got = intents.confirm(c, iid, ph, ctx=_ctx(device_online=False),
                          acknowledge_risk=True)
    assert got["code"] == "bridge_offline"
    assert store.get_intent(c, iid, "u1")["state"] == "awaiting_confirmation"


def test_confirm_not_found(tmp_path):
    c = store.connect(str(tmp_path / "t.db"))
    assert intents.confirm(c, "missing", "x", ctx=_ctx(),
                           acknowledge_risk=True)["code"] == "intent_not_found"


def test_confirm_not_reusable_after_queue(tmp_path):
    c, iid, ph = _seed(tmp_path)
    assert intents.confirm(c, iid, ph, ctx=_ctx(), acknowledge_risk=True)["state"] == "queued"
    # 状态机守卫：二次 confirm 回 invalid_transition（一次性状态迁移）
    assert intents.confirm(c, iid, ph, ctx=_ctx(), acknowledge_risk=True)["code"] == "invalid_transition"
    assert store.get_intent(c, iid, "u1")["state"] == "queued"


def test_confirm_token_reuse_rejected(tmp_path):
    c, iid, ph = _seed(tmp_path)
    token = intents.confirm(c, iid, ph, ctx=_ctx(), acknowledge_risk=True)["confirmation_token"]
    row = store.get_intent(c, iid, "u1")
    payload = {"job_id": "j1", "source": "boss",
               "resume_ref_hash": row["resume_ref_hash"],
               "answers_hash": row["answers_hash"]}
    C.verify_token(SECRET, token, payload, "d1", STORE)  # 首次成功
    try:
        C.verify_token(SECRET, token, payload, "d1", STORE)
        raise AssertionError("token reuse should fail")
    except C.ConfirmationError as e:
        assert e.code == "confirmation_reused"