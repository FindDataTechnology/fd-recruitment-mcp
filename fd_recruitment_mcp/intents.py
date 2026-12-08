"""投递意图创建（§2.2）。纯函数：校验经 ctx 注入，不碰网络与环境。

校验顺序对齐 design.md D4：岗位 → 来源写能力 → 设备 → write_enabled → 限流。
返回 status=rejected + code 表示拒绝；不抛异常，便于 MCP 薄壳透传。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from . import confirmation as C
from . import store

# 只有这两个来源有本机写工具（design.md D6/D7）；其余来源不支持写。
WRITE_SOURCES = ("boss", "linkedin")


def _hash(value: Any) -> str:
    raw = value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _rejected(code: str, detail: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"status": "rejected", "code": code}
    if detail:
        result["detail"] = detail
    return result


def create(conn, job_id: str, resume_ref: str, answers: dict | None = None,
           *, ctx: dict[str, Any]) -> dict[str, Any]:
    """创建一条 awaiting_confirmation 意图，返回 intent_id/preview/payload_hash。

    ctx 必填键：user_id / device_id / device_online / write_enabled / sources_enabled。
    device_id 为 None 表示未配对；sources_enabled 是该用户已开启写的来源集合。
    """
    if isinstance(job_id, (list, tuple, dict)):
        return _rejected("batch_not_supported")
    job = store.get_job(conn, job_id)
    if job is None:
        return _rejected("invalid_job_id")
    source = job["source"]
    if source not in WRITE_SOURCES:
        return _rejected("external_apply_not_supported")

    if not ctx.get("device_id"):
        return _rejected("bridge_offline", "device_not_paired")
    if not ctx.get("device_online"):
        return _rejected("bridge_offline")

    if not ctx.get("write_enabled"):
        return _rejected("write_disabled")
    if source not in (ctx.get("sources_enabled") or ()):
        return _rejected("write_disabled")

    now = datetime.now(timezone.utc)
    resume_ref_hash = _hash(resume_ref)
    answers_hash = _hash(answers or {})
    security_id = job.get("security_id") or job.get("source_security_id")
    payload = {
        "job_id": job_id,
        "source": source,
        "resume_ref_hash": resume_ref_hash,
        "answers_hash": answers_hash,
    }
    if security_id:
        payload["security_id"] = security_id
    payload_hash = _hash(payload)

    # 幂等优先于限流：同一岗位+简历重复创建返回既有意图，不消耗配额。
    existing = store.find_active_intent(conn, ctx["user_id"], source, job_id, resume_ref_hash)
    if existing:
        return {
            "status": "ok",
            "intent_id": existing["id"],
            "preview": json.loads(existing["preview"]),
            "payload_hash": existing["payload_hash"],
            "state": "awaiting_confirmation",
        }

    # §8.7 二次投递护栏：平台侧已收到过（applied 事件）直接拒；有过尝试（含 unknown）也拒，
    # 因为纪律是"绝不重试 unknown"，只允许人工在确认页看到理由后换岗位。
    applied = store.find_applied_event(conn, job_id)
    if applied:
        return _rejected("already_applied",
                         f"event_id={applied['event_id']} outcome={applied['outcome']} "
                         f"occurred_at={applied['occurred_at']}")
    prior = store.find_prior_attempt(conn, ctx["user_id"], source, job_id, resume_ref_hash)
    if prior:
        return _rejected("duplicate_intent",
                         f"intent_id={prior['id']} state={prior['state']} "
                         f"attempts={prior.get('attempts', 0)}")

    if store.count_intents(conn, ctx["user_id"],
                           (now - timedelta(seconds=60)).isoformat(), source) >= 1:
        return _rejected("rate_limited")
    if store.count_intents(conn, ctx["user_id"],
                           (now - timedelta(days=1)).isoformat()) >= 20:
        return _rejected("daily_limit_reached")

    preview = {
        "job_id": job_id,
        "title": job.get("title"),
        "company_display_name": job.get("company_display_name"),
        "source": source,
        "security_id": security_id,
        "resume_ref": resume_ref,
        "answers_hash": answers_hash,
        # 只给字段名，不回传答案原文（答案只存在确认页一次性请求与执行器内存）。
        "answers_fields": sorted((answers or {}).keys()),
    }
    intent = {
        "id": str(uuid.uuid4()),
        "user_id": ctx["user_id"],
        "device_id": ctx["device_id"],
        "source": source,
        "job_id": job_id,
        "security_id": security_id,
        "resume_ref_hash": resume_ref_hash,
        "answers_hash": answers_hash,
        "payload_hash": payload_hash,
        "state": "awaiting_confirmation",
        "preview": json.dumps(preview, sort_keys=True, ensure_ascii=False),
        "error_code": None,
        "created_at": now.isoformat(),
    }
    store.insert_intent(conn, intent)
    return {
        "status": "ok",
        "intent_id": intent["id"],
        "preview": preview,
        "payload_hash": payload_hash,
        "state": "awaiting_confirmation",
    }


# ---- §2.4 读取与取消 ----

#: 只有这三种状态可取消；claimed/running 与终态一律 too_late_to_cancel（design.md D4）。
CANCELLABLE_STATES = ("draft", "awaiting_confirmation", "queued")


def _view(intent: dict) -> dict[str, Any]:
    """意图的对外读视图：解析 preview/result JSON，去掉内部哈希列。"""
    return {
        "intent_id": intent["id"],
        "state": intent["state"],
        "source": intent["source"],
        "job_id": intent["job_id"],
        "preview": json.loads(intent["preview"]),
        "payload_hash": intent["payload_hash"],
        "error_code": intent.get("error_code"),
        "result": json.loads(intent["result"]) if intent.get("result") else None,
        "attempts": intent.get("attempts", 0),
        "outcome": intent.get("outcome"),
        "evidence_hash": intent.get("evidence_hash"),
        "created_at": intent["created_at"],
        "confirmed_at": intent.get("confirmed_at"),
        "claimed_at": intent.get("claimed_at"),
        "finished_at": intent.get("finished_at"),
    }


def get(conn, intent_id: str, *, ctx: dict[str, Any]) -> dict[str, Any]:
    intent = store.get_intent(conn, intent_id, ctx["user_id"])
    if intent is None:
        return {"status": "not_found", "code": "intent_not_found"}
    return {"status": "ok", "intent": _view(intent)}


def list_for_user(conn, *, ctx: dict[str, Any], state: str | None = None) -> dict[str, Any]:
    intents = store.list_intents(conn, ctx["user_id"], state)
    return {"status": "ok", "count": len(intents), "intents": [_view(i) for i in intents]}


def cancel(conn, intent_id: str, *, ctx: dict[str, Any]) -> dict[str, Any]:
    intent = store.get_intent(conn, intent_id, ctx["user_id"])
    if intent is None:
        return {"status": "not_found", "code": "intent_not_found"}
    if intent["state"] not in CANCELLABLE_STATES:
        return {"status": "rejected", "code": "too_late_to_cancel", "state": intent["state"]}
    # 守卫式改状态：读到的状态在并发下已变则取消失败，同样回 too_late_to_cancel。
    if not store.cancel_intent(conn, intent_id, ctx["user_id"], intent["state"]):
        return {"status": "rejected", "code": "too_late_to_cancel"}
    return {"status": "ok", "intent_id": intent_id, "state": "cancelled"}


# ---- §2.5 状态机与租约 ----

LEASE_TTL_SEC = 60
HEARTBEAT_INTERVAL_SEC = 15

#: 合法迁移表（design.md D4）。终态无出边；claimed/running 的 queued 只来自租约过期。
TRANSITIONS = {
    "draft": ("awaiting_confirmation", "cancelled"),
    "awaiting_confirmation": ("queued", "cancelled"),
    "queued": ("claimed", "cancelled"),
    "claimed": ("running", "queued"),
    "running": ("succeeded", "failed", "unknown", "queued"),
}

TERMINAL_STATES = ("succeeded", "failed", "unknown", "cancelled")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _reject_transition(current: str, target: str) -> dict[str, Any]:
    return {"status": "rejected", "code": "invalid_transition",
            "from": current, "to": target}


def transition(conn, intent_id: str, target: str, *, ctx: dict[str, Any],
               from_state: str | None = None, lease_id: str | None = None,
               result: dict | None = None, confirmation_jti: str | None = None,
               outcome: str | None = None, evidence_hash: str | None = None) -> dict[str, Any]:
    """守卫式状态迁移；非法迁移返回 invalid_transition，不抛异常。"""
    intent = store.get_intent(conn, intent_id, ctx["user_id"])
    if intent is None:
        return {"status": "not_found", "code": "intent_not_found"}
    current = intent["state"]
    if (from_state is not None and current != from_state) or target not in TRANSITIONS.get(current, ()):
        return _reject_transition(current, target)
    result_json = json.dumps(result, sort_keys=True, ensure_ascii=False) if result is not None else None
    error_code = result.get("error_code") if isinstance(result, dict) else None
    if not store.transition_intent(conn, intent_id, ctx["user_id"], current, target,
                                   lease_id=lease_id, lease_expires_at=(
                                       (_now() + timedelta(seconds=LEASE_TTL_SEC)).isoformat()
                                       if lease_id is not None else None),
                                   result=result_json, confirmation_jti=confirmation_jti,
                                   error_code=error_code, outcome=outcome,
                                   evidence_hash=evidence_hash):
        return _reject_transition(current, target)
    return {"status": "ok", "intent_id": intent_id, "state": target}


def confirm(conn, intent_id: str, payload_hash: str, *, ctx: dict[str, Any],
            acknowledge_risk: bool) -> dict[str, Any]:
    """§2.3 UI-only confirm：awaiting_confirmation → queued，签发 5 分钟确认 token。

    校验顺序：意图存在/非终态 → payload 未变 → 风险已勾选 → 设备在线 → 签发。
    不注册为 MCP 工具，只能由确认页端点调用（server.py）。
    """
    intent = store.get_intent(conn, intent_id, ctx["user_id"])
    if intent is None:
        return {"status": "not_found", "code": "intent_not_found"}
    if intent["state"] != "awaiting_confirmation":
        return _reject_transition(intent["state"], "queued")
    if intent["payload_hash"] != payload_hash:
        return {"status": "rejected", "code": "confirmation_invalid",
                "detail": "payload_hash mismatch"}
    if not acknowledge_risk:
        return {"status": "rejected", "code": "risk_not_acknowledged"}
    if not ctx.get("device_online"):
        return _rejected("bridge_offline")

    jti = str(uuid.uuid4())
    payload = {
        "job_id": intent["job_id"],
        "source": intent["source"],
        "resume_ref_hash": intent["resume_ref_hash"],
        "answers_hash": intent["answers_hash"],
    }
    if intent.get("security_id"):
        payload["security_id"] = intent["security_id"]
    if not transition(conn, intent_id, "queued", ctx=ctx, from_state="awaiting_confirmation",
                      confirmation_jti=jti):
        return _reject_transition("awaiting_confirmation", "queued")
    token = C.issue_token(C.secret_from_env(), intent_id, ctx["user_id"], intent["device_id"],
                          intent["source"], intent["job_id"], intent["resume_ref_hash"],
                          intent["answers_hash"], payload, jti=jti)
    return {"status": "ok", "intent_id": intent_id, "state": "queued",
            "confirmation_token": token, "token_expires_in_sec": C.CONFIRMATION_TTL}


def claim(conn, intent_id: str, *, ctx: dict[str, Any],
          lease_id: str | None = None) -> dict[str, Any]:
    """queued → claimed，写 60 秒租约；lease_id 缺省自动生成。

    §2.6 并发：同一设备已有 claimed/running 意图时，device_active 唯一索引
    触发 IntegrityError，返回 device_busy 而非抛异常。
    """
    try:
        return transition(conn, intent_id, "claimed", ctx=ctx, from_state="queued",
                          lease_id=lease_id or str(uuid.uuid4()))
    except sqlite3.IntegrityError:
        return {"status": "rejected", "code": "device_busy"}


def claim_next(conn, *, ctx: dict[str, Any]) -> dict[str, Any]:
    """§2.6 队列领取端点：PG 用 FOR UPDATE SKIP LOCKED，SQLite 用 BEGIN IMMEDIATE。

    返回 200 信封（含 confirmation_token / payload / payload_hash / lease_id）或
    status=empty（端点回 204）。同设备已有 claimed/running 时只能领到 empty。
    """
    device_id = ctx.get("device_id")
    if not device_id:
        return {"status": "rejected", "code": "device_revoked"}
    lease_id = str(uuid.uuid4())
    expires_at = (_now() + timedelta(seconds=LEASE_TTL_SEC)).isoformat()
    intent = (store.claim_next_pg(conn, device_id, lease_id, expires_at)
              if store.is_pg(conn) else
              store.claim_next_sqlite(conn, device_id, lease_id, expires_at))
    if intent is None:
        return {"status": "empty"}

    payload = {
        "job_id": intent["job_id"],
        "source": intent["source"],
        "resume_ref_hash": intent["resume_ref_hash"],
        "answers_hash": intent["answers_hash"],
    }
    if intent.get("security_id"):
        payload["security_id"] = intent["security_id"]
    payload_hash = C._payload_hash(payload)
    token = C.issue_token(
        C.secret_from_env(), intent["id"], intent["user_id"], device_id,
        intent["source"], intent["job_id"], intent["resume_ref_hash"],
        intent["answers_hash"], payload, jti=intent.get("confirmation_jti"))
    return {
        "status": "ok",
        "intent_id": intent["id"],
        "state": "claimed",
        "device_id": device_id,
        "user_id": intent["user_id"],
        "source": intent["source"],
        "job_id": intent["job_id"],
        "security_id": intent.get("security_id"),
        "payload": payload,
        "payload_hash": payload_hash,
        "confirmation_token": token,
        "lease_id": lease_id,
        "lease_expires_at": expires_at,
        "lease_expires_in_sec": LEASE_TTL_SEC,
        "heartbeat_interval_sec": HEARTBEAT_INTERVAL_SEC,
    }


def start(conn, intent_id: str, *, ctx: dict[str, Any]) -> dict[str, Any]:
    return transition(conn, intent_id, "running", ctx=ctx, from_state="claimed")


def finish(conn, intent_id: str, outcome: str, *, ctx: dict[str, Any],
           result: dict | None = None) -> dict[str, Any]:
    """running → 终态；unknown 也是终态，永不自动回 queued。

    §8.7：把执行器的 outcome / evidence_hash 一并落到 application_intent。
    """
    if outcome not in ("succeeded", "failed", "unknown"):
        return _reject_transition("running", outcome)
    exec_outcome = (result or {}).get("outcome")
    evidence_hash = (result or {}).get("evidence_hash")
    return transition(conn, intent_id, outcome, ctx=ctx, from_state="running",
                      result=result, outcome=exec_outcome,
                      evidence_hash=evidence_hash)


def heartbeat(conn, intent_id: str, lease_id: str, *, ctx: dict[str, Any]) -> dict[str, Any]:
    """15 秒心跳：续租到 now+60s；租约不属于该执行器则拒绝。"""
    if not store.renew_lease(conn, intent_id, ctx["user_id"], lease_id,
                             (_now() + timedelta(seconds=LEASE_TTL_SEC)).isoformat()):
        return {"status": "rejected", "code": "invalid_transition"}
    return {"status": "ok", "intent_id": intent_id, "lease_expires_in_sec": LEASE_TTL_SEC}


def expire_leases(conn) -> list[str]:
    """租约过期且 result 为空才回 queued；unknown 等终态不受影响。"""
    return store.expire_leases(conn, _now().isoformat())
