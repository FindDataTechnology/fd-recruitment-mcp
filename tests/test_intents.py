"""§2.2 create_application_intent 单测：未配对/离线/来源未开/限流 + 幂等。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import intents, store


def _job(job_id="j1", source="boss"):
    return {"job_id": job_id, "source": source, "source_job_id": None, "raw_hash": f"abc-{job_id}",
            "title": "Engineer", "company_display_name": "ACME",
            "created_at": "2026-12-06T00:00:00Z"}


def _ctx(**over):
    ctx = {"user_id": "u1", "device_id": "d1", "device_online": True,
           "write_enabled": True, "sources_enabled": ["boss", "linkedin"]}
    ctx.update(over)
    return ctx


def _conn(tmp_path):
    return store.connect(str(tmp_path / "t.db"))


def _with_job(tmp_path, source="boss"):
    c = _conn(tmp_path)
    store.upsert_job(c, _job(source=source))
    return c


def test_create_happy_path(tmp_path):
    got = intents.create(_with_job(tmp_path), "j1", "resume-main", {"q1": "SECRET_VALUE_XYZ"}, ctx=_ctx())
    assert got["status"] == "ok" and got["state"] == "awaiting_confirmation"
    assert got["intent_id"] and got["payload_hash"] and got["preview"]["title"] == "Engineer"
    assert got["preview"]["answers_fields"] == ["q1"]
    assert "SECRET_VALUE_XYZ" not in str(got["preview"])  # 答案原文不回传


def test_unpaired(tmp_path):
    got = intents.create(_with_job(tmp_path), "j1", "r", ctx=_ctx(device_id=None))
    assert got["code"] == "bridge_offline" and got["detail"] == "device_not_paired"


def test_offline(tmp_path):
    got = intents.create(_with_job(tmp_path), "j1", "r", ctx=_ctx(device_online=False))
    assert got["code"] == "bridge_offline"


def test_source_not_enabled(tmp_path):
    got = intents.create(_with_job(tmp_path), "j1", "r", ctx=_ctx(sources_enabled=[]))
    assert got["code"] == "write_disabled"


def test_write_disabled(tmp_path):
    got = intents.create(_with_job(tmp_path), "j1", "r", ctx=_ctx(write_enabled=False))
    assert got["code"] == "write_disabled"


def test_source_write_capability(tmp_path):
    got = intents.create(_with_job(tmp_path, source="indeed"), "j1", "r", ctx=_ctx())
    assert got["code"] == "external_apply_not_supported"


def test_invalid_job(tmp_path):
    got = intents.create(_conn(tmp_path), "missing", "r", ctx=_ctx())
    assert got["code"] == "invalid_job_id"


def test_rate_limited_60s(tmp_path):
    c = _with_job(tmp_path)
    assert intents.create(c, "j1", "r", ctx=_ctx())["status"] == "ok"
    # 换一个岗位避开幂等；同一 user+source 60 秒内第二次应被限流。
    store.upsert_job(c, _job("j2"))
    got = intents.create(c, "j2", "r", ctx=_ctx())
    assert got["code"] == "rate_limited"


def test_daily_limit_20(tmp_path):
    # 云侧限流：每用户每天 20 次。直接插入 20 条（created_at 设为 120 秒前，绕过 60s 窗口），
    # 第 21 个新岗位应被每日限额拒绝。
    import json
    from datetime import datetime, timedelta, timezone
    c = _with_job(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    for i in range(20):
        store.upsert_job(c, _job(f"j{i}"))
        intent = {
            "id": f"intent-{i}", "user_id": "u1", "device_id": "d1",
            "source": "boss", "job_id": f"j{i}", "resume_ref_hash": f"hash-{i}",
            "answers_hash": "a", "payload_hash": "p", "state": "awaiting_confirmation",
            "preview": json.dumps({"job_id": f"j{i}"}), "error_code": None, "result": None,
            "created_at": old,
        }
        store.insert_intent(c, intent)
    store.upsert_job(c, _job("j20"))
    got = intents.create(c, "j20", "r", ctx=_ctx())
    assert got["code"] == "daily_limit_reached"


def test_batch_not_supported(tmp_path):
    got = intents.create(_with_job(tmp_path), ["j1"], "r", ctx=_ctx())
    assert got["code"] == "batch_not_supported"


def test_idempotent_same_job(tmp_path):
    c = _with_job(tmp_path)
    a = intents.create(c, "j1", "r", ctx=_ctx())
    b = intents.create(c, "j1", "r", ctx=_ctx())
    assert a["intent_id"] == b["intent_id"]
    assert store.count_intents(c, "u1", "1970-01-01T00:00:00+00:00") == 1
