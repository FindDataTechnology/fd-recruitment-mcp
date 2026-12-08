"""§8.7 CI 回归：同一岗位二次投递必须被拒（不是一次性 curl）。

走 UI 确认页实际调用的那条函数（server.create_application_intent → intents.create，
见 fd_recruitment_mcp/server.py:620 的 create_intent_route），断言两种拒绝面：

1. `already_applied`：岗位已有 applied 且 outcome=submitted 的事件（真实投递已发生）。
2. `duplicate_intent`：同岗位+简历有过尝试（含 unknown 终态，纪律：绝不重试 unknown）。

并断言拒绝对账本零副作用：不新增 intent、不新增 event。

跑法（CI）：cd fd-recruitment-mcp && PYTHONPATH=. pytest -q tests/test_regression_second_apply.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fd_recruitment_mcp import intents as I, server, store

PEPPER = "regression-pepper"
JOB = "job-second-apply-1"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db = tmp_path / "regression.db"
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(db))
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_PEPPER", PEPPER)
    monkeypatch.setenv("FD_RECRUITMENT_USER_ID", "u1")
    monkeypatch.setenv("FD_RECRUITMENT_WRITE_ENABLED", "1")
    monkeypatch.setenv("FD_RECRUITMENT_WRITE_BOSS", "1")
    monkeypatch.delenv("FD_RECRUITMENT_DEVICE_ID", raising=False)
    monkeypatch.delenv("FD_RECRUITMENT_DEVICE_ONLINE", raising=False)
    c = store.connect(str(db))
    paired = store.pair_device(c, store.create_pairing_code(c, "u1")["code"], "u1", PEPPER)
    assert paired["status"] == "ok"
    store.upsert_job(c, {
        "job_id": JOB, "source": "boss", "source_job_id": "sec-1",
        "title": "电商产品经理", "company_display_name": "云镜",
        "raw_hash": "raw-second-apply", "created_at": "2026-12-08T00:00:00Z",
    })
    # 模拟已配对设备在线
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_ID", paired["device_id"])
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_ONLINE", "1")
    return c, paired


def _applied_event(c, outcome="submitted"):
    occurred = "2026-12-08T09:55:00Z"
    store.append_event(c, {
        "job_id": JOB, "stage": "applied", "occurred_at": occurred,
        "evidence": json.dumps({"note": "regression"}), "evidence_hash": f"eh-{outcome}",
        "outcome": outcome, "created_at": occurred, "recorded_at": occurred,
    })


def _counts(c):
    return (
        c.execute("SELECT COUNT(*) FROM application_intent").fetchone()[0],
        c.execute("SELECT COUNT(*) FROM application_events").fetchone()[0],
    )


def test_second_apply_after_submitted_is_rejected(env):
    c, _ = env
    _applied_event(c, "submitted")
    before = _counts(c)
    got = server.create_application_intent(JOB, "default")
    assert got["status"] == "rejected" and got["code"] == "already_applied"
    assert "outcome=submitted" in got["detail"]
    assert _counts(c) == before  # 拒绝不产生任何新行


def test_second_apply_after_already_applied_is_rejected(env):
    c, _ = env
    _applied_event(c, "already_applied")
    got = server.create_application_intent(JOB, "default")
    assert got["status"] == "rejected" and got["code"] == "already_applied"


def test_second_apply_after_unknown_attempt_is_rejected(env):
    """unknown 不重试：第一次通过，执行落 unknown 后同岗位再建必须 duplicate_intent。"""
    c, _ = env
    first = server.create_application_intent(JOB, "default")
    assert first["status"] == "ok"
    iid = first["intent_id"]
    assert store.transition_intent(c, iid, "u1", "awaiting_confirmation", "queued")
    assert store.transition_intent(c, iid, "u1", "queued", "unknown",
                                   error_code="ACTION_UNCONFIRMED")
    before = _counts(c)
    again = server.create_application_intent(JOB, "default")
    assert again["status"] == "rejected" and again["code"] == "duplicate_intent"
    assert iid in again["detail"] and "state=unknown" in again["detail"]
    assert _counts(c) == before


def test_first_apply_still_works(env):
    """护栏不能误伤首投：无事件、无历史尝试时正常创建。"""
    c, _ = env
    got = server.create_application_intent(JOB, "default")
    assert got["status"] == "ok" and got["state"] == "awaiting_confirmation"
    assert store.count_intents(c, "u1", "1970-01-01T00:00:00+00:00") == 1
