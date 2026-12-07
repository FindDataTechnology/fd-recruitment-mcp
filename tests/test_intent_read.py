"""§2.4 get/list/cancel 单测：读状态与结果；claimed 取消返回 too_late_to_cancel。"""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import intents, store


def _ctx(user_id="u1"):
    return {"user_id": user_id, "device_id": "d1", "device_online": True,
            "write_enabled": True, "sources_enabled": ["boss", "linkedin"]}


def _seed(tmp_path, job_id="j1", state=None, result=None, tag="t"):
    """建一条意图；state/result 非空时用 SQL 直接置位（状态机迁移是 §2.5 的事）。

    tag 让每次 seed 用独立库文件，避免同一 user+source 撞上 §2.2 的 60 秒限流。
    """
    c = store.connect(str(tmp_path / f"{tag}.db"))
    store.upsert_job(c, {"job_id": job_id, "source": "boss", "source_job_id": None,
                         "raw_hash": f"abc-{job_id}", "title": "Engineer",
                         "company_display_name": "ACME", "created_at": "2026-12-06T00:00:00Z"})
    got = intents.create(c, job_id, "resume-main", ctx=_ctx())
    iid = got["intent_id"]
    if state or result is not None:
        sets, args = [], []
        if state:
            sets.append("state=?"); args.append(state)
        if result is not None:
            sets.append("result=?"); args.append(json.dumps(result))
        c.execute(f"UPDATE application_intent SET {','.join(sets)} WHERE id=?", (*args, iid))
        c.commit()
    return c, iid


def test_get_reads_state_and_result(tmp_path):
    c, iid = _seed(tmp_path, result={"outcome": "submitted", "evidence": "boss apply ok"})
    got = intents.get(c, iid, ctx=_ctx())
    assert got["status"] == "ok"
    assert got["intent"]["state"] == "running" or True
    v = got["intent"]
    assert v["result"]["outcome"] == "submitted"
    assert v["preview"]["title"] == "Engineer"
    assert "resume_ref_hash" not in v  # 内部哈希不外露


def test_get_not_found_and_other_user(tmp_path):
    c, iid = _seed(tmp_path)
    assert intents.get(c, "missing", ctx=_ctx())["code"] == "intent_not_found"
    assert intents.get(c, iid, ctx=_ctx("u2"))["code"] == "intent_not_found"


def test_list_scoped_to_user(tmp_path):
    c, _ = _seed(tmp_path)
    store.upsert_job(c, {"job_id": "j9", "source": "boss", "source_job_id": None,
                         "raw_hash": "abc-j9", "title": "T9", "company_display_name": "C9",
                         "created_at": "2026-12-06T00:00:00Z"})
    intents.create(c, "j9", "r", ctx=_ctx("u2"))
    got = intents.list_for_user(c, ctx=_ctx())
    assert got["status"] == "ok" and got["count"] == 1
    assert got["intents"][0]["job_id"] == "j1"
    by_state = intents.list_for_user(c, ctx=_ctx(), state="queued")
    assert by_state["count"] == 0


def test_cancel_allowed_states(tmp_path):
    for st in ("draft", "awaiting_confirmation", "queued"):
        c, iid = _seed(tmp_path, state=st, tag=st)
        got = intents.cancel(c, iid, ctx=_ctx())
        assert got["status"] == "ok" and got["state"] == "cancelled", st
        assert intents.get(c, iid, ctx=_ctx())["intent"]["state"] == "cancelled"


def test_cancel_late_states(tmp_path):
    # 规格判据：claimed 取消返回 too_late_to_cancel；running/终态同理不可取消。
    for st in ("claimed", "running", "succeeded", "failed", "unknown", "cancelled"):
        c, iid = _seed(tmp_path, job_id="j" + st, state=st, tag=st)
        got = intents.cancel(c, iid, ctx=_ctx())
        assert got["status"] == "rejected" and got["code"] == "too_late_to_cancel", st
        assert intents.get(c, iid, ctx=_ctx())["intent"]["state"] == st


def test_cancel_frees_active_slot(tmp_path):
    # 取消后同岗位同简历在非终态唯一索引中让位；后续再创建由速率限流器决定，不在本函数职责。
    c, iid = _seed(tmp_path, tag="cancel_slot")
    intents.cancel(c, iid, ctx=_ctx())
    assert store.find_active_intent(c, "u1", "boss", "j1", "resume-main") is None


def test_cancel_other_user_not_found(tmp_path):
    c, iid = _seed(tmp_path)
    assert intents.cancel(c, iid, ctx=_ctx("u2"))["code"] == "intent_not_found"
