"""§2.7 MCP 工具注册静态校验：四个意图工具在 TOOLS 列表中，confirm/report 不在。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import server

REQUIRED = ("create_application_intent", "get_application_intent",
            "list_application_intents", "cancel_application_intent")
FORBIDDEN = ("confirm_application_intent", "report_application_result")


def test_four_intent_tools_in_tools_list():
    assert all(n in server.TOOLS for n in REQUIRED)


def test_confirm_and_report_not_registered():
    assert all(n not in server.TOOLS for n in FORBIDDEN)


def test_tool_registration_order():
    # build_mcp 注册顺序与 TOOLS 一致
    idx = [server.TOOLS.index(n) for n in REQUIRED]
    assert idx == sorted(idx)