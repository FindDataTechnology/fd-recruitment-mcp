#!/usr/bin/env python3
"""验收探针：career-compat-paste-fixes（tide 验证岗，仅证据，不属于 feature 代码）。

对 `specs/career-manual-paste-extraction/spec.md` 的 10 条 Scenario 逐条打真实判点，
并复跑上一轮 reviewer 报出的 M1/M2/M3 最小复现。全部直接调用真实函数
`fd_recruitment_mcp.compat_entry.extract_manual_paste`，不做 mock。

复跑：
  cd /Users/chengsishi/finddata/fd-recruitment-mcp
  /opt/homebrew/bin/python3 openspec/changes/career-compat-paste-fixes/notes/probe_career_compat_paste_fixes.py

退出码：0 = 全部符合 spec；1 = 至少一条不符合（会逐条打印 RED）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from fd_recruitment_mcp import compat_entry as C  # noqa: E402
from fd_recruitment_mcp import models as M  # noqa: E402

FIXTURES = ROOT / "fd_recruitment_mcp" / "fixtures"
CORE = ("title", "company_display_name", "location", "salary_text", "description")
results: list[tuple[str, bool, str]] = []


def run(text: str) -> dict:
    return C.extract_manual_paste(text)


def case(sid: str, text: str, checks: list[tuple[str, callable]]) -> None:
    res = run(text)
    job = res.get("job") or {}
    ok = True
    detail = []
    for label, fn in checks:
        try:
            passed = bool(fn(res, job))
        except Exception as e:  # 断言里读 None 字段等
            passed = False
            detail.append(f"{label}=EXC({type(e).__name__}: {e})")
        else:
            detail.append(f"{label}={'ok' if passed else 'RED'}")
        ok = ok and passed
    snap = {k: job.get(k) for k in ("title", "company_display_name", "location", "salary_text")}
    snap["description_head"] = (job.get("description") or "")[:24]
    results.append((sid, ok, f"status={res.get('status')!r} actual={snap} " + " ".join(detail)))


def five_non_empty(res, job) -> bool:
    return all(job.get(f) and str(job[f]).strip() for f in CORE)


def eq(field, expected):
    # 顶层信封字段（status/code/hint）优先，其余看 job 载荷
    return lambda res, job: (res[field] if field in res else job.get(field)) == expected


def no_job(res, job) -> bool:
    return "job" not in res


# ── R1 元信息分隔符 ────────────────────────────────────────────────────────
SPACE_PAGE = """资深后端工程师
20-35K 深圳·南山区 3-5年 本科
云帆科技
职位描述
1. 负责服务端研发。
"""
TAB_PAGE = SPACE_PAGE.replace(" ", "\t", 1)
PIPE_PAGE = """Java 开发工程师
25-40K
北京·朝阳区 | 5-10年 | 本科
星河数据
岗位职责：
1. 负责交易链路的服务端研发；
2. 参与容量规划与稳定性建设。
"""

case("R1-S1 空格连接元信息行", SPACE_PAGE, [
    ("status=ok", lambda r, j: r.get("status") == "ok"),
    ('salary_text=="20-35K"', eq("salary_text", "20-35K")),
    ('location=="深圳·南山区"', eq("location", "深圳·南山区")),
])
case("R1-S2 制表符连接元信息行", TAB_PAGE, [
    ("status=ok", lambda r, j: r.get("status") == "ok"),
    ('salary_text=="20-35K"', eq("salary_text", "20-35K")),
    ('location=="深圳·南山区"', eq("location", "深圳·南山区")),
])
case("R1-S3 竖线形态不回归", PIPE_PAGE, [
    ("status=ok", lambda r, j: r.get("status") == "ok"),
    ("5字段非空", five_non_empty),
    ('location=="北京·朝阳区"', eq("location", "北京·朝阳区")),
])

# ── R2 只写城市 ───────────────────────────────────────────────────────────
CITY_ONLY = """数据分析师
15-25K
北京
1-3年
本科
星火数据
岗位职责
1. 负责业务数据分析。
"""
COMPANY_META = """资深后端工程师
30-60K·15薪
上海·浦东新区
5-10年
本科
云帆
互联网 · 不需要融资 · 100-499人
职位描述
1. 负责推荐系统服务端研发；
2. 支撑高并发在线服务。
"""

case("R2-S1 无区县时地点只写城市", CITY_ONLY, [
    ("status=ok", lambda r, j: r.get("status") == "ok"),
    ('location=="北京"', eq("location", "北京")),
    ("5字段非空", five_non_empty),
    ("JobPosting 可构造", lambda r, j: bool(M.JobPosting(**j))),
])
case("R2-S2 公司信息行不得被当成城市", COMPANY_META, [
    ("status=ok", lambda r, j: r.get("status") == "ok"),
    ('location=="上海·浦东新区"', eq("location", "上海·浦东新区")),
    ("公司信息行三个词都不在 location", lambda r, j: j.get("location") not in ("互联网", "不需要融资", "100-499人")),
    ("公司信息行不在 description", lambda r, j: "不需要融资" not in (j.get("description") or "")),
])

# ── R3 兜底不得造地点 ────────────────────────────────────────────────────
for tag, sid in (("经验不限", "R3-S1 「经验不限」不是城市"),
                 ("实习", "R3-S2 「实习」不是城市"),
                 ("大专", "R3-S3 学历标签不是城市")):
    t = f"""数据分析师
15-25K
{tag}
星火数据
岗位职责
1. 负责业务数据分析。
"""
    case(sid, t, [
        ("status=ok", lambda r, j: r.get("status") == "ok"),
        ("location is None", lambda r, j: j.get("location") is None),
    ])

# ── R4 既有契约不变 ──────────────────────────────────────────────────────
FIXTURE_TEXT = (FIXTURES / "boss_job_page_paste.txt").read_text(encoding="utf-8")
AD_TEXT = """【限时福利】0 基础转行数据分析，3 天体验课免费领！
扫码加微信，回复「转型」领取资料包，名额有限。
课程结束推荐就业，保offer，不满意全额退款。
"""
case("R4-S1 真实版式正例仍然五字段非空", FIXTURE_TEXT, [
    ("status=ok", lambda r, j: r.get("status") == "ok"),
    ("5字段非空", five_non_empty),
    ('company_anchor=="unresolved"', eq("company_anchor", "unresolved")),
    ("job_id==raw_hash", lambda r, j: j.get("job_id") == j.get("raw_hash")),
    ("salary_min/max is None", lambda r, j: j.get("salary_min") is None and j.get("salary_max") is None),
])
case("R4-S2 广告文本仍被结构化拒绝", AD_TEXT, [
    ('status=="rejected"', eq("status", "rejected")),
    ('code=="not_a_job_posting"', eq("code", "not_a_job_posting")),
    ("有 hint", lambda r, j: bool(r.get("hint"))),
    ("无 job 键", no_job),
])

# ── reviewer M1/M2/M3 最小复现（回归面） ──────────────────────────────────
HEADER_CITY = """BOSS直聘
资深后端工程师
20-35K
北京
1-3年
本科
星火数据
职位描述
1. 负责服务端研发。
"""
CITY_PLUS_ADDRESS = """资深后端工程师
20-35K
北京
1-3年
本科
星火数据
职位描述
1. 负责服务端研发。
工作地址
北京 朝阳区 望京SOHO
"""
BODY_TOKENS = """资深后端工程师
30-60K
5-10年
本科
云帆科技
职位描述
负责 南山区 商户拓展
任职要求
1. 三年以上经验。
"""
SPACED_SALARY = """资深后端工程师
20 - 35K 深圳·南山区 3-5年 本科
云帆科技
职位描述
1. 负责服务端研发。
"""
SPACED_UNIT = """资深后端工程师
20-35 万 / 年
深圳·南山区
3-5年
本科
云帆科技
职位描述
1. 负责服务端研发。
"""
CITY_SPACE_DISTRICT = """资深后端工程师
20-35K
深圳 南山区
3-5年
本科
云帆科技
职位描述
1. 负责服务端研发。
"""

case("M1/A1 站点头+只写城市 → 应取北京而非标题", HEADER_CITY, [
    ('location=="北京"', eq("location", "北京")),
    ("location != title", lambda r, j: j.get("location") != j.get("title")),
])
case("M1/A2 城市在上+正文有工作地址 → 应取北京", CITY_PLUS_ADDRESS, [
    ('location=="北京"', eq("location", "北京")),
])
case("M1/C1 正文切词 → location 不得取正文 token", BODY_TOKENS, [
    ("location is None", lambda r, j: j.get("location") is None),
])
case("M2/B1 `20 - 35K` 应保留原文", SPACED_SALARY, [
    ('salary_text=="20 - 35K 原文"', eq("salary_text", "20 - 35K")),
])
case("M2/B2 `20-35 万 / 年` 应保留原文", SPACED_UNIT, [
    ('salary_text=="20-35 万 / 年"', eq("salary_text", "20-35 万 / 年")),
])
case("S3 城市与区用空格 → 不得只留区", CITY_SPACE_DISTRICT, [
    ('location in ("深圳·南山区","深圳")', lambda r, j: j.get("location") in ("深圳·南山区", "深圳")),
])

# ── 汇总 ─────────────────────────────────────────────────────────────────
print("=" * 78)
failed = 0
for sid, ok, detail in results:
    print(f"{'PASS' if ok else 'FAIL'} | {sid}\n       {detail}")
    failed += 0 if ok else 1
print("=" * 78)
print(f"total={len(results)} pass={len(results) - failed} fail={failed}")
sys.exit(0 if failed == 0 else 1)
