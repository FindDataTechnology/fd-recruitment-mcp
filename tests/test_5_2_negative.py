"""§5.2 缺的两条负例：批量导入被拒、自动投递被拒。"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from fd_recruitment_mcp import server, sources, store

FIXTURES = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp" / "fixtures"


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "negative52.db"))


def test_batch_import_rejected():
    csv = (FIXTURES / "linkedin_jobs.csv").read_text(encoding="utf-8")
    out = server.preview_job_posting(csv, "linkedin", "user_export")
    assert out["status"] == "rejected" and out["code"] == "single_job_only"
    assert "只解析一条" in out["detail"]
    c = store.connect(os.environ["FD_RECRUITMENT_DB"])
    assert c.execute("SELECT COUNT(*) FROM import_drafts").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM job_postings").fetchone()[0] == 0


def test_auto_apply_rejected(monkeypatch):
    # 没有代投工具，写工具被过滤且不进可调用清单。
    write = sources.filter_local_tools(["search_jobs", "submit_easy_apply", "apply"])
    assert write["write_tools_blocked"] is True
    assert set(write["blocked_tools"]) == {"submit_easy_apply", "apply"}
    assert write["read_tools"] == ["search_jobs"]
    names = {t.name for t in asyncio.run(server.build_mcp().list_tools())}
    assert not ({"submit_easy_apply", "apply", "confirm_application_intent",
                 "report_application_result"} & names)

    # 即使开了写开关，创建意图也只停在 awaiting_confirmation，不产生投递事件。
    for key, value in (("FD_RECRUITMENT_WRITE_ENABLED", "1"),
                       ("FD_RECRUITMENT_WRITE_BOSS", "1"),
                       ("FD_RECRUITMENT_DEVICE_ID", "d1"),
                       ("FD_RECRUITMENT_DEVICE_ONLINE", "1")):
        monkeypatch.setenv(key, value)
    text = (FIXTURES / "boss_paste.txt").read_text(encoding="utf-8")
    imp = server.import_job_posting(server.preview_job_posting(
        text, "boss", "manual_paste")["draft_id"], confirm=True)
    got = server.create_application_intent(imp["job_id"], "resume-main")
    assert got["status"] == "ok" and got["state"] == "awaiting_confirmation"
    assert store.list_events(store.connect(os.environ["FD_RECRUITMENT_DB"]),
                             imp["job_id"]) == []
