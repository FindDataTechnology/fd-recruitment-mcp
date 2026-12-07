import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import store


def _conn(tmp_path):
    return store.connect(str(tmp_path / "t.db"))


def _job(job_id="j1", raw="abc"):
    return {"job_id": job_id, "source": "boss", "source_job_id": None, "raw_hash": raw,
            "created_at": "2026-12-06T00:00:00Z"}


def test_idempotent_job_insert(tmp_path):
    c = _conn(tmp_path)
    a = store.upsert_job(c, _job())
    b = store.upsert_job(c, _job("j2", "abc"))  # same source_job_id(None)+raw_hash
    assert a == b
    assert store.get_job(c, a)["source"] == "boss"


def test_idempotent_event(tmp_path):
    c = _conn(tmp_path)
    jid = store.upsert_job(c, _job())
    ev = {"job_id": jid, "stage": "applied", "occurred_at": "2026-12-06T01:00:00Z",
          "evidence": "x", "evidence_hash": "h1"}
    e1 = store.append_event(c, ev)
    e2 = store.append_event(c, dict(ev, evidence="x-again"))
    assert e1 == e2
    assert len(store.list_events(c, jid)) == 1


def test_cascade_delete(tmp_path):
    c = _conn(tmp_path)
    jid = store.upsert_job(c, _job())
    store.append_event(c, {"job_id": jid, "stage": "viewed", "occurred_at": "t",
                           "evidence": "e", "evidence_hash": "h2"})
    assert store.delete_job(c, jid) == 1
    assert store.list_events(c, jid) == []


def test_draft_roundtrip(tmp_path):
    c = _conn(tmp_path)
    draft = {"draft_id": "d1", "job": _job(), "missing": ["company_display_name"],
             "raw_hash": "abc", "capture_mode": "manual_paste",
             "created_at": "2026-12-06T00:00:00Z", "expires_at": "2099-01-01T00:00:00Z"}
    store.save_draft(c, draft)
    got = store.load_draft(c, "d1")
    assert got["job"]["source"] == "boss" and got["missing"] == ["company_display_name"]


# ---- §1.2 配对码测试 ----

import time
from datetime import datetime, timedelta, timezone


def test_pairing_code_create_and_validate(tmp_path):
    c = _conn(tmp_path)
    # 创建配对码
    result = store.create_pairing_code(c, "user1", 600)
    assert "code" in result and "expires_at" in result
    assert len(result["code"]) == 8 and result["code"].isdigit()
    # 校验配对码
    validated = store.validate_pairing_code(c, result["code"], "user1")
    assert validated is not None
    assert validated["code"] == result["code"]
    assert validated["user_id"] == "user1"
    assert validated["consumed_at"] is None


def test_pairing_code_wrong_user_rejected(tmp_path):
    c = _conn(tmp_path)
    result = store.create_pairing_code(c, "user1", 600)
    # 错误用户校验应失败
    validated = store.validate_pairing_code(c, result["code"], "user2")
    assert validated is None


def test_pairing_code_expired_rejected(tmp_path):
    c = _conn(tmp_path)
    # 创建一个已过期的配对码（手动插入过去的时间）
    from datetime import datetime, timedelta, timezone
    past = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    expired = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    c.execute(
        "INSERT INTO pairing_codes (code, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        ("12345678", "user1", past, expired),
    )
    c.commit()
    validated = store.validate_pairing_code(c, "12345678", "user1")
    assert validated is None


def test_pairing_code_consumed_rejected(tmp_path):
    c = _conn(tmp_path)
    result = store.create_pairing_code(c, "user1", 600)
    # 先消费一次
    assert store.consume_pairing_code(c, result["code"]) is True
    # 再次校验应失败
    validated = store.validate_pairing_code(c, result["code"], "user1")
    assert validated is None


def test_pairing_code_consume_idempotent(tmp_path):
    c = _conn(tmp_path)
    result = store.create_pairing_code(c, "user1", 600)
    # 第一次消费成功
    assert store.consume_pairing_code(c, result["code"]) is True
    # 第二次消费失败（已消费）
    assert store.consume_pairing_code(c, result["code"]) is False


def test_pairing_code_ttl_custom(tmp_path):
    c = _conn(tmp_path)
    # 自定义 TTL 60 秒
    result = store.create_pairing_code(c, "user1", 60)
    validated = store.validate_pairing_code(c, result["code"], "user1")
    assert validated is not None
    # 过期时间应约为 60 秒后
    from datetime import datetime, timezone
    expires = datetime.fromisoformat(validated["expires_at"].replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)
    diff = (expires - now).total_seconds()
    assert 55 <= diff <= 65  # 允许 5 秒误差
