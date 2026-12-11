"""招聘来源适配器与拒绝语义（openspec: recruitment-source-connectors）。

设计纪律（design.md）：
- 系统侧只 manual_paste / user_export；本机侧只读桥（local_mcp / local_cli）。
- 每个连接器的诚实降级：无凭据 / 无端点 → 返回结构化错误，**不是伪造数据**。
- 不登录、不爬、不批量、不代投、不解析简历。

- 不登录、不爬、不批量、不代投、不解析简历；不执行第三方 CLI。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import models as M

# ---------------------------------------------------------------------------
# 来源注册表

SOURCES_YAML = Path(__file__).resolve().parent / "sources.yaml"
DEFAULT_SOURCES: list[dict[str, Any]] = [
    {"source": "boss", "mode": "manual_paste", "operator": "system", "status": "available",
     "auth": "none", "legal_basis": "用户自行提供文本；不接入平台",
     "fields": ["title", "company", "location", "salary_text", "description"]},
    {"source": "boss", "mode": "official_api", "operator": "system", "status": "unsupported",
     "auth": "enterprise-written-agreement",
     "legal_basis": "BOSS《招聘行为管理规范》9.1 禁止第三方 ATS/插件接入",
     "fields": [], "reason": "协议禁止；无公开开放平台文档，除非书面授权"},
    {"source": "boss", "mode": "local_cli", "operator": "user", "status": "experimental",
     "auth": "user-runs-boss-agent-cli",
     "legal_basis": "用户自跑只读 CLI，系统只导入 JSON/CSV",
     "fields": ["title", "company", "location", "salary_text"], "reason": "账号风险由用户承担"},
    {"source": "linkedin", "mode": "user_export", "operator": "system", "status": "available",
     "auth": "user-export-zip",
     "legal_basis": "用户自己的数据导出；只解析 Jobs.csv 的岗位/申请字段",
     "fields": ["title", "company", "location", "applied_at", "status", "url"]},
    {"source": "linkedin", "mode": "manual_paste", "operator": "system", "status": "available",
     "auth": "none", "legal_basis": "用户自行提供文本；不接入平台",
     "fields": ["title", "company", "location", "salary_text", "description"]},
    {"source": "linkedin", "mode": "official_api", "operator": "system", "status": "gated",
     "auth": "apply-connect/rsc",
     "legal_basis": "LinkedIn 合作方协议；Job Posting API 不对新伙伴开放",
     "fields": [], "reason": "需 Apply Connect/RSC 凭据；首版只有 401 stub"},
    {"source": "linkedin", "mode": "local_mcp", "operator": "user", "status": "experimental",
     "auth": "user-runs-linkedin-mcp-server",
     "legal_basis": "用户自跑只读 MCP，系统只连只读工具",
     "fields": ["title", "company", "location", "url"], "reason": "账号风险由用户承担"},
]


def load_sources(yaml_path: Path | None = None) -> list[M.SourceSpec]:
    """加载来源注册表。缺 `legal_basis` 的条目被拒绝（fail closed）。

    PyYAML 缺失时**直接失败**（RuntimeError），不回退 DEFAULT_SOURCES：
    注册表文件在场却读不懂，只可能是环境缺依赖，静默用内置矩阵等于用旧矩阵冒充注册表。
    """
    path = yaml_path or SOURCES_YAML
    raw: list[dict[str, Any]] = []
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text.strip():
        try:
            import yaml
        except ImportError as exc:  # 缺依赖不是「没配注册表」
            raise RuntimeError(
                "PyYAML is required for source registry (fail-closed): pip install pyyaml"
            ) from exc
        raw = yaml.safe_load(text) or []
    else:
        raw = DEFAULT_SOURCES
    out: list[M.SourceSpec] = []
    for e in raw:
        if not e.get("legal_basis"):
            raise ValueError(f"source entry missing legal_basis: {e.get('source')}/{e.get('mode')}")
        out.append(M.SourceSpec(**e))
    return out


def list_recruitment_sources() -> list[dict[str, Any]]:
    """注册表面：来源、模式、状态、reason、last_checked_at。unavailable 不返回空岗位列表。"""
    now = datetime.now(timezone.utc).isoformat()
    return [
        {
            "source": s.source, "mode": s.mode, "operator": s.operator,
            "status": s.status, "auth": s.auth, "legal_basis": s.legal_basis,
            "fields": s.fields, "reason": s.reason or "", "last_checked_at": now,
        }
        for s in load_sources()
    ]


# ---------------------------------------------------------------------------
# 公司主体锚（不推定品牌名）

_LEGAL_NAME_RE = re.compile(r"[一-龥A-Za-z0-9（）()]+(?:股份有限公司|有限责任公司|有限公司|集团有限公司|合伙企业|个人独资企业)")
_CREDIT_CODE_RE = re.compile(r"(?:统一社会信用代码|信用代码)[：:\s]*([0-9A-Z]{18})")


def resolve_company_anchor(company_display_name: str | None, text: str | None = None) -> str:
    """只有完整法律全称或信用代码才置 legal_name / credit_code；否则 unresolved。"""
    combined = f"{company_display_name or ''}\n{text or ''}"
    m = _CREDIT_CODE_RE.search(combined)
    if m:
        return "credit_code"
    m = _LEGAL_NAME_RE.search(company_display_name or "")
    if m:
        return "legal_name"
    return "unresolved"


# ---------------------------------------------------------------------------
# 抽取（保守：少猜）

def _blank(**kw) -> dict[str, Any]:
    p = {
        "source": kw.pop("source"),
        "capture_mode": kw.pop("capture_mode"),
        "captured_at": kw.pop("captured_at"),
        "company_anchor": "unresolved",
        "raw_hash": "",
    }
    p.update(kw)
    return p


def extract_boss_paste(text: str, captured_at: str | None = None) -> dict[str, Any]:
    """DEPRECATED: use fd_recruitment_mcp.compat_entry.extract_manual_paste

    从 BOSS 粘贴文本保守抽取 title/company/location/salary_text/description。

    只认「公司：/城市：/薪资：」带标签的旧版式，对真实 BOSS 详情页（无标签、
    压行 meta）抽不全 —— 保留本函数仅为 `server._draft_from` 的兼容调用与行为不回退；
    新代码一律走 `compat_entry.extract_manual_paste`（本 change tasks.md 2.1）。
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    title = lines[0] if lines else None
    company = re.search(r"公司[：:]\s*(.+)", text)
    company_name = company.group(1).strip() if company else None
    loc = re.search(r"(?:城市|地点|地址)[：:]\s*(.+)", text)
    salary = re.search(r"薪资[：:]\s*(.+)", text)
    desc = "\n".join(lines[1:]) if len(lines) > 1 else None
    raw_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    post = _blank(source="boss", capture_mode="manual_paste",
                  captured_at=captured_at or datetime.now(timezone.utc).isoformat(),
                  title=title, company_display_name=company_name, location=loc.group(1) if loc else None,
                  salary_text=salary.group(1).strip() if salary else None, description=desc,
                  raw_hash=raw_hash)
    post["company_anchor"] = resolve_company_anchor(company_name, text)
    if post["salary_text"] and "面议" in post["salary_text"]:
        post["salary_min"] = None
        post["salary_max"] = None
    else:
        nums = re.findall(r"\d[\d,]*", post["salary_text"] or "")
        if len(nums) >= 2:
            post["salary_min"] = int(nums[0].replace(",", ""))
            post["salary_max"] = int(nums[1].replace(",", ""))
        else:
            post["salary_min"] = None
            post["salary_max"] = None
    if post["salary_min"] is None and post["salary_max"] is None:
        post["salary_text"] = post["salary_text"] or None
    return post


def extract_linkedin_paste(text: str, captured_at: str | None = None) -> dict[str, Any]:
    """领英手动粘贴：复用文本抽取，source=linkedin。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    title = lines[0] if lines else None
    company = re.search(r"(?:Company|公司)[：:]\s*(.+)", text)
    loc = re.search(r"(?:Location|地点)[：:]\s*(.+)", text)
    raw_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    post = _blank(source="linkedin", capture_mode="manual_paste",
                  captured_at=captured_at or datetime.now(timezone.utc).isoformat(),
                  title=title, company_display_name=company.group(1).strip() if company else None,
                  location=loc.group(1).strip() if loc else None, description=desc_tail(text),
                  raw_hash=raw_hash)
    post["company_anchor"] = resolve_company_anchor(post["company_display_name"], text)
    return post


def desc_tail(text: str) -> str | None:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[1:]) if len(lines) > 1 else None


# ---------------------------------------------------------------------------
# 领英用户导出（Jobs.csv，宽容列映射）

def parse_linkedin_export(csv_text: str, captured_at: str | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """解析 Jobs.csv：返回 (岗位列表, 投递事件)。已申请行同时生成 stage=applied 事件；收藏行只生成岗位。"""
    captured_at = captured_at or datetime.now(timezone.utc).isoformat()
    reader = csv.DictReader(io.StringIO(csv_text))
    jobs: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    for row in reader:
        title = (row.get("Title") or row.get("职位") or row.get("Job Title") or "").strip()
        company = (row.get("Company") or row.get("公司") or "").strip()
        location = (row.get("Location") or row.get("地点") or "").strip()
        url = (row.get("URL") or row.get("网址") or "").strip() or None
        status = (row.get("Status") or row.get("状态") or "").strip().lower()
        source_job_id = _url_job_id(url)
        raw = "|".join(str(v) for v in row.values() if v)
        raw_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        post = _blank(source="linkedin", capture_mode="user_export", captured_at=captured_at,
                      title=title or None, company_display_name=company or None,
                      company_anchor=resolve_company_anchor(company), location=location or None,
                      url=url, source_job_id=source_job_id, raw_hash=raw_hash)
        jobs.append(post)
        if status in ("applied", "已申请", "apply"):
            events.append({
                "job_id": None,  # 入库后由 store 关联；在 server 层替换为真实 job_id
                "source_job_id": source_job_id,
                "stage": "applied",
                "occurred_at": (row.get("Date Applied") or row.get("申请日期") or captured_at),
                "evidence": f"csv-row:{raw_hash}",
                "evidence_hash": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            })
    return jobs, events


def _url_job_id(url: str | None) -> str | None:
    if not url:
        return None
    m = re.search(r"jobs/view/([A-Za-z0-9]+)", url) or re.search(r"jobs/(\d+)", url)
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# 官方 API：诚实降级，不伪造

def official_api_stub(source: str) -> dict[str, Any]:
    """官方 API 首版只有 401 stub：无凭据时返回 auth_required，不发起任何网络请求。"""
    if source == "boss":
        return {"status": "rejected", "code": "unlawful_access_mode",
                "detail": "BOSS《招聘行为管理规范》9.1 禁止第三方 ATS/插件接入；可用 manual_paste"}
    return {"status": "degraded", "code": "auth_required",
            "detail": "LinkedIn Job Posting API 需 Apply Connect/RSC 凭据；首版不发起请求"}


# ---------------------------------------------------------------------------
# 本地只读桥

READ_TOOLS_LINKEDIN = ("search_jobs", "get_job_details", "get_saved_jobs", "get_job_apply_url")
WRITE_TOOLS = ("submit_easy_apply", "apply", "greet", "message", "save_job",
               "dismiss_job", "get_easy_apply_form")
LINKEDIN_MCP_TOOL = "linkedin-mcp-server"


def filter_local_tools(tool_names: list[str]) -> dict[str, Any]:
    """只保留读工具；发现写工具返回 write_tools_blocked 信号。"""
    read = [t for t in tool_names if t in READ_TOOLS_LINKEDIN]
    wrote = [t for t in tool_names if t in WRITE_TOOLS]
    return {
        "read_tools": read,
        "blocked_tools": wrote,
        "write_tools_blocked": len(wrote) > 0,
    }


def linkedin_local_mcp(endpoint: str, token_file: str, timeout: float = 2.0) -> dict[str, Any]:
    """只连 loopback HTTP 端点 + Bearer token 文件（权限 600）；不跑 stdio、不装工具。"""
    if not endpoint.startswith("http://127.0.0.1") and not endpoint.startswith("http://localhost"):
        return {"status": "rejected", "code": "endpoint_not_loopback"}
    if not os.path.exists(token_file) or (os.stat(token_file).st_mode & 0o077):
        return {"status": "rejected", "code": "token_file_invalid"}
    try:
        token = Path(token_file).read_text(encoding="utf-8").strip()
    except OSError:
        return {"status": "rejected", "code": "token_file_unreadable"}
    req = urllib.request.Request(endpoint, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        return {"status": "degraded", "code": "local_tool_unreachable", "detail": str(e)}
    tools = payload.get("tools", payload)
    if isinstance(tools, list):
        filter_result = filter_local_tools(tools)
        return {
            "status": "ok",
            "tools": filter_result["read_tools"],
            "write_tools_blocked": filter_result["write_tools_blocked"],
            "blocked_tools": filter_result["blocked_tools"],
            "data": payload.get("data", []),
        }
    return {"status": "ok", "tools": tools, "data": payload.get("data", [])}


def _linkedin_mcp_job(row: dict[str, Any], source_tool_version: str, captured_at: str) -> dict[str, Any]:
    """把本地 MCP 只读结果映射为带 local_mcp 溯源的 JobPosting 载荷。"""
    company = row.get("company") or row.get("company_name")
    description = row.get("description") or ""
    url = row.get("url") or None
    raw = json.dumps(row, ensure_ascii=False, sort_keys=True)
    raw_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return _blank(
        source="linkedin", capture_mode="local_mcp", captured_at=captured_at,
        job_id=raw_hash, title=row.get("title"), company_display_name=company,
        company_anchor=resolve_company_anchor(company, description),
        location=row.get("location") or row.get("city"),
        salary_text=row.get("salary_text") or row.get("salary"),
        url=url, source_job_id=_url_job_id(url) or row.get("job_id") or row.get("id"),
        description=description or None, posted_at=row.get("posted_at"),
        source_tool=LINKEDIN_MCP_TOOL, source_tool_version=source_tool_version,
        raw_hash=raw_hash,
    )


def linkedin_local_mcp_jobs(endpoint: str, token_file: str, source_tool_version: str,
                            timeout: float = 2.0) -> dict[str, Any]:
    """只经一次 GET 取用户自跑 MCP 的只读结果；写工具被过滤且不调用。"""
    if not source_tool_version:
        return {"status": "rejected", "code": "invalid_payload",
                "detail": "missing source_tool_version"}
    res = linkedin_local_mcp(endpoint, token_file, timeout=timeout)
    if res["status"] != "ok":
        return res
    if res.get("write_tools_blocked") or res.get("blocked_tools"):
        return {"status": "degraded", "code": "write_tools_blocked",
                "detail": f"filtered write tools: {', '.join(res['blocked_tools'])}"}
    captured_at = datetime.now(timezone.utc).isoformat()
    return {"status": "ok", "tools": res["tools"],
            "jobs": [_linkedin_mcp_job(row, source_tool_version, captured_at)
                     for row in res.get("data", [])]}


def import_boss_cli_envelope(json_text: str) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """解析 boss-agent-cli 七键 JSON 信封；只接受 search/detail 只读输出。"""
    try:
        env = json.loads(json_text)
    except (json.JSONDecodeError, ValueError):
        return [], {"status": "rejected", "code": "schema_unsupported", "detail": "not a JSON envelope"}
    if not isinstance(env, dict) or set(env.keys()) < {"ok", "schema_version", "command", "data",
                                                      "pagination", "error", "hints"}:
        return [], {"status": "rejected", "code": "schema_unsupported",
                    "detail": "missing seven-key envelope fields"}
    if env.get("ok") is False:
        return [], {"status": "rejected", "code": env.get("error") or "envelope_error",
                    "detail": env.get("hints") or ""}
    if env.get("command") not in ("search", "detail"):
        return [], {"status": "rejected", "code": "read_only_required",
                    "detail": "only search/detail read output is accepted"}
    return env.get("data") or [], None


def boss_local_cli_rows(data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把信封 data 的只读结果映射为岗位载荷。"""
    out: list[dict[str, Any]] = []
    for row in data or []:
        title = row.get("title") or row.get("job_name")
        company = row.get("company") or row.get("company_name")
        raw = json.dumps(row, ensure_ascii=False, sort_keys=True)
        out.append(_blank(
            source="boss", capture_mode="local_cli",
            captured_at=datetime.now(timezone.utc).isoformat(),
            title=title, company_display_name=company,
            company_anchor=resolve_company_anchor(company),
            location=row.get("city") or row.get("location"),
            salary_text=row.get("salary") or row.get("salary_text"),
            source_job_id=row.get("job_id") or row.get("encryptJobId"),
            raw_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        ))
    return out


# ---------------------------------------------------------------------------
# PII 与拒绝

PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def redact(text: str | None) -> str | None:
    """展示层脱敏手机号/邮箱。"""
    if not text:
        return text
    return EMAIL_RE.sub("[email]", PHONE_RE.sub("[phone]", text))


def reject_resume_upload(filename: str | None) -> dict[str, Any] | None:
    """简历 PDF/DOCX 直接拒绝；岗位/CSV 才允许。"""
    name = (filename or "").lower()
    if name.endswith((".pdf", ".doc", ".docx")):
        return {"status": "rejected", "code": "resume_parsing_not_supported",
                "detail": "本 change 不做简历解析/匹配"}
    return None


def reject_unlawful(mode: str | None) -> dict[str, Any] | None:
    """要求系统代登录/代爬 → unlawful_access_mode；要求代跑本地工具 → user_operated_only。"""
    if mode in ("scrape", "login", "browser", "batch"):
        return {"status": "rejected", "code": "unlawful_access_mode",
                "detail": "系统不做登录/抓取/批量；可用 manual_paste"}
    if mode in ("run_local_tool", "system_run_cli"):
        return {"status": "rejected", "code": "user_operated_only",
                "detail": "本地工具只能由用户在本机运行；系统只导入结果"}
    return None