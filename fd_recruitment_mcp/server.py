"""fd-recruitment-mcp 的 MCP 工具面（十个工具 + /health）。

工具命名 `动词_名词`。存储路径由 `FD_RECRUITMENT_DB` 指定（缺省 recruitment.db）。
诚实降级：无凭据 / 无端点 → 结构化错误，不伪造岗位或事件。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from . import compat_entry as CE
from . import models as M
from . import sources as S
from . import intents as I
from . import store

TOOLS = [
    "list_recruitment_sources",
    "preview_job_posting",
    "import_job_posting",
    "get_job_posting",
    "record_application_event",
    "list_application_events",
    "create_application_intent",
    "get_application_intent",
    "list_application_intents",
    "cancel_application_intent",
]


def _conn():
    return store.connect(os.environ.get("FD_RECRUITMENT_DB", "recruitment.db"))


class _EntryRejected(Exception):
    """manual_paste 的结构化拒绝（compat_entry 信封）：`_wrap` 原样透传，不改写成 invalid_payload。

    compat_entry 的拒绝带 `code`（not_a_job_posting）、`hint`、`matched_markers` 与
    `missing_signals`——这些是给用户的「为什么不像岗位」证据；压成通用 ValueError 会把
    拒绝语义（可执行提示）丢掉。
    """

    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(str(payload.get("detail") or payload.get("code") or "rejected"))
        self.payload = dict(payload)


def _wrap(fn):
    try:
        return fn()
    except _EntryRejected as e:
        return e.payload
    except (M.ValidationError, ValueError) as e:
        return {"status": "rejected", "code": "invalid_payload", "detail": str(e)}
    except store.NotFound:
        return {"status": "not_found"}


#: 旧版「公司：/城市：/薪资：」标签式短粘贴（compat_entry 之前的唯一可解析形态）。
_LABEL_LINE_RE = re.compile(r"^(公司|城市|地点|地址|薪资)[：:]\s*(.*)$")


def _layout_from_labeled_paste(text: str) -> str | None:
    """旧标签式短粘贴 → 详情页版式（标题 / 薪资 / 地点 / 公司 / 职位描述 + 正文）。

    只为让**同一条抽取器**（compat_entry.extract_manual_paste）也吃旧式短粘贴：
    标签行按版式位重排、标签词去掉，正文原样接在「职位描述」之后。没有标签行返回 None
    （原文不动，交抽取器原样判）。不在正文里找标签——正文开始的「地址：」不是版式元信息。
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    labels: dict[str, str] = {}
    body: list[str] = []
    title: str | None = None
    for line in lines:
        match = _LABEL_LINE_RE.match(line) if not body else None
        if match is not None:
            labels.setdefault(match.group(1), match.group(2).strip())
            continue
        if title is None:
            title = line
        else:
            body.append(line)
    if not labels:
        return None
    out: list[str] = [title] if title else []
    location = labels.get("城市") or labels.get("地点") or labels.get("地址")
    if labels.get("薪资"):
        out.append(labels["薪资"])
    if location:
        out.append(location)
    if labels.get("公司"):
        out.append(labels["公司"])
    if body:
        out += ["职位描述", *body]
    return "\n".join(out)


def manual_paste_job(text: str, *, source: str = "boss") -> dict[str, Any]:
    """manual_paste 的唯一抽取入口：`compat_entry.extract_manual_paste`。

    生产入口（preview / probe）都走这里，判据才落在真正的判定环节——直接 import
    compat_entry 的测试不算「入口已接线」。返回 JobPosting 载荷（含 job_id /
    company_anchor / raw_hash）；文本不像岗位时抛 `_EntryRejected`，不产假岗位。

    旧标签式短粘贴（「公司：/城市：/薪资：」）先归一到详情页版式再走同一抽取器；
    `raw_hash` / `job_id` 一律取**用户原文**哈希——归一只是输入适配，不改写证据链。
    """
    result = CE.extract_manual_paste(text, source=source)
    if result.get("status") != "ok":
        normalized = _layout_from_labeled_paste(text)
        if normalized is not None:
            retry = CE.extract_manual_paste(normalized, source=source)
            if retry.get("status") == "ok":
                result = retry
    if result.get("status") != "ok":
        raise _EntryRejected(result)
    post = dict(result["job"])
    raw_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    post["raw_hash"] = raw_hash
    post["job_id"] = raw_hash
    return post


def _draft_from(text: str, source: str, capture_mode: str) -> tuple[dict[str, Any], list[str]]:
    """从用户输入生成一条预览草稿（只解析一条，不落库）。"""
    if capture_mode == "user_export":
        jobs, _ = S.parse_linkedin_export(text)
        if not jobs:
            raise ValueError("no rows parsed from user export")
        post = jobs[0]
    elif source == "boss" and capture_mode == "manual_paste":
        post = manual_paste_job(text, source="boss")
    elif source == "linkedin" and capture_mode == "manual_paste":
        post = S.extract_linkedin_paste(text)
    else:
        raise ValueError(f"unsupported source/mode: {source}/{capture_mode}")
    missing = [f for f in ("title", "company_display_name") if not post.get(f)]
    return post, missing


def list_recruitment_sources() -> dict[str, Any]:
    """返回来源、模式、状态、reason、last_checked_at。unavailable 不返回空岗位列表。"""

    def go():
        return {"status": "ok", "sources": S.list_recruitment_sources()}

    return _wrap(go)


def preview_job_posting(text: str, source: str, capture_mode: str,
                        capture_token: str | None = None) -> dict[str, Any]:
    """只解析一条，返回草稿、缺失字段、raw_hash、expires_at；不写库；批量输入拒绝。"""

    def go():
        if capture_mode == "user_export":
            jobs, _ = S.parse_linkedin_export(text)
            if len(jobs) > 1:
                return {"status": "rejected", "code": "single_job_only",
                        "detail": "preview 只解析一条；批量导入不支持，请逐条预览"}
        post, missing = _draft_from(text, source, capture_mode)
        draft_id = hashlib.sha256(
            f"{source}:{capture_mode}:{post['raw_hash']}".encode("utf-8")).hexdigest()[:16]
        draft = M.ImportDraft(
            draft_id=draft_id, job=post, missing=missing, raw_hash=post["raw_hash"],
            capture_mode=capture_mode,
            expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
        )
        store.save_draft(_conn(), draft.model_dump())
        return {"status": "ok", "draft_id": draft_id, "job": post, "missing": missing,
                "raw_hash": post["raw_hash"],
                "expires_at": draft.expires_at}

    return _wrap(go)


def import_job_posting(draft_id: str, confirm: bool = False) -> dict[str, Any]:
    """要求 draft_id + confirm=true 才写库；重复导入幂等；未确认返回 confirmation_required。"""

    def go():
        if not confirm:
            return {"status": "rejected", "code": "confirmation_required",
                    "detail": "import requires confirm=true"}
        c = _conn()
        draft = store.load_draft(c, draft_id)
        if not draft:
            return {"status": "not_found", "code": "draft_unknown", "draftId": draft_id}
        if draft["expires_at"] < datetime.now(timezone.utc).isoformat():
            return {"status": "rejected", "code": "draft_expired", "detail": "draft expired; re-preview"}
        job = draft["job"]
        job_id = store.upsert_job(c, job)
        return {"status": "ok", "job_id": job_id, "job": job}

    return _wrap(go)


def get_job_posting(job_id: str, source: str | None = None) -> dict[str, Any]:
    """读一条岗位（含溯源字段）。"""

    def go():
        got = store.get_job(_conn(), job_id)
        if not got:
            return {"status": "not_found", "jobId": job_id}
        return {"status": "ok", "job": got}

    return _wrap(go)


def recompute_evidence_hash(evidence: str) -> str:
    """§6.5 审计：证据哈希可复算（与落库 evidence_hash 同一规范 sha256）。"""
    return hashlib.sha256(evidence.encode("utf-8")).hexdigest()


def record_application_event(job_id: str, stage: str, occurred_at: str,
                             evidence: str, *, outcome: str = "submitted",
                             source_tool: str = "", source_tool_version: str = "",
                             executed_at: str = "",
                             verification_required: bool = False) -> dict[str, Any]:
    """追加一条投递事件；证据必填；`(job_id, stage, occurred_at, evidence_hash)` 幂等。"""

    def go():
        c = _conn()
        job = store.get_job(c, job_id)
        if not job:
            return {"status": "not_found", "jobId": job_id}
        if not evidence:
            return {"status": "rejected", "code": "evidence_required"}
        try:
            ev = M.ApplicationEvent(
                job_id=job_id, source=job["source"], stage=stage, occurred_at=occurred_at,
                recorded_at=datetime.now(timezone.utc).isoformat(),
                evidence=evidence, evidence_hash=recompute_evidence_hash(evidence),
                outcome=outcome, source_tool=source_tool,
                source_tool_version=source_tool_version, executed_at=executed_at,
                verification_required=verification_required,
            ).model_dump()
        except M.ValidationError as e:
            return {"status": "rejected", "code": "invalid_event", "detail": str(e)}
        event_id = store.append_event(_conn(), ev)
        return {"status": "ok", "event_id": event_id, **ev}

    return _wrap(go)


def list_application_events(job_id: str | None = None) -> dict[str, Any]:
    """读投递事件（只读溯源）。"""

    def go():
        return {"status": "ok", "events": store.list_events(_conn(), job_id)}

    return _wrap(go)


def create_application_intent(job_id: str, resume_ref: str,
                              answers: dict | None = None) -> dict[str, Any]:
    """创建投递意图（§2.2）。设备/开关等上下文来自服务端环境，不由模型注入。"""

    def go():
        return I.create(_conn(), job_id, resume_ref, answers, ctx=_ctx())

    return _wrap(go)


def get_application_intent(intent_id: str) -> dict[str, Any]:
    """读一条意图的状态与结果（§2.4）。"""

    def go():
        return I.get(_conn(), intent_id, ctx=_ctx())

    return _wrap(go)


def list_application_intents(state: str | None = None) -> dict[str, Any]:
    """列当前用户的意图，可按状态过滤（§2.4）。"""

    def go():
        return I.list_for_user(_conn(), ctx=_ctx(), state=state)

    return _wrap(go)


def cancel_application_intent(intent_id: str) -> dict[str, Any]:
    """取消意图：仅 draft/awaiting_confirmation/queued 可取消（§2.4）。"""

    def go():
        return I.cancel(_conn(), intent_id, ctx=_ctx())

    return _wrap(go)


def _ctx() -> dict[str, Any]:
    """服务端上下文：不信任模型注入，与 create_application_intent 同源。

    §8.7：device_id 未显式配置时取该用户最近活动的未撤销设备；设备在线
    优先看 env 覆盖，否则看 devices.last_seen_at 是否在 180 秒内。
    """
    user_id = os.environ.get("FD_RECRUITMENT_USER_ID", "local")
    device_id = os.environ.get("FD_RECRUITMENT_DEVICE_ID") or None
    last_seen = None
    if not device_id:
        active = store.get_active_device(_conn(), user_id)
        if active:
            device_id = active["device_id"]
            last_seen = active.get("last_seen_at")
    online_env = os.environ.get("FD_RECRUITMENT_DEVICE_ONLINE")
    if online_env is None and last_seen:
        try:
            from datetime import datetime as _dt, timezone as _tz
            seen = _dt.fromisoformat(last_seen.replace("Z", "+00:00")).astimezone(_tz.utc)
            online = (_dt.now(_tz.utc) - seen).total_seconds() <= 180
        except Exception:
            online = False
    else:
        online = (online_env or "0") == "1"
    return {
        "user_id": user_id,
        "device_id": device_id,
        "device_online": online,
        "write_enabled": os.environ.get("FD_RECRUITMENT_WRITE_ENABLED", "0") == "1",
        "sources_enabled": [
            s for s in I.WRITE_SOURCES
            if os.environ.get(f"FD_RECRUITMENT_WRITE_{s.upper()}", "0") == "1"
        ],
    }


def verify_device_token(token: str, device_id: str | None = None) -> dict[str, Any] | None:
    """桥设备鉴权：Bearer token 只以 sha256(token+pepper) 比对，绝不落明文。

    §8.7：优先查 devices 注册表（pair 端点落库），保留 env hash 兼容旧部署。
    """
    if not token:
        return None
    db_device = None
    try:
        db_device = store.find_device_by_token(_conn(), token, _pepper())
    except Exception:
        db_device = None
    if db_device is not None:
        if device_id and device_id != db_device["device_id"]:
            return None
        user_id = db_device["user_id"]
        store.touch_device(_conn(), db_device["device_id"])
        return {"device_id": db_device["device_id"], "user_id": user_id}
    pepper = os.environ.get("FD_RECRUITMENT_DEVICE_TOKEN_PEPPER", "")
    expected = os.environ.get("FD_RECRUITMENT_DEVICE_TOKEN_HASH", "")
    if not expected:
        return None
    digest = hashlib.sha256((token + pepper).encode("utf-8")).hexdigest()
    if not hmac.compare_digest(digest, expected):
        return None
    known_id = os.environ.get("FD_RECRUITMENT_DEVICE_ID", "")
    if device_id and known_id and device_id != known_id:
        return None
    return {"device_id": known_id, "user_id": os.environ.get("FD_RECRUITMENT_USER_ID", "local")}


def _bridge_conn():
    """§2.6 桥领取：配 DSN 走 PG，否则 SQLite。"""
    return store.bridge_connect()


def _pepper() -> str:
    """设备 token 加盐。缺省空（开发）；生产应设置 FD_RECRUITMENT_DEVICE_PEPPER。"""
    return os.environ.get("FD_RECRUITMENT_DEVICE_PEPPER", "")


_OUTCOME_TO_STATE = {
    "submitted": "succeeded",
    "already_applied": "succeeded",
    "blocked": "failed",
    "failed": "failed",
    "unknown": "unknown",
}


def _result_state(outcome: str | None) -> str:
    """执行器 outcome -> 云端终态。任何未知串按 unknown 处理，绝不当作成功。"""
    return _OUTCOME_TO_STATE.get(outcome or "", "unknown")


def _append_result_event(conn, intent: dict, result: dict, state: str) -> str:
    """§8.7：把一次执行结果落成 application_events 行（带 intent_id + evidence_hash）。"""
    outcome = result.get("outcome") or "unknown"
    evidence = json.dumps({
        "intent_id": intent["id"],
        "outcome": outcome,
        "error_code": result.get("error_code"),
        "source_tool": result.get("source_tool"),
        "source_tool_version": result.get("source_tool_version"),
        "evidence_hash": result.get("evidence_hash"),
    }, sort_keys=True, ensure_ascii=False)
    carried_hash = result.get("evidence_hash")
    evidence_hash = carried_hash or recompute_evidence_hash(evidence)
    now = datetime.now(timezone.utc).isoformat()
    event = {
        "job_id": intent["job_id"],
        "source": intent["source"],
        "stage": "applied",
        "occurred_at": result.get("executed_at") or now,
        "recorded_at": now,
        "created_at": now,
        "evidence": evidence,
        "evidence_hash": evidence_hash,
        "outcome": outcome if outcome in M.OUTCOMES else "unknown",
        "source_tool": result.get("source_tool", ""),
        "source_tool_version": result.get("source_tool_version", ""),
        "executed_at": result.get("executed_at", ""),
        "verification_required": state == "unknown",
        "intent_id": intent["id"],
    }
    return store.append_event(conn, event)


def build_mcp():
    from fastmcp import FastMCP
    mcp = FastMCP("fd-recruitment-mcp")
    for fn in (list_recruitment_sources, preview_job_posting, import_job_posting,
               get_job_posting, record_application_event, list_application_events,
               create_application_intent, get_application_intent,
               list_application_intents, cancel_application_intent):
        mcp.tool()(fn)
    return mcp


async def _pair_device_route(request):
    """§1.3 POST /v1/bridge/pair - 配对码换设备凭证；token 只返回一次。"""
    from starlette.responses import JSONResponse
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"status": "rejected", "code": "invalid_payload",
                             "detail": "invalid JSON"}, status_code=400)
    try:
        payload = M.PairingCodeValidateRequest(**body)
    except M.ValidationError as e:
        return JSONResponse({"status": "rejected", "code": "invalid_payload",
                             "detail": str(e)}, status_code=400)
    # §8.7：bridge `pair` 只带 code；user_id 由配对码本身绑定，不从执行器信任。
    user_id = payload.user_id or store.get_pairing_code_user(_conn(), payload.code)
    if not user_id:
        return JSONResponse({"status": "rejected", "code": "pairing_code_invalid"},
                            status_code=404)
    try:
        result = store.pair_device(_conn(), payload.code, user_id, _pepper())
    except Exception as e:
        return JSONResponse({"status": "rejected", "code": "internal_error",
                             "detail": str(e)}, status_code=500)
    if result["status"] != "ok":
        status_map = {"pairing_code_used": 409, "pairing_code_expired": 410,
                      "pairing_code_invalid": 404}
        return JSONResponse({"status": "rejected", "code": result["code"]},
                            status_code=status_map.get(result["code"], 400))
    return JSONResponse({"status": "ok", **result})


async def _revoke_device_route(request):
    """§1.6 POST /v1/bridge/revoke - 撤销设备：未领取意图取消、已领取停止；此后 token 一律 401。"""
    from starlette.responses import JSONResponse
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else ""
    c = _conn()
    device = store.find_device_by_token(c, token, _pepper())
    if device is None:
        return JSONResponse({"status": "rejected", "code": "device_revoked"},
                            status_code=401)
    store.revoke_device(c, device["device_id"])
    summary = store.cancel_device_intents(c, device["device_id"])
    return JSONResponse({"status": "ok", "device_id": device["device_id"], **summary})


def main(transport: str = "stdio", host: str = "127.0.0.1", port: int = 8000) -> None:
    mcp = build_mcp()
    if transport == "stdio":
        mcp.run()
        return

    app = mcp.http_app(path="/mcp")

    # /health 永远可达且返回工具数（探针用），数据面 /mcp 在其外。
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.requests import Request

    async def health(request):
        return JSONResponse({"status": "ok", "service": "fd-recruitment-mcp",
                             "tools": len(TOOLS)})

    async def create_pairing_code(request: Request):
        """§1.2 POST /v1/bridge/pairing-codes - 签发 8 位数字配对码，10 分钟 TTL，绑定 user_id。"""
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "invalid JSON"}, status_code=400)

        user_id = body.get("user_id")
        ttl_seconds = body.get("ttl_seconds", 600)
        if not user_id or not isinstance(user_id, str):
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "user_id required"}, status_code=400)
        if not isinstance(ttl_seconds, int) or ttl_seconds < 60 or ttl_seconds > 3600:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "ttl_seconds must be 60-3600"}, status_code=400)

        c = _conn()
        try:
            result = store.create_pairing_code(c, user_id, ttl_seconds)
            return JSONResponse({"status": "ok", **result})
        except Exception as e:
            return JSONResponse({"status": "rejected", "code": "internal_error",
                                 "detail": str(e)}, status_code=500)

    async def confirm_application_intent(request: Request):
        """§2.3 POST /v1/application-intents/{id}/confirm — UI-only（确认页），不注册为 MCP 工具。

        校验 payload 未变、风险已勾选、设备在线；签发 5 分钟一次性确认 token。
        """
        intent_id = request.path_params.get("intent_id")
        if not intent_id:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "intent_id required"}, status_code=400)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "invalid JSON"}, status_code=400)
        payload_hash = body.get("payload_hash")
        acknowledge_risk = body.get("acknowledge_risk")
        if not isinstance(payload_hash, str) or not payload_hash:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "payload_hash required"}, status_code=400)
        if acknowledge_risk is not True:
            return JSONResponse({"status": "rejected", "code": "risk_not_acknowledged"},
                                status_code=400)

        c = _conn()
        try:
            result = I.confirm(c, intent_id, payload_hash, ctx=_ctx(),
                               acknowledge_risk=True)
            status = result.get("status") == "ok" and 200 or 400
            return JSONResponse(result, status_code=status)
        except Exception as e:
            return JSONResponse({"status": "rejected", "code": "internal_error",
                                 "detail": str(e)}, status_code=500)

    async def claim_intent(request: Request):
        """§2.6 POST /v1/bridge/intents/claim — 设备 token 鉴权后领取一条 queued。

        200 带意图信封；204 无活；401 device_revoked；409 write_disabled。
        """
        auth = request.headers.get("authorization", "")
        token = auth[7:] if auth.lower().startswith("bearer ") else ""
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        device_id = body.get("device_id") or request.headers.get("x-device-id")
        device = verify_device_token(token, device_id)
        if device is None:
            return JSONResponse({"status": "rejected", "code": "device_revoked"},
                                status_code=401)
        if os.environ.get("FD_RECRUITMENT_WRITE_ENABLED", "0") != "1":
            return JSONResponse({"status": "rejected", "code": "write_disabled"},
                                status_code=409)
        try:
            result = I.claim_next(_bridge_conn(), ctx=device)
        except Exception as e:
            return JSONResponse({"status": "rejected", "code": "internal_error",
                                 "detail": str(e)}, status_code=500)
        if result.get("status") == "empty":
            from starlette.responses import Response
            return Response(status_code=204)
        status = 200 if result.get("status") == "ok" else 400
        return JSONResponse(result, status_code=status)

    def _bearer(request):
        auth = request.headers.get("authorization", "")
        return auth[7:] if auth.lower().startswith("bearer ") else ""

    async def bridge_status(request: Request):
        """GET /v1/bridge/status — 设备在线/来源/今日计数（bridge status 用）。"""
        token = _bearer(request)
        device = verify_device_token(token)
        if device is None:
            return JSONResponse({"status": "rejected", "code": "device_revoked"},
                                status_code=401)
        c = _bridge_conn()
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0,
                                                   microsecond=0).isoformat()
        count = store.count_intents(c, device["user_id"], today)
        return JSONResponse({
            "status": "ok", "online": True, "device_id": device["device_id"],
            "sources": [s for s in I.WRITE_SOURCES
                        if os.environ.get(f"FD_RECRUITMENT_WRITE_{s.upper()}", "0") == "1"],
            "today_count": count,
            "last_heartbeat": datetime.now(timezone.utc).isoformat(),
        })

    async def intent_heartbeat(request: Request):
        """POST /v1/bridge/intents/{id}/heartbeat — 15 秒续租；过期即 409。"""
        token = _bearer(request)
        device = verify_device_token(token)
        if device is None:
            return JSONResponse({"status": "rejected", "code": "device_revoked"},
                                status_code=401)
        intent_id = request.path_params.get("intent_id")
        try:
            body = await request.json()
        except Exception:
            body = {}
        lease_id = (body or {}).get("lease_id")
        if not isinstance(lease_id, str) or not lease_id:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "lease_id required"}, status_code=400)
        c = _bridge_conn()
        intent = store.get_intent(c, intent_id, device["user_id"])
        if intent is None:
            return JSONResponse({"status": "rejected", "code": "intent_not_found"},
                                status_code=404)
        if intent.get("device_id") and intent["device_id"] != device["device_id"]:
            return JSONResponse({"status": "rejected", "code": "device_mismatch"},
                                status_code=403)
        ctx = {"user_id": device["user_id"], "device_id": device["device_id"]}
        result = I.heartbeat(c, intent_id, lease_id, ctx=ctx)
        if result.get("status") != "ok":
            return JSONResponse(result, status_code=409)
        store.touch_device(c, device["device_id"])
        return JSONResponse(result)

    async def intent_result(request: Request):
        """POST /v1/bridge/intents/{id}/result — 回传一次执行结果并落账。

        幂等：终态再回传返回 already_recorded，不覆盖；租约不匹配返回 409。
        """
        token = _bearer(request)
        device = verify_device_token(token)
        if device is None:
            return JSONResponse({"status": "rejected", "code": "device_revoked"},
                                status_code=401)
        intent_id = request.path_params.get("intent_id")
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "invalid JSON"}, status_code=400)
        result = body.get("result") if isinstance(body, dict) and isinstance(body.get("result"), dict) else body
        if not isinstance(result, dict) or not result.get("outcome"):
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "outcome required"}, status_code=400)
        c = _bridge_conn()
        intent = store.get_intent(c, intent_id, device["user_id"])
        if intent is None:
            return JSONResponse({"status": "rejected", "code": "intent_not_found"},
                                status_code=404)
        if intent.get("device_id") and intent["device_id"] != device["device_id"]:
            return JSONResponse({"status": "rejected", "code": "device_mismatch"},
                                status_code=403)
        if intent.get("state") in I.TERMINAL_STATES:
            return JSONResponse({"status": "already_recorded", "intent_id": intent_id,
                                 "state": intent["state"]})
        if result.get("lease_id") != intent.get("lease_id"):
            return JSONResponse({"status": "rejected", "code": "lease_expired"},
                                status_code=409)
        target = _result_state(result.get("outcome"))
        ctx = {"user_id": device["user_id"], "device_id": device["device_id"]}
        # claim 后执行器可能没显式 start；回传时补齐 claimed→running。
        if intent["state"] == "claimed":
            started = I.start(c, intent_id, ctx=ctx)
            if started.get("status") != "ok":
                return JSONResponse(started, status_code=409)
        finished = I.finish(c, intent_id, target, ctx=ctx, result=result)
        if finished.get("status") != "ok":
            return JSONResponse(finished, status_code=409)
        try:
            event_id = _append_result_event(c, intent, result, target)
        except Exception as e:
            return JSONResponse({"status": "rejected", "code": "event_write_failed",
                                 "detail": str(e)}, status_code=500)
        store.touch_device(c, device["device_id"])
        return JSONResponse({"status": "ok", "intent_id": intent_id,
                             "state": target, "result": result,
                             "event_id": event_id})

    async def create_intent_route(request: Request):
        """POST /v1/application-intents — 确认页创建意图（非 MCP 面）。"""
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"status": "rejected", "code": "invalid_payload",
                                 "detail": "invalid JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"status": "rejected", "code": "invalid_payload"},
                                status_code=400)
        try:
            result = create_application_intent(
                body.get("job_id"), body.get("resume_ref"), body.get("answers"))
        except Exception as e:
            return JSONResponse({"status": "rejected", "code": "internal_error",
                                 "detail": str(e)}, status_code=500)
        status = 200 if result.get("status") == "ok" else 400
        return JSONResponse(result, status_code=status)

    async def get_intent_route(request: Request):
        intent_id = request.path_params["intent_id"]
        result = get_application_intent(intent_id)
        return JSONResponse(result, status_code=200 if result.get("status") == "ok" else 404)

    async def cancel_intent_route(request: Request):
        intent_id = request.path_params["intent_id"]
        result = cancel_application_intent(intent_id)
        return JSONResponse(result, status_code=200 if result.get("status") == "ok" else 409)

    app.router.routes.append(Route("/health", health, methods=["GET"]))
    app.router.routes.append(Route("/v1/bridge/pairing-codes", create_pairing_code, methods=["POST"]))
    app.router.routes.append(
        Route("/v1/bridge/intents/claim", claim_intent, methods=["POST"]))
    app.router.routes.append(
        Route("/v1/application-intents/{intent_id}/confirm",
              confirm_application_intent, methods=["POST"]))
    app.router.routes.append(Route("/v1/bridge/pair", _pair_device_route, methods=["POST"]))
    app.router.routes.append(Route("/v1/bridge/revoke", _revoke_device_route, methods=["POST"]))
    app.router.routes.append(Route("/v1/bridge/status", bridge_status, methods=["GET"]))
    app.router.routes.append(
        Route("/v1/bridge/intents/{intent_id}/heartbeat", intent_heartbeat, methods=["POST"]))
    app.router.routes.append(
        Route("/v1/bridge/intents/{intent_id}/result", intent_result, methods=["POST"]))
    app.router.routes.append(
        Route("/v1/application-intents", create_intent_route, methods=["POST"]))
    app.router.routes.append(
        Route("/v1/application-intents/{intent_id}", get_intent_route, methods=["GET"]))
    app.router.routes.append(
        Route("/v1/application-intents/{intent_id}/cancel", cancel_intent_route, methods=["POST"]))
    import uvicorn
    uvicorn.run(app, host=host, port=port, log_level="info")


def serve_cli(argv: list[str] | None = None) -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", default="stdio", choices=["stdio", "http"])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(argv)
    main(a.transport, a.host, a.port)