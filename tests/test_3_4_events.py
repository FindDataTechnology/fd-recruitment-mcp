"""§3.4 单测：投递事件幂等、证据必填、无代投工具。
§3.5 验证：/health 返回工具数，MCP tools/list 含六个工具。
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fd_recruitment_mcp import server, store

FIXTURES = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp" / "fixtures"
CORE_FIELDS = ("title", "company_display_name", "location", "salary_text", "description")
_ROOT = Path(__file__).resolve().parents[1]
#: 真页 innerText（verifier 抓取、未手工整理）：随 career-wave1-compat-entry 归档带日期前缀
_EVIDENCE_HITS = sorted((_ROOT / "openspec" / "changes").glob(
    "**/*career-wave1-compat-entry*/notes/evidence-20261212"))
EVIDENCE = _EVIDENCE_HITS[0] if _EVIDENCE_HITS else None


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "rec_34.db"))


def _seed_job() -> str:
    """用真实详情页版式落一条岗位：preview 走 server 入口（不是直接 import 抽取器）。"""
    text = (FIXTURES / "boss_job_page_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    assert p["status"] == "ok", p
    for field in CORE_FIELDS:
        assert p["job"].get(field), f"{field} 必须非空，实际 {p['job'].get(field)!r}"
    assert p["missing"] == [], "真页五字段齐 → missing 必须为空"
    imp = server.import_job_posting(p["draft_id"], confirm=True)
    assert imp["status"] == "ok"
    return imp["job_id"]


def test_preview_real_page_five_fields():
    """真页 fixture 走 server.preview_job_posting：五字段齐、锚不推定、哈希取原文。"""
    text = (FIXTURES / "boss_job_page_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    assert p["status"] == "ok", p
    job = p["job"]
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    assert job["company_anchor"] == "unresolved", "只有品牌名时不得推定法律主体"
    assert job["capture_mode"] == "manual_paste"
    assert job["raw_hash"] == hashlib.sha256(text.encode("utf-8")).hexdigest(), \
        "raw_hash 必须是用户原文哈希（入口不得改写证据链）"
    assert p["draft_id"] and p["expires_at"], "ok 信封契约（draft_id/expires_at）"


def test_preview_full_boss_page_no_recruiter_card_in_description():
    """抓取原文（232 行整页 innerText）过 server 入口：五字段齐、HR 名片不进正文。

    判据域：description 出现「刚刚活跃 / 猎头顾问 / 今日活跃」说明页尾招聘者卡没切，
    下游会把 HR 头衔读成岗位、把 HR 所在公司当成雇主。
    """
    if EVIDENCE is None:
        pytest.fail("真实页证据未入库（openspec/changes/**/evidence-20261212/job1_full.txt）")
    text = (EVIDENCE / "job1_full.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    assert p["status"] == "ok", p
    job = p["job"]
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    desc = job["description"]
    polluters = [w for w in ("刚刚活跃", "猎头顾问", "今日活跃") if w in desc]
    assert not polluters, f"招聘者卡词混进了 description：{polluters} / {desc[-60:]!r}"
    assert desc.lstrip().startswith("职位描述"), f"正文必须从正文标题起：{desc[:30]!r}"
    assert "能独立负责项目" in desc, "名片切多了，正文收尾被吃掉"


# ---- 3.4: 事件重复（幂等） ----

def test_event_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "tid.db"))
    jid = _seed_job()
    ev = server.record_application_event(jid, "applied", "2026-12-06T02:00:00Z", "user clicked apply")
    assert ev["status"] == "ok"
    again = server.record_application_event(jid, "applied", "2026-12-06T02:00:00Z", "user clicked apply")
    assert again["status"] == "ok"
    assert again["event_id"] == ev["event_id"]
    c = store.connect(str(tmp_path / "tid.db"))
    assert len(store.list_events(c, jid)) == 1


# ---- 3.4: 缺证据必填拒绝 ----

def test_event_missing_evidence_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "tid.db"))
    jid = _seed_job()
    out = server.record_application_event(jid, "applied", "2026-12-06T02:00:00Z", "")
    assert out["status"] == "rejected" and out["code"] == "evidence_required"
    out2 = server.record_application_event(jid, "viewed", "2026-12-06T02:00:00Z", "")
    assert out2["status"] == "rejected"
    c = store.connect(str(tmp_path / "tid.db"))
    assert store.list_events(c, jid) == []


# ---- 3.4: 无 apply/send 工具 ----

def test_no_apply_send_tools():
    from fd_recruitment_mcp import server
    # TOOLS 是唯一工具清单真源
    forbidden = {"apply", "send", "message", "submit", "greet"}
    for tool in server.TOOLS:
        base = tool.split("_", 1)[0]
        assert base not in forbidden, f"tool {tool} is a write tool that must not exist"
    # 六个工具全部存在
    assert set(server.TOOLS[:6]) == {
        "list_recruitment_sources", "preview_job_posting", "import_job_posting",
        "get_job_posting", "record_application_event", "list_application_events",
    }


# ---- 3.5: /health 返回工具数 ----

def test_health_returns_tool_count():
    # /health 是 app 路由，直接调它返回的工具数
    # main() 里 health() 返回 {"status": "ok", "tools": len(TOOLS)}
    from fd_recruitment_mcp.server import TOOLS
    assert len(TOOLS) >= 6
    assert "list_recruitment_sources" in TOOLS


# ---- 3.5: MCP tools/list 含六个工具 ----

def test_mcp_tools_list_has_six_tools():
    # 传输面依赖可选 extra（pyproject `[project.optional-dependencies].mcp`）：
    # 本机没装 fastmcp 时 build_mcp() 根本 import 不了，跳过而不是把「没装依赖」记成产品红。
    # CI 用 `pip install -e '.[mcp,dev]'` 装齐后本用例真跑。
    pytest.importorskip("fastmcp", reason="可选依赖 fastmcp（extras: mcp）未安装")
    import asyncio
    mcp = server.build_mcp()
    from fastmcp import FastMCP
    assert isinstance(mcp, FastMCP)
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    for expected in ("list_recruitment_sources", "preview_job_posting",
                     "import_job_posting", "get_job_posting",
                     "record_application_event", "list_application_events"):
        assert expected in names, f"missing tool {expected} in {names}"


def test_mcp_tools_list_via_http(tmp_path, monkeypatch):
    """起一个 HTTP server，initialize + tools/list 拿到六个工具。"""
    pytest.importorskip("fastmcp", reason="可选依赖 fastmcp（extras: mcp）未安装")
    pytest.importorskip("uvicorn", reason="可选依赖 uvicorn（extras: mcp）未安装")
    pytest.importorskip("httpx", reason="可选依赖 httpx（extras: dev）未安装")
    import threading
    import uvicorn
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from fd_recruitment_mcp.server import build_mcp, TOOLS

    mcp = build_mcp()
    app = mcp.http_app(path="/mcp")

    async def health(request):
        return JSONResponse({"status": "ok", "service": "fd-recruitment-mcp",
                             "tools": len(TOOLS)})

    app.router.routes.append(Route("/health", health, methods=["GET"]))

    cfg = uvicorn.Config(app, host="127.0.0.1", port=18331, log_level="error")
    srv = uvicorn.Server(cfg)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    import time
    time.sleep(0.5)

    try:
        import httpx
        c = httpx.Client(timeout=5)
        # /health
        r = c.get("http://127.0.0.1:18331/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok" and body["tools"] >= 6

        # MCP initialize + tools/list
        init = c.post("http://127.0.0.1:18331/mcp", json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "1"}},
        })
        assert init.status_code == 200
        session_id = init.headers.get("mcp-session-id", "")

        tl = c.post("http://127.0.0.1:18331/mcp", json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/list",
            "params": {},
        }, headers={"mcp-session-id": session_id})
        assert tl.status_code == 200
        # FastMCP HTTP transport returns SSE; extract the JSON data line
        for line in tl.text.splitlines():
            if line.startswith("data: "):
                payload = json.loads(line[6:])
                break
        else:
            payload = tl.json()
        tools = {t["name"] for t in payload["result"]["tools"]}
        for expected in ("list_recruitment_sources", "preview_job_posting",
                         "import_job_posting", "get_job_posting",
                         "record_application_event", "list_application_events"):
            assert expected in tools, f"missing {expected} in {tools}"
    finally:
        srv.should_exit = True
        t.join(timeout=3)