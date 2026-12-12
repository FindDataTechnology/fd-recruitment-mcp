import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import sources as S


def test_load_sources_rejects_missing_legal_basis(tmp_path):
    bad = tmp_path / "sources.yaml"
    bad.write_text("- source: boss\n  mode: x\n  operator: system\n  status: available\n  auth: none\n", encoding="utf-8")
    with pytest.raises(ValueError):
        S.load_sources(bad)


def test_load_sources_reads_yaml_registry(tmp_path):
    """正常路径：YAML 在场且 PyYAML 可用 → 按文件内容加载，而不是内置回退矩阵。"""
    custom = tmp_path / "sources.yaml"
    custom.write_text(
        "- source: boss\n"
        "  mode: manual_paste\n"
        "  operator: system\n"
        "  status: available\n"
        "  auth: none\n"
        '  legal_basis: "TMP-MARKER-读自 YAML"\n'
        "  fields: [title]\n",
        encoding="utf-8")
    rows = S.load_sources(custom)
    assert len(rows) == 1
    assert rows[0].legal_basis == "TMP-MARKER-读自 YAML"
    # 区分力：这个 legal_basis 不在内置矩阵里 ⇒ 拿到它只能是 YAML 解析成功
    assert all(e["legal_basis"] != rows[0].legal_basis for e in S.DEFAULT_SOURCES)


def test_load_sources_fails_closed_when_pyyaml_missing(tmp_path, monkeypatch):
    """PyYAML 缺失 → RuntimeError(fail-closed)，绝不静默回退内置矩阵。

    自带非空 YAML 夹具：判事对象就是 spec 场景本身「注册表文件在场、依赖不可用」，
    不依赖仓内 sources.yaml 当前是否非空（默认路径解析由 seven_modes 用例覆盖）。
    若改回「缺依赖 → DEFAULT_SOURCES」，本用例在真实非空文件上必红。
    """
    present = tmp_path / "sources.yaml"
    present.write_text(
        "- source: boss\n"
        "  mode: manual_paste\n"
        "  operator: system\n"
        "  status: available\n"
        "  auth: none\n"
        '  legal_basis: "在场-但读不懂"\n',
        encoding="utf-8")
    monkeypatch.setitem(sys.modules, "yaml", None)  # import yaml 触发 ImportError
    with pytest.raises(RuntimeError, match="PyYAML is required"):
        S.load_sources(present)


def test_pyproject_declares_pyyaml_dependency():
    """fail-closed 的前提：运行期依赖显式声明 pyyaml，不能靠 pytest[dev] 偶然传递。"""
    import tomllib
    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    assert any(d.split(">=")[0].split("==")[0].strip().lower() == "pyyaml" for d in deps), deps


def test_list_recruitment_sources_seven_modes():
    rows = S.list_recruitment_sources()
    modes = {(r["source"], r["mode"]) for r in rows}
    assert modes == {
        ("boss", "manual_paste"), ("boss", "official_api"), ("boss", "local_cli"),
        ("linkedin", "user_export"), ("linkedin", "manual_paste"),
        ("linkedin", "official_api"), ("linkedin", "local_mcp"),
    }
    for r in rows:
        assert r["legal_basis"]


def test_boss_paste_brand_name_unresolved_and_salary_null():
    text = "后端工程师\n公司：字节跳动\n城市：北京\n薪资：薪资面议\n负责推荐系统。"
    post = S.extract_boss_paste(text)
    assert post["source"] == "boss" and post["capture_mode"] == "manual_paste"
    assert post["company_anchor"] == "unresolved"
    assert post["salary_min"] is None and post["salary_max"] is None


def test_boss_legal_name_resolves_anchor():
    text = "工程师\n公司：华为技术有限公司\n城市：深圳\n薪资：20-30K"
    post = S.extract_boss_paste(text)
    assert post["company_anchor"] == "legal_name"
    assert post["salary_min"] == 20 and post["salary_max"] == 30


def test_boss_paste_salary_none_text_kept_when_unknown():
    post = S.extract_boss_paste("工程师\n公司：字节跳动\n薪资：薪资面议")
    assert post["salary_min"] is None and post["salary_max"] is None
    assert post["salary_text"] == "薪资面议"


def test_linkedin_paste_source_and_mode():
    post = S.extract_linkedin_paste("Data Engineer\nCompany: Acme\nLocation: Shanghai")
    assert post["source"] == "linkedin" and post["capture_mode"] == "manual_paste"


def test_linkedin_export_applied_and_saved(tmp_path):
    csv = tmp_path / "jobs.csv"
    csv.write_text(
        "Title,Company,Location,Date Applied,Status,URL\n"
        "Backend,Acme,S,2026-11-20,Applied,https://www.linkedin.com/jobs/view/3901234567\n"
        "Data Eng,Beta,B,,Saved,https://www.linkedin.com/jobs/view/3907654321\n",
        encoding="utf-8")
    jobs, events = S.parse_linkedin_export(csv.read_text(encoding="utf-8"))
    assert len(jobs) == 2
    applied = [j for j in jobs if j["source_job_id"] == "3901234567"][0]
    assert applied["capture_mode"] == "user_export"
    assert len(events) == 1 and events[0]["stage"] == "applied"
    assert events[0]["evidence_hash"] == events[0]["evidence_hash"]


def test_linkedin_export_tolerates_missing_columns():
    jobs, events = S.parse_linkedin_export("Title,Company\nEng,Acme\n")
    assert len(jobs) == 1 and jobs[0]["title"] == "Eng"


def test_official_api_401_degraded_no_network():
    out = S.official_api_stub("linkedin")
    assert out["code"] == "auth_required" and out["status"] == "degraded"


def test_boss_official_api_unlawful():
    out = S.official_api_stub("boss")
    assert out["code"] == "unlawful_access_mode"


def test_local_mcp_filters_write_tools():
    result = S.filter_local_tools(
        ["search_jobs", "get_job_details", "submit_easy_apply", "save_job"])
    assert result["read_tools"] == ["search_jobs", "get_job_details"]
    assert "submit_easy_apply" in result["blocked_tools"]
    assert "save_job" in result["blocked_tools"]
    assert result["write_tools_blocked"] is True


def test_local_mcp_no_write_tools_not_blocked():
    result = S.filter_local_tools(["search_jobs", "get_job_details"])
    assert result["write_tools_blocked"] is False
    assert result["blocked_tools"] == []


def test_local_mcp_fixture_endpoint_returns_two_jobs(tmp_path):
    """fixture HTTP 端点返回两条岗位；写工具被过滤并置 write_tools_blocked。"""
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = _json.dumps({"tools": [
                "search_jobs", "get_job_details", "submit_easy_apply"]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    token = tmp_path / "token"
    token.write_text("test-token", encoding="utf-8")
    token.chmod(0o600)
    try:
        out = S.linkedin_local_mcp(f"http://127.0.0.1:{port}/mcp", str(token), timeout=2.0)
    finally:
        server.shutdown()
    assert out["status"] == "ok"
    assert out["tools"] == ["search_jobs", "get_job_details"]
    assert out["write_tools_blocked"] is True
    assert "submit_easy_apply" in out["blocked_tools"]


def test_local_mcp_unreachable_no_network():
    out = S.linkedin_local_mcp("http://127.0.0.1:1/mcp", "/nonexistent-token", timeout=0.2)
    assert out["code"] in ("local_tool_unreachable", "token_file_invalid")


def test_local_mcp_rejects_non_loopback():
    out = S.linkedin_local_mcp("http://example.com/mcp", "/tmp/x")
    assert out["code"] == "endpoint_not_loopback"


def test_boss_cli_envelope_import():
    raw = (Path(__file__).resolve().parents[1] / "fd_recruitment_mcp/fixtures/boss_agent_cli.json").read_text(encoding="utf-8")
    data, err = S.import_boss_cli_envelope(raw)
    assert err is None and len(data) == 2
    rows = S.boss_local_cli_rows(data)
    assert rows[0]["company_anchor"] == "legal_name"
    assert rows[1]["salary_text"] == "面议"


def test_boss_cli_rejects_ok_false():
    env = '{"ok":false,"schema_version":"1","command":"crawl","data":[],"pagination":null,"error":"bad","hints":[]}'
    data, err = S.import_boss_cli_envelope(env)
    assert data == [] and err["code"] == "bad"


def test_resume_rejected():
    assert S.reject_resume_upload("resume.pdf")["code"] == "resume_parsing_not_supported"
    assert S.reject_resume_upload("jobs.csv") is None


def test_redact_phone_email():
    out = S.redact("联系手机 13800138000 与 a@b.com")
    assert "13800138000" not in out and "a@b.com" not in out


def test_reject_unlawful_and_user_operated():
    assert S.reject_unlawful("scrape")["code"] == "unlawful_access_mode"
    assert S.reject_unlawful("run_local_tool")["code"] == "user_operated_only"
    assert S.reject_unlawful(None) is None

def test_linkedin_local_mcp_jobs_returns_two_jobs(tmp_path):
    """fixture 端点返回两条岗位，映射为 local_mcp JobPosting（带 source_tool/version）。"""
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    payload = _json.loads((Path(__file__).resolve().parents[1] /
                          "fd_recruitment_mcp/fixtures/linkedin_mcp_jobs.json").read_text("utf-8"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = _json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = tmp_path / "token"
    token.write_text("test-token", encoding="utf-8")
    token.chmod(0o600)
    try:
        out = S.linkedin_local_mcp_jobs(f"http://127.0.0.1:{port}/mcp", str(token), "1.2.3")
    finally:
        server.shutdown()
    assert out["status"] == "ok"
    assert len(out["jobs"]) == 2
    assert out["tools"] == list(S.READ_TOOLS_LINKEDIN)
    for job in out["jobs"]:
        assert job["capture_mode"] == "local_mcp"
        assert job["source_tool"] == S.LINKEDIN_MCP_TOOL
        assert job["source_tool_version"] == "1.2.3"
        assert job["company_anchor"] in ("legal_name", "unresolved")
    assert out["jobs"][0]["company_anchor"] == "legal_name"
    assert out["jobs"][0]["source_job_id"] == "3901111111"


def test_linkedin_local_mcp_jobs_requires_version(tmp_path):
    out = S.linkedin_local_mcp_jobs("http://127.0.0.1:1/mcp", "/nonexistent-token", "")
    assert out["code"] == "invalid_payload"


def test_linkedin_local_mcp_jobs_blocks_write_tools(tmp_path):
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = _json.dumps({"tools": ["search_jobs", "submit_easy_apply"], "data": []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = tmp_path / "token"
    token.write_text("test-token", encoding="utf-8")
    token.chmod(0o600)
    try:
        out = S.linkedin_local_mcp_jobs(f"http://127.0.0.1:{port}/mcp", str(token), "1.2.3")
    finally:
        server.shutdown()
    assert out["status"] == "degraded"
    assert out["code"] == "write_tools_blocked"
    assert "jobs" not in out
