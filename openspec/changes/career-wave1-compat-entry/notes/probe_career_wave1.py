"""acceptance 探针 — career-wave1-compat-entry（verifier 岗，独立于仓内 pytest）。

不是单测复跑：直接调真实函数走真实路径，把函数的真实返回原样打印出来，供人工对拍。

    python3 openspec/changes/career-wave1-compat-entry/notes/probe_career_wave1.py

退出码：0 全部判点 PASS；1 有判点 FAIL。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from fd_recruitment_mcp import compat_entry as C  # noqa: E402
from fd_recruitment_mcp import models as M  # noqa: E402
from fd_recruitment_mcp import paths as P  # noqa: E402

FIXTURES = ROOT / "fd_recruitment_mcp" / "fixtures"
CORE = ("title", "company_display_name", "location", "salary_text", "description")
results: list[tuple[str, bool, str]] = []


def judge(acc: str, ok: bool, detail: str) -> None:
    results.append((acc, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {acc} — {detail}")


def pub(res: dict) -> dict:
    """只打印判点相关字段，避免整份 raw_text 淹没输出。"""
    job = res.get("job") or {}
    return {
        "status": res.get("status"),
        "code": res.get("code"),
        "hint": (res.get("hint") or "")[:40] or None,
        "keys": sorted(res.keys()),
        "job": {k: job.get(k) for k in (*CORE, "company_anchor", "source",
                                        "capture_mode", "job_id", "raw_hash",
                                        "salary_min", "salary_max")} if job else None,
    }


# ── acc-a-fetch-1：真实岗位页文本 → 5 字段非空 + 锚 unresolved ──────────────
raw = (FIXTURES / "boss_job_page_paste.txt").read_text(encoding="utf-8")
res1 = C.extract_manual_paste(raw)
job1 = res1.get("job") or {}
missing = [f for f in CORE if not (job1.get(f) or "").strip()]
print("\n--- acc-a-fetch-1 真实返回 ---")
print(json.dumps(pub(res1), ensure_ascii=False, indent=2))
ok1 = (res1.get("status") == "ok" and not missing
       and job1.get("company_anchor") == "unresolved"
       and job1.get("salary_min") is None and job1.get("salary_max") is None)
M.JobPosting(**job1)  # 能构造出合法 JobPosting 才算真过
judge("acc-a-fetch-1", ok1,
      f"status={res1.get('status')} 缺字段={missing or '无'} "
      f"anchor={job1.get('company_anchor')} salary_min/max={job1.get('salary_min')}/{job1.get('salary_max')} "
      f"JobPosting()=构造成功")

# ── acc-a-fetch-2：广告文本 → 结构化错误，不产假岗位 ────────────────────────
AD = """【限时福利】0 基础转行数据分析，3 天体验课免费领！
扫码加微信，回复「转型」领取资料包，名额有限。
课程结束推荐就业，保offer，不满意全额退款。
"""
res2 = C.extract_manual_paste(AD)
print("\n--- acc-a-fetch-2 真实返回 ---")
print(json.dumps(pub(res2), ensure_ascii=False, indent=2))
ok2 = (res2.get("status") == "rejected" and res2.get("code") == "not_a_job_posting"
       and bool(res2.get("hint")) and "job" not in res2)
judge("acc-a-fetch-2", ok2,
      f"status={res2.get('status')} code={res2.get('code')} "
      f"hint={'有' if res2.get('hint') else '无'} 有job载荷={'是' if 'job' in res2 else '否'}")

# ── acc-h-path-1：只有平台账号 → compat，且告知可升级 ──────────────────────
p1 = P.suggest_path(has_platform_account=True, has_demonstrable_skills=False)
print("\n--- acc-h-path-1 真实返回 ---")
print(json.dumps(p1, ensure_ascii=False, indent=2))
judge("acc-h-path-1", p1.get("path") == "compat" and "升级" in p1.get("reason", ""),
      f"path={p1.get('path')} 理由含「升级」={'是' if '升级' in p1.get('reason','') else '否'}")

# ── acc-h-path-2：两者都有 → both ─────────────────────────────────────────
p2 = P.suggest_path(has_platform_account=True, has_demonstrable_skills=True)
print("\n--- acc-h-path-2 真实返回 ---")
print(json.dumps(p2, ensure_ascii=False, indent=2))
judge("acc-h-path-2", p2.get("path") == "both", f"path={p2.get('path')}")

# ── 闭集不变量：四态都落在 PATHS 内 ──────────────────────────────────────
grid = {}
for acc in (False, True):
    for sk in (False, True):
        grid[f"account={acc},skills={sk}"] = P.suggest_path(acc, sk)["path"]
print("\n--- 闭集网格 ---")
print(json.dumps(grid, ensure_ascii=False, indent=2))
judge("closed-set", all(v in P.PATHS for v in grid.values()),
      f"取值={sorted(set(grid.values()))} 闭集={list(P.PATHS)}")

print("\n=== SUMMARY ===")
print(json.dumps([{"acc": a, "pass": ok} for a, ok, _ in results], ensure_ascii=False))
sys.exit(0 if all(ok for _, ok, _ in results) else 1)
