"""acceptance 实页探针 — career-wave1-compat-entry（verifier 岗）。

用 ego-browser 复用本机真实登录态，从 BOSS 直聘真实岗位详情页抓 innerText
（整页 + #main 正文区两种复制形态），落盘到 notes/evidence-20261212/，
再把这份**未经任何手工整理**的真实文本喂给 extract_manual_paste，对拍：

  A. title 必须是岗位名（判据：含页面对应的岗位名 token）
  B. location 要么 None，要么是真实城市（不得是按钮/导航/专区文案）
  C. company_display_name 不得是小节标题或导航词（公司信息 / 公司基本信息 / 公司 / 首页）
  D. description 不得以导航条目开头

    python3 openspec/changes/career-wave1-compat-entry/notes/probe_live_page.py

退出码：0 全 PASS；1 有 FAIL。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from fd_recruitment_mcp import compat_entry as C  # noqa: E402

EV = ROOT / "openspec/changes/career-wave1-compat-entry/notes/evidence-20261212"

# 期望值来自各页 <title>（「<岗位名>招聘」_<公司>招聘-BOSS直聘）
CASES = [
    ("job1", "后端工程师（Java/区块链）", "一能充电", "深圳"),
    ("job2", "高级后端工程师", None, None),
    ("job3", "高级后端工程师", None, None),
    ("job4", "高级Java后端工程师（商城交易）", "深圳泓森绿色科技", "深圳"),
]

BAD_COMPANY = {"公司信息", "公司基本信息", "公司介绍", "公司简介", "公司详情",
               "公司", "首页", "职位", "校园", "海归", "APP", "海外", "无障碍专区", "搜索"}
BAD_LOCATION = {"完善在线简历", "立即沟通", "感兴趣", "查看全部职位", "举报", "招聘中",
                "职位描述", "无障碍专区", "首页", "搜索", "简历"}
CITY_RE = re.compile(r"(深圳|北京|上海|广州|杭州|成都|武汉|南京|西安|苏州|长沙|郑州|重庆|天津|厦门|合肥|青岛|珠海|东莞|佛山|宁波|无锡|济南|福州|大连|沈阳|昆明|南昌|贵阳|石家庄|太原|哈尔滨|长春|南宁|海口|兰州|乌鲁木齐|呼和浩特|银川|西宁|拉萨|香港|澳门|台北)")

rows = []
fails = 0


def one(tag: str, kind: str, expect_title: str, expect_company, expect_city) -> dict:
    global fails
    path = EV / f"{tag}_{kind}.txt"
    if not path.exists():
        return {"file": path.name, "status": "MISSING_FILE"}
    raw = path.read_text(encoding="utf-8")
    res = C.extract_manual_paste(raw)
    job = res.get("job") or {}
    title = job.get("title") or ""
    comp = job.get("company_display_name")
    loc = job.get("location")
    desc = job.get("description") or ""

    problems = []
    if res.get("status") != "ok":
        problems.append(f"status={res.get('status')} code={res.get('code')}")
    # A. title 必须是岗位名
    if expect_title and expect_title.replace(" ", "") not in title.replace(" ", ""):
        problems.append(f"A:title={title!r} 期望含 {expect_title!r}")
    # B. location 只能是 None 或真实城市
    if loc is not None and loc not in BAD_LOCATION and not CITY_RE.search(loc):
        problems.append(f"B:location={loc!r} 既非城市也非空")
    if loc in BAD_LOCATION:
        problems.append(f"B:location={loc!r} 是 UI 文案")
    if expect_city and loc and expect_city not in loc:
        problems.append(f"B:location={loc!r} 期望含 {expect_city!r}")
    # C. 公司名不得是小节标题/导航词
    if comp in BAD_COMPANY:
        problems.append(f"C:company={comp!r} 是小节标题/导航词")
    if expect_company and comp != expect_company:
        problems.append(f"C:company={comp!r} 期望 {expect_company!r}")
    # D. 正文不得从导航条目起
    first = (desc.splitlines() or [""])[0].strip()
    if first in BAD_COMPANY:
        problems.append(f"D:description 以导航/标题行 {first!r} 开头")

    ok = not problems
    fails += 0 if ok else 1
    return {"file": path.name, "status": res.get("status"), "title": title,
            "company": comp, "location": loc, "desc_head": first,
            "verdict": "PASS" if ok else "FAIL", "problems": problems}


print(f"evidence dir: {EV}\n")
for tag, et, ec, ecity in CASES:
    for kind in ("full", "main"):
        rows.append(one(tag, kind, et, ec, ecity))

print(json.dumps(rows, ensure_ascii=False, indent=2))
print("\n=== SUMMARY ===")
print(json.dumps({"cases": len(rows),
                  "pass": sum(1 for r in rows if r.get("verdict") == "PASS"),
                  "fail": sum(1 for r in rows if r.get("verdict") == "FAIL")},
                 ensure_ascii=False))
sys.exit(0 if fails == 0 else 1)
