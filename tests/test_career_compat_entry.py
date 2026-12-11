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


def test_company_block_below_description_does_not_hijack_company():
    """1.1 真实版式：BOSS 桌面页把「公司信息」块放在职位描述下方。

    「公司信息」是小节标题不是公司名；公司块在正文下方时，职位描述也不得被它顶掉。
    """
    text = """高级后端工程师
20-40K·14薪
深圳·南山区
3-5年
本科
职位描述
岗位职责：
1. 负责招聘数据平台服务端研发；
2. 支撑高并发检索服务。
公司信息
云帆科技有限公司
互联网
不需要融资
100-499人
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["company_display_name"] == "云帆科技有限公司", "「公司信息」是标题，不是公司名"
    assert job["company_anchor"] == "legal_name", "拿到法律全称后锚应可核，不再 unresolved"
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    assert job["description"].startswith("职位描述"), "正文不得被公司块顶掉"
    assert "公司信息" not in job["description"]
    assert "不需要融资" not in job["description"]
    M.JobPosting(**job)


def test_description_stops_before_company_block():
    """1.1 真实版式：品牌名在正文上方、法律全称在公司块里 → 正文到块标题为止。"""
    text = """高级后端工程师
20-40K
深圳·南山区
3-5年
本科
云帆科技
职位描述
1. 负责服务端研发。
公司信息
云帆科技有限公司
互联网
不需要融资
100-499人
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["company_display_name"] == "云帆科技有限公司", "公司块里的法律全称优先（锚可核）"
    assert job["company_anchor"] == "legal_name"
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    assert job["description"].startswith("职位描述"), "品牌名/元信息不属于职位描述"
    assert "公司信息" not in job["description"]
    assert "100-499人" not in job["description"], "公司块不得漏进职位描述"
    M.JobPosting(**job)


def test_company_block_brand_only_stays_unresolved():
    """1.1 宁缺不假：公司块里只有品牌（无法律后缀）→ 取品牌名，锚仍 unresolved。"""
    text = """高级后端工程师
20-40K
深圳·南山区
3-5年
本科
职位描述
1. 负责服务端研发。
公司信息
星火数据
互联网
不需要融资
100-499人
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["company_display_name"] == "星火数据"
    assert job["company_anchor"] == "unresolved", "品牌名不得推定法律主体"
    assert "不需要融资" not in job["description"]
    M.JobPosting(**job)


def test_company_block_industry_word_never_becomes_company():
    """1.1 宁缺不假：公司块里没有公司名时，行业词（「互联网」）不得冒充公司。"""
    text = """高级后端工程师
20-40K
深圳·南山区
3-5年
本科
职位描述
1. 负责服务端研发。
公司信息
互联网
不需要融资
100-499人
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["company_display_name"] is None, "行业词不是公司名，宁缺不假"


def test_description_never_opens_with_meta_rows():
    """1.1 宁缺不假：没有独立公司行时，薪资/地点/经验/学历行不得冒充职位描述开头。"""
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
    job = res["job"]
    assert job["description"].startswith("1. 负责数据平台服务端研发"), job["description"]
    assert "30-60K" not in job["description"]
    assert "5-10年" not in job["description"]


def test_location_fallback_never_picks_section_heading():
    """1.1 宁缺不假：正文小节标题（「职位描述」）不得被当成地点。"""
    text = """数据分析师
15-25K
职位描述
星火数据
岗位职责
1. 负责业务数据分析。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["location"] is None, "小节标题不是地点"


@pytest.mark.parametrize("meta_line", [
    "20-35K 深圳·南山区 3-5年 本科",
    "20-35K\t深圳·南山区\t3-5年\t本科",
])
def test_whitespace_joined_meta_line_extracts_fields(meta_line):
    """1.1 真实复制形态：元信息行用空格/制表符连接（而非竖线）时不得丢字段。"""
    text = f"""资深后端工程师
{meta_line}
云帆科技
职位描述
1. 负责服务端研发。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["salary_text"] == "20-35K"
    assert job["location"] == "深圳·南山区"
    M.JobPosting(**job)


def test_city_only_location_not_dropped():
    """1.1 真实形态：BOSS 上无区时地点只显示城市（「北京」），不得当不存在丢掉。"""
    text = """数据分析师
15-25K
北京
1-3年
本科
星火数据
岗位职责
1. 负责业务数据分析。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["location"] == "北京"
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    M.JobPosting(**job)


@pytest.mark.parametrize("tag", ["经验不限", "大专", "实习"])
def test_location_fallback_never_invents_a_location(tag):
    """1.1 宁缺不假：文本里没有城市时，标签行不得被当成地点。"""
    text = f"""数据分析师
15-25K
{tag}
星火数据
岗位职责
1. 负责业务数据分析。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["location"] is None, f"{tag!r} 不是地点"


@pytest.mark.parametrize("tag", [
    "不限", "应届", "应届生", "在校/应届", "在校生", "全职", "兼职", "3年以内",
])
def test_experience_forms_never_become_location(tag):
    """1.2 _EXPERIENCE_RE 新形态：无城市时不得冒充地点；有城市时标签也不得吃掉地点位。"""
    without_city = f"""数据分析师
15-25K
{tag}
星火数据
岗位职责
1. 负责业务数据分析。
"""
    res = C.extract_manual_paste(without_city)
    assert res["status"] == "ok", res
    assert res["job"]["location"] is None, f"{tag!r} 不是地点，宁缺不假"

    with_city = f"""数据分析师
15-25K
北京
{tag}
星火数据
岗位职责
1. 负责业务数据分析。
"""
    res = C.extract_manual_paste(with_city)
    assert res["status"] == "ok", res
    assert res["job"]["location"] == "北京", f"{tag!r} 不得顶掉真实地点"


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
# 基线: 7d1d4d4e8f5360aa96ca5286408adb1404860f27  branch=integrate/recruitment-boss
# 复跑: python3 -m pytest tests/test_career_compat_entry.py -q  → 21 passed
#       + tests/test_sources.py → 47 passed（操作岗判据）
# 红绿对照（各自注入后回退，回退后 git diff 为空）：
#   company_display_name 恒 None → 4 failed
#   「面议→null」→ 仅 test_salary_negotiable_is_null_not_estimated 红
# 本条只记证据，不参与任何用例；删除它不影响红绿。

# ── 验证记录（career-compat-paste-fixes 实施岗回合 · 2026-12-12 · 纯注释）────
# card: bl-career-compat-paste-fixes  kind=implement  gate=compat-tests-green
# 基线: 7d1d4d4e8f5360aa96ca5286408adb1404860f27  branch=integrate/recruitment-boss
# 复跑: python3 -m pytest tests/test_career_compat_entry.py -q  → 29 passed
#       python3 -m pytest tests/test_career_compat_entry.py tests/test_sources.py -q → 55 passed
# 红绿矩阵（在 /tmp 副本里逐处回退补丁，主线文件未动；恢复后 29 passed）：
#   单回退 _EXPERIENCE_RE    → 7 failed（新形态守护 5 + 旧兜底守护 2）
#   单回退 _segments 分隔符   → 2 failed（空格 / 制表符两参数）
#   单回退 _pick_location    → 9 failed（只写城市 1 + 新形态 with_city 断言 8）
#   三处全回退               → 11 failed / 18 passed
# 更正：上一轮「回退 _pick_location → 5 failed」是把「三处全回退」的数字挂在了单处回退上；
#   21 条用例时单回退 _pick_location 实为 1 failed，三处全回退才是 5 failed。
# 本条只记证据，不参与任何用例；删除它不影响红绿。

# ── 验证记录（career-wave1-compat-entry 1.1 实施岗回合 · 2026-12-12 · 纯注释）────
# card: bl-career-wave1-compat-entry--1.1  kind=implement  gate=compat-tests-green
# 基线: 18ff1bb9  branch=integrate/recruitment-boss
# 复跑: python3 -m pytest tests/test_career_compat_entry.py -q  → 35 passed
#       python3 -m pytest tests/test_career_compat_entry.py tests/test_sources.py -q → 61 passed
# 修前红：同命令 → 6 failed / 29 passed（正是本轮新增的 6 条真实版式用例）
# 红绿矩阵（/tmp 副本逐处回退，主线文件未动；恢复后 35 passed）：
#   R1 公司块标题并入小节标题集 → 35 passed（不变量护栏，暂无独立判据：
#      公司块位置已由 _company_block_start / _first_body_heading 显式排除）
#   R2 正文从第一节标题起       → 1 failed  test_description_stops_before_company_block
#   R3 地点兜底排除小节标题     → 1 failed  test_location_fallback_never_picks_section_heading
#   R4 正文开头元信息行         → 1 failed  test_description_never_opens_with_meta_rows
#   R5 行业词不当公司名         → 1 failed  test_company_block_industry_word_never_becomes_company
#   R6 公司块下方时切断正文     → 3 failed  块下方两条 + 品牌块一条
# 本条只记证据，不参与任何用例；删除它不影响红绿。
