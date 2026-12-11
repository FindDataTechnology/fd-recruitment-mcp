"""career-wave1-compat-entry 判据物（openspec: career-wave1-compat-entry）。

- 1.1 manual_paste 抽取器正例：真实 BOSS 岗位页版式 → JobPosting 核心 5 字段非空，
      且 company_anchor 必须 unresolved（页面只有品牌名）。
- 1.2 反例：广告/引流文本 → 结构化错误（code + 提示），不产假岗位。
- 1.3 us-h-seeker-choose-path：资源 → 路径建议三态（compat / commitment / both）。

判据来源：career.yaml us-a-fetch-truth / us-h-seeker-choose-path 的 acceptance，
以及本 change tasks.md 1.1–1.3。
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import compat_entry as C
from fd_recruitment_mcp import models as M
from fd_recruitment_mcp import paths as P

FIXTURES = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp" / "fixtures"
CORE_FIELDS = ("title", "company_display_name", "location", "salary_text", "description")

AD_TEXT = """【限时福利】0 基础转行数据分析，3 天体验课免费领！
扫码加微信，回复「转型」领取资料包，名额有限。
课程结束推荐就业，保offer，不满意全额退款。
"""

# BOSS 详情页的另一种常见版式：职位名 / 薪资 / 「城市·区 | 经验 | 学历」压一行 / 公司 / 正文。
COMPACT_PAGE = """Java 开发工程师
25-40K
北京·朝阳区 | 5-10年 | 本科
星河数据
岗位职责：
1. 负责交易链路的服务端研发；
2. 参与容量规划与稳定性建设。
"""


def _read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_manual_paste_real_boss_page_extracts_five_fields():
    """1.1 正例：真实 BOSS 岗位页文本 → 核心 5 字段非空 + 锚 unresolved。"""
    res = C.extract_manual_paste(_read_fixture("boss_job_page_paste.txt"))
    assert res["status"] == "ok", res
    job = res["job"]

    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
        assert str(job[field]).strip(), f"{field} 不能是空白串"

    assert job["company_anchor"] == "unresolved", "只有品牌名时不得推定法律主体"
    assert job["source"] == "boss"
    assert job["capture_mode"] == "manual_paste"
    assert job["raw_hash"], "raw_hash 必填"
    assert job["job_id"] == job["raw_hash"], "manual_paste 无真 id 时由 raw_hash 派生"
    # 薪资原文保留，不估算金额（单位 K/元/天 各异，推错比空更坏）
    assert job["salary_min"] is None and job["salary_max"] is None
    # 能构造出合法 JobPosting
    M.JobPosting(**job)


def test_manual_paste_compact_meta_line_extracts_five_fields():
    """1.1 正例补充：元信息压成一行的版式也能取全 5 字段（防止只对单一样例过拟合）。"""
    res = C.extract_manual_paste(COMPACT_PAGE)
    assert res["status"] == "ok", res
    job = res["job"]
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    assert job["location"] == "北京·朝阳区"
    assert job["company_anchor"] == "unresolved"
    M.JobPosting(**job)


def test_company_meta_line_after_brand_does_not_hijack_company():
    """1.1 真实版式：品牌名无「科技/有限」等词时，紧随其后的「行业 · 融资 · 规模」行
    不得被当成公司名，也不得漏进职位描述。"""
    text = """资深后端工程师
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
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["company_display_name"] == "云帆", "公司信息行不得冒充公司名"
    assert job["company_anchor"] == "unresolved"
    assert job["description"].startswith("职位描述"), "公司信息行不得漏进正文"
    assert "不需要融资" not in job["description"]
    M.JobPosting(**job)


def test_description_bullet_never_becomes_company():
    """1.1 宁缺不假：粘贴里没有独立公司行时，正文条目不得被当成公司名。"""
    text = """资深后端工程师
30-60K
上海·浦东新区
5-10年
本科
1. 负责数据平台服务端研发
任职要求
1. 熟悉 Go 或 Java。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["company_display_name"] is None, "正文条目不是公司名，宁缺不假"


@pytest.mark.parametrize("salary", ["15K-25K", "20-35万/年"])
def test_salary_alternate_formats_kept_verbatim(salary):
    """1.1 补充：同一薪资语义的常见写法要认得出，且只留原文（不折算金额）。"""
    text = f"""资深后端工程师
{salary}
上海·浦东新区
5-10年
本科
云帆科技
职位描述
1. 负责服务端研发。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["salary_text"] == salary
    assert job["salary_min"] is None and job["salary_max"] is None


def test_salary_negotiable_is_null_not_estimated():
    """1.1 归一化裁决：薪资「面议」= 未知 → salary_text 也置 null，不写 0、不估算。

    判据源：proposal.md「归一化最小集」——salary_text（"面议"→null，不写 0、不估算）。
    只置 salary_min/max 为 null 而把「面议」留在 salary_text，等于把未知伪装成已知。
    """
    text = """资深后端工程师
面议
上海·浦东新区
5-10年
本科
云帆科技
职位描述
1. 负责服务端研发。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["salary_text"] is None, "面议是未知，不得把「面议」当薪资文本保留"
    assert job["salary_min"] is None and job["salary_max"] is None
    for field in ("title", "company_display_name", "location", "description"):
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    M.JobPosting(**job)


def test_ad_text_rejected_with_code_and_no_fake_job():
    """1.2 反例：广告文本 → 结构化错误（code + 提示），不产假岗位。"""
    res = C.extract_manual_paste(AD_TEXT)
    assert res["status"] == "rejected", res
    assert res["code"] == "not_a_job_posting"
    assert res.get("hint"), "拒绝必须带可执行提示"
    assert "job" not in res, "拒绝时不得产出岗位载荷"
    assert not res.get("title"), "拒绝时不得留下可被当成岗位的标题"


def test_legit_jd_with_marketing_words_not_rejected():
    """1.2 反向保护：含「课程/免费」等常用词但结构完整的真 JD，不得被误判为广告。"""
    job_text = """课程产品经理
18-25K
上海·徐汇区
3-5年
本科
知行教育科技
职位描述
1. 负责课程产品的需求设计与迭代；
2. 提供免费试用名额给种子用户，收集反馈。
"""
    res = C.extract_manual_paste(job_text)
    assert res["status"] == "ok", res
    assert res["job"]["title"] == "课程产品经理"
    assert res["job"]["company_anchor"] == "unresolved"


def test_plain_text_without_job_structure_rejected():
    """1.2 反例补充：无岗位结构的闲聊文本同样拒绝，不硬凑 5 字段。"""
    res = C.extract_manual_paste("你好，请问这个岗位还招人吗？我下周可以到岗。")
    assert res["status"] == "rejected", res
    assert res["code"] == "not_a_job_posting"
    assert "job" not in res


def test_path_compat_when_account_only():
    """1.3 三态之一（acc-h-path-1）：只有平台账号 → 兼容通道，并告知可升级。"""
    res = P.suggest_path(has_platform_account=True, has_demonstrable_skills=False)
    assert res["path"] == "compat"
    assert "升级" in res["reason"], "acc-h-path-1 要求同时告知有成果后可升级"


def test_path_commitment_when_skills_only():
    """1.3 三态之二：无可验证成果但有账号之外的交付能力 → 竞契（自建）通道。"""
    res = P.suggest_path(has_platform_account=False, has_demonstrable_skills=True)
    assert res["path"] == "commitment"
    assert res["reason"].strip()


def test_path_both_when_both():
    """1.3 三态之三（acc-h-path-2）：两者都有 → 两条路都给，由求职者选。"""
    res = P.suggest_path(has_platform_account=True, has_demonstrable_skills=True)
    assert res["path"] == "both"
    assert "两条" in res["reason"] or "兼容" in res["reason"]


def test_path_none_still_returns_closed_value():
    """1.3 边界：两个资源都没有 → 仍落在闭集内，理由写清缺什么。"""
    res = P.suggest_path(has_platform_account=False, has_demonstrable_skills=False)
    assert res["path"] in P.PATHS
    assert "账号" in res["reason"]


def test_path_rejects_non_bool():
    """1.3 防御：输入必须是 bool，避免字符串 "false" 被当成真值。"""
    with pytest.raises(ValueError):
        P.suggest_path(has_platform_account="false", has_demonstrable_skills=False)


# ── 验证记录（实施岗回合 · 2026-12-12 · 纯注释，不含断言）──────────────────
# card: bl-career-wave1-compat-entry--1.1  kind=implement  gate=compat-tests-green
# 基线: b1cd3d21e993872a20f4e6826d2fc68276251966  branch=integrate/recruitment-boss
# 复跑: python3 -m pytest tests/test_career_compat_entry.py -q  → 15 passed
# 红绿对照（三次注入后各自回退，回退后 git diff 为空）：
#   去掉「面议→null」→ 仅 test_salary_negotiable_is_null_not_estimated 红（1 failed / 14 passed）
#   company_anchor 强行 legal_entity → 5 failed；广告拒绝永远放行 → 2 failed
# 本条只记证据，不参与任何用例；删除它不影响红绿。
