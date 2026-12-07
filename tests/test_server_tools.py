"""§2.7 四个意图 MCP 工具注册：create/get/list/cancel；confirm 与 report 不进 MCP 面。"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import server


def _tool_names():
    mcp = server.build_mcp()
    return {t.name for t in asyncio.run(mcp.list_tools())}


def test_four_intent_tools_registered():
    names = _tool_names()
    for n in ("create_application_intent", "get_application_intent",
              "list_application_intents", "cancel_application_intent"):
        assert n in names, n


def test_confirm_and_report_not_mcp_tools():
    # confirm 只走 UI 端点；report_application_result 只走桥端点，均不得注册为 MCP 工具。
    names = _tool_names()
    assert "confirm_application_intent" not in names
    assert "report_application_result" not in names


def test_registered_tools_have_input_and_output_schema():
    mcp = server.build_mcp()
    for n in ("create_application_intent", "get_application_intent",
              "list_application_intents", "cancel_application_intent"):
        tool = asyncio.run(mcp.get_tool(n))
        assert tool.parameters is not None and tool.parameters.get("type") == "object", n
        assert tool.output_schema is not None, n


def test_create_rejects_batch_input():
    # §2.8 批量请求直接拒绝：create_application_intent 的 job_id/resume_ref 类型是标量 str。
    # FastMCP 层会拒绝数组输入；函数签名保证参数类型为 str（标量），不接受 list/array。
    import inspect
    sig = inspect.signature(server.create_application_intent)
    for pname in ("job_id", "resume_ref"):
        ann = sig.parameters[pname].annotation
        assert ann == "str" or ann is str, f"{pname} must be str, got {ann!r}"