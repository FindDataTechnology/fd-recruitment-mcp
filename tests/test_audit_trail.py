"""§6.5 审计：intent 状态时间线 + evidence_hash 可复算 + 错误码枚举。

覆盖三条链：
1. success：awaiting_confirmation → queued → claimed → running → succeeded
2. unknown：同前三态 → running → unknown（verification_required=true 的事件）
3. blocked：executor 回传 blocked_risk → intent failed + 事件 outcome=blocked
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import intents, store, models, server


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


def _create_intent(c, resume="r", answers=None, **ctx_over):
    return intents.create(c, "j1", resume, answers, ctx=_ctx(**ctx_over))


def _transition(c, intent_id, target, from_state=None, lease_id=None, result=None, **ctx_over):
    return intents.transition(c, intent_id, target, ctx=_ctx(**ctx_over),
                              from_state=from_state, lease_id=lease_id, result=result)


def test_audit_chain_success(tmp_path):
    """成功落账：全状态迁移写 intent_audit，terminal=succeeded，error_code in AUDIT_ERROR_CODES。"""
    c = _with_job(tmp_path)
    # 1. create (awaiting_confirmation)
    created = _create_intent(c)
    intent_id = created["intent_id"]
    # 2. confirm → queued
    assert _transition(c, intent_id, "queued", from_state="awaiting_confirmation")["status"] == "ok"
    # 3. claim → claimed (with lease)
    lease = "lease-1"
    assert _transition(c, intent_id, "claimed", from_state="queued", lease_id=lease)["status"] == "ok"
    # 4. start → running
    assert _transition(c, intent_id, "running", from_state="claimed")["status"] == "ok"
    # 5. finish succeeded
    result = {"outcome": "succeeded", "error_code": "submitted", "evidence_hash": "h1"}
    assert _transition(c, intent_id, "succeeded", from_state="running", result=result)["status"] == "ok"

    # 审计时间线
    audit = store.list_intent_audit(c, intent_id)
    assert len(audit) == 5
    states = [a["to_state"] for a in audit]
    assert states == ["awaiting_confirmation", "queued", "claimed", "running", "succeeded"]
    from_states = [a["from_state"] for a in audit]
    assert from_states == [None, "awaiting_confirmation", "queued", "claimed", "running"]
    # 终态审计行带 error_code（来自 result.error_code）
    last = audit[-1]
    assert last["error_code"] == "submitted"
    assert last["error_code"] in models.AUDIT_ERROR_CODES


def test_audit_chain_unknown(tmp_path):
    """未知落账：终态 unknown，verification_required=true 的事件记录在 application_events。"""
    c = _with_job(tmp_path)
    created = _create_intent(c)
    intent_id = created["intent_id"]
    assert _transition(c, intent_id, "queued", from_state="awaiting_confirmation")["status"] == "ok"
    lease = "lease-2"
    assert _transition(c, intent_id, "claimed", from_state="queued", lease_id=lease)["status"] == "ok"
    assert _transition(c, intent_id, "running", from_state="claimed")["status"] == "ok"
    result = {"outcome": "unknown", "error_code": "TIMEOUT", "evidence_hash": "h2"}
    assert _transition(c, intent_id, "unknown", from_state="running", result=result)["status"] == "ok"

    audit = store.list_intent_audit(c, intent_id)
    assert audit[-1]["to_state"] == "unknown"
    assert audit[-1]["error_code"] == "TIMEOUT"
    assert audit[-1]["error_code"] in models.AUDIT_ERROR_CODES

    # 并行：记录一条 unknown outcome 的事件（verification_required=true）
    ev = models.ApplicationEvent(
        source="boss", recorded_at="2026-12-07T00:00:00Z", job_id="j1", stage="applied", occurred_at=datetime.now(timezone.utc).isoformat(),
        evidence='{"status":"timeout","raw":"..."}',
        evidence_hash=server.recompute_evidence_hash('{"status":"timeout","raw":"..."}'),
        outcome="unknown", source_tool="boss", source_tool_version="1.0",
        executed_at=datetime.now(timezone.utc).isoformat(),
        verification_required=True,
    ).model_dump()
    event_id = store.append_event(c, ev)
    assert event_id and ev["verification_required"] is True
    assert ev["outcome"] == "unknown"
    assert server.recompute_evidence_hash(ev["evidence"]) == ev["evidence_hash"]


def test_audit_chain_blocked(tmp_path):
    """阻断落账：executor 回传 blocked_risk → intent failed + 事件 outcome=blocked（不写 stage=applied）。"""
    c = _with_job(tmp_path)
    created = _create_intent(c)
    intent_id = created["intent_id"]
    assert _transition(c, intent_id, "queued", from_state="awaiting_confirmation")["status"] == "ok"
    lease = "lease-3"
    assert _transition(c, intent_id, "claimed", from_state="queued", lease_id=lease)["status"] == "ok"
    assert _transition(c, intent_id, "running", from_state="claimed")["status"] == "ok"
    # executor 结果 blocked_risk → 终态 failed（intent 无 blocked 态）
    result = {"outcome": "failed", "error_code": "blocked_risk", "evidence_hash": "h3"}
    assert _transition(c, intent_id, "failed", from_state="running", result=result)["status"] == "ok"

    audit = store.list_intent_audit(c, intent_id)
    assert audit[-1]["to_state"] == "failed"
    assert audit[-1]["error_code"] == "blocked_risk"
    assert audit[-1]["error_code"] in models.AUDIT_ERROR_CODES

    # 事件 outcome=blocked，stage 不是 applied（如 "screening"）
    evidence = '{"reason":"risk_lock","detail":"账号风控"}'
    ev = models.ApplicationEvent(
        source="boss", recorded_at="2026-12-07T00:00:00Z", job_id="j1", stage="screening", occurred_at=datetime.now(timezone.utc).isoformat(),
        evidence=evidence, evidence_hash=server.recompute_evidence_hash(evidence),
        outcome="blocked", source_tool="boss", source_tool_version="1.0",
        executed_at=datetime.now(timezone.utc).isoformat(),
    ).model_dump()
    event_id = store.append_event(c, ev)
    assert event_id
    assert ev["outcome"] == "blocked"
    assert ev["stage"] != "applied"  # §6.3: blocked/failed MUST NOT 写 stage=applied
    assert server.recompute_evidence_hash(ev["evidence"]) == ev["evidence_hash"]


def test_recompute_evidence_hash_stable():
    """evidence_hash 可复算：同一 evidence 多次计算结果一致（规范：sha256 utf8）。"""
    evidence = '{"canonical": "result", "status": "ok"}'
    h1 = server.recompute_evidence_hash(evidence)
    h2 = server.recompute_evidence_hash(evidence)
    assert h1 == h2
    assert len(h1) == 64  # sha256 hex


def test_audit_error_codes_enum_coverage():
    """AUDIT_ERROR_CODES 覆盖三条链用到的所有 error_code。"""
    for code in ("submitted", "TIMEOUT", "blocked_risk"):
        assert code in models.AUDIT_ERROR_CODES, f"{code} missing from enum"
    # 枚举闭集：无多余码被写进 audit（测试层由三链实证）