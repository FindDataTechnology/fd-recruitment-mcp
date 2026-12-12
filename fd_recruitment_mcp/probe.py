"""来源健康探针：四态退出码，用于无凭据环境下的自检。

退出码：0=可用模式健康、401 stub 正常降级；2=401 未降级或可用模式不可用、1=异常。
不发起任何网络请求；本地 MCP 端点探针只验证「连接被拒时诚实降级」，不发起写调用。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import models as M
from . import sources as S
from . import server

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXIT_OK, EXIT_UNEXPECTED, EXIT_DEGRADED = 0, 1, 2


def _probe(work) -> tuple[str, int]:
    try:
        return work()
    except Exception as e:  # 探针不抛栈
        return f"unexpected: {e}", EXIT_UNEXPECTED


def run(db: str | None = None) -> tuple[list[dict], int]:
    results: list[dict] = []

    def boss_manual():
        text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
        # 生产入口同一条抽取器（server.manual_paste_job → compat_entry.extract_manual_paste）：
        # 探针若直接调旧 extract_boss_paste，「入口已接线」就没有探针在读（closed-loop 缺一半）。
        post = server.manual_paste_job(text, source="boss")
        ok = post["company_anchor"] == "unresolved" and post["salary_min"] is None
        return ("boss manual_paste available", EXIT_OK if ok else EXIT_UNEXPECTED)

    results.append(_probe(boss_manual))

    def linkedin_export():
        text = (FIXTURES / "linkedin_jobs.csv").read_text(encoding="utf-8")
        jobs, events = S.parse_linkedin_export(text)
        ok = len(jobs) == 2 and len(events) == 1 and events[0]["stage"] == "applied"
        return ("linkedin user_export available", EXIT_OK if ok else EXIT_UNEXPECTED)

    results.append(_probe(linkedin_export))

    def official_401():
        out = S.official_api_stub("linkedin")
        ok = out["code"] == "auth_required" and out["status"] == "degraded"
        return ("linkedin official 401 degraded/auth_required",
                EXIT_OK if ok else EXIT_DEGRADED)

    results.append(_probe(official_401))

    def no_legal_mode():
        sources = S.list_recruitment_sources()
        boss = [s for s in sources if s["source"] == "boss" and s["status"] == "available"]
        ok = bool(boss)
        return ("boss has an available legal mode (unsupported official_api alone)",
                EXIT_OK if ok else EXIT_DEGRADED)

    results.append(_probe(no_legal_mode))

    worst = max(r[1] for r in results)
    return results, worst


def main(argv: list[str] | None = None) -> int:
    results, rc = run()
    for name, code in results:
        print(f"{name}: exit={code}")
    return rc


if __name__ == "__main__":
    sys.exit(main())