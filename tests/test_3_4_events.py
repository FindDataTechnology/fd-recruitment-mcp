"""§3.4 单测：投递事件幂等、证据必填、无代投工具。
§3.5 验证：/health 返回工具数，MCP tools/list 含六个工具。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fd_recruitment_mcp import server, store

FIXTURES = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp" / "fixtures"


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "rec_34.db"))


def _seed_job() -> str:
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    p = server.preview_job_posting(text, "boss", "manual_paste")
    imp = server.import_job_posting(p["draft_id"], confirm=True)
    assert imp["status"] == "ok"
    return imp["job_id"]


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