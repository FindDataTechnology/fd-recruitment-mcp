"""fd-recruitment-mcp 的 CLI（与 MCP 面同一层）。

    fd-recruitment-mcp sources
    fd-recruitment-mcp preview  --source boss --capture-mode manual_paste --text-file boss_paste.txt
    fd-recruitment-mcp import  --draft-id <id>
    fd-recruitment-mcp get     --job-id <id>
    fd-recruitment-mcp event   --job-id <id> --stage applied --occurred-at <iso> --evidence <text>
    fd-recruitment-mcp events  [--job-id <id>]

退出码：0 成功 / 2 被拒或参数错。统一从 `FD_RECRUITMENT_DB` 取库路径。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import server


def _print(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _fail(payload: dict) -> int:
    _print(payload)
    return 2 if payload.get("status") == "rejected" else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fd-recruitment-mcp")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("sources")

    p_preview = sub.add_parser("preview")
    p_preview.add_argument("--source", required=True)
    p_preview.add_argument("--capture-mode", required=True)
    p_preview.add_argument("--text-file", required=True)

    p_import = sub.add_parser("import")
    p_import.add_argument("--draft-id", required=True)

    p_get = sub.add_parser("get")
    p_get.add_argument("--job-id", required=True)

    p_event = sub.add_parser("event")
    p_event.add_argument("--job-id", required=True)
    p_event.add_argument("--stage", required=True)
    p_event.add_argument("--occurred-at", required=True)
    p_event.add_argument("--evidence", required=True)

    p_events = sub.add_parser("events")
    p_events.add_argument("--job-id")

    a = ap.parse_args(argv)

    if a.cmd == "sources":
        return _fail(server.list_recruitment_sources())
    if a.cmd == "preview":
        text = open(a.text_file, encoding="utf-8").read()
        return _fail(server.preview_job_posting(text, a.source, a.capture_mode))
    if a.cmd == "import":
        return _fail(server.import_job_posting(a.draft_id, confirm=True))
    if a.cmd == "get":
        return _fail(server.get_job_posting(a.job_id))
    if a.cmd == "event":
        return _fail(server.record_application_event(a.job_id, a.stage, a.occurred_at, a.evidence))
    if a.cmd == "events":
        return _fail(server.list_application_events(a.job_id))
    return 2


if __name__ == "__main__":
    sys.exit(main())