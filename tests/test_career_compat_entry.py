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


# ── 1.1 真实数据判据（review-2026-12-12 M1–M4 / S1 复现输入 + 实页抓取）────────
# 判据来源：openspec/changes/career-wave1-compat-entry/notes/review-2026-12-12.md 第三节
# 每条复现输入原样搬进来；实页样本来自 notes/evidence-20261212/（verifier 抓的真实
# innerText，未手工整理）。判据必须在这两份真实数据上红过、修后才绿。

_ROOT = Path(__file__).resolve().parents[1]
#: 实页证据跟着 change 目录走：归档后 change 会移到 openspec/changes/archive/，按名字兜住
_EVIDENCE_HITS = sorted((_ROOT / "openspec" / "changes").glob(
    "**/career-wave1-compat-entry/notes/evidence-20261212"))
EVIDENCE = _EVIDENCE_HITS[0] if _EVIDENCE_HITS else (
    _ROOT / "openspec" / "changes" / "career-wave1-compat-entry"
    / "notes" / "evidence-20261212")

#: 实页期望值来自各页 <title>（「<岗位名>招聘」_<公司>招聘-BOSS直聘）与页面岗位名
#: job2/job3 是猎头帖：「客户公司：某知名/大型…」是脱敏客户名，拿不到可核主体 → company 留 null；
#: 但城市明写在客户行尾部（「…通信公司深圳」），按 `_CITY_NAMES` 已知地名取（review 3.1
#: round2 S1：旧实现把 4 个真实岗位里 2 个的深圳丢了，且把 None 写成期望值自证清白）。
REAL_PAGES = {
    "job1": ("后端工程师（Java/区块链）", "一能充电", "深圳"),
    "job2": ("高级后端工程师", None, "深圳"),
    "job3": ("高级后端工程师", None, "深圳"),
    "job4": ("高级Java后端工程师（商城交易）", "深圳泓森绿色科技", "深圳"),
}
UI_WORDS = ("首页", "职位", "公司", "校园", "海归", "海外", "无障碍专区", "搜索",
            "招聘中", "完善在线简历", "立即沟通", "查看全部职位", "谷女士", "魏圣卜")


def test_site_header_does_not_shove_title_into_company():
    """M1（review A2）：站点头「BOSS直聘」在标题上方时，标题不得冒充公司名。"""
    text = """BOSS直聘
数据分析师
15-25K
深圳·南山区
1-3年
本科
星火数据
职位描述
1. 负责业务数据分析。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["title"] == "数据分析师"
    assert job["company_display_name"] == "星火数据", "标题不是公司名"
    assert job["description"].startswith("职位描述"), "真公司名不得漏进正文"
    assert "星火数据" not in job["description"]


def test_site_header_with_city_only_location_not_dropped():
    """M1（review A3）：站点头 + 地点只写城市时，标题不得占掉公司位、城市不得丢。"""
    text = """职位详情
技术总监
40-60K
北京
5-10年
本科
云帆科技
职位描述
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["title"] == "技术总监"
    assert job["company_display_name"] == "云帆科技"
    assert job["location"] == "北京"
    assert job["description"].startswith("职位描述"), "城市行不得成为正文开头"


@pytest.mark.parametrize("salary_line", ["20 - 35K", "20-35 万 / 年"])
def test_spaced_salary_kept_verbatim(salary_line):
    """M3（review B1/B2）：薪资区间内部有空格时，不得被切成下界/半截（原样保留）。"""
    text = f"""资深后端工程师
{salary_line} 深圳·南山区 3-5年 本科
云帆科技
职位描述
1. 负责服务端研发。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["salary_text"] == salary_line, "薪资只留原文，不得截断"
    assert job["location"] == "深圳·南山区"
    assert job["salary_min"] is None and job["salary_max"] is None


def test_space_separated_city_and_district_keeps_city():
    """1.1 真实复制形态：城市与区用空格分隔（「深圳 南山区」）时不得只留「南山区」。

    单存区名跨城重名（全国多个「南山区」），无法反推城市；旧探针 career-compat-paste-fixes
    的 S3 用例就是这条。
    """
    text = """资深后端工程师
20-35K
深圳 南山区
3-5年
本科
云帆科技
职位描述
1. 负责服务端研发。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["location"] == "深圳·南山区"


def test_work_address_block_does_not_steal_location():
    """M4（review A2'）：正文末尾「工作地址」段里的区不得顶掉真实城市。"""
    text = """资深后端工程师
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
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["location"] == "北京", "跨城重名的区不能单独当地点"


def test_body_token_does_not_become_location():
    """M4（review C1）：正文（空格分词）里的地名 token 不得冒充地点。"""
    text = """资深后端工程师
20-35K
北京
1-3年
本科
星火数据
职位描述
1. 负责 南山区 商户拓展
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["location"] == "北京"


def test_company_intro_sentence_never_becomes_company():
    """M2（review F）：JD 里的公司介绍句不是法律主体，正文后续小节不得被截掉。"""
    text = """高级后端工程师
20-40K
深圳·南山区
3-5年
本科
职位描述
1. 负责服务端研发。
公司介绍
我们是一家专注于企业数据服务的科技有限公司
任职要求
1. 熟悉 Go 语言。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["company_display_name"] is None, "介绍句不是公司名，宁缺不假"
    assert job["company_anchor"] == "unresolved"
    assert "任职要求" in job["description"], "公司介绍不是雇主块，正文必须继续"


def test_company_address_row_never_becomes_company():
    """M2（review G）：公司块首行是「公司地址：…」标签行时不得冒充公司名。"""
    text = """高级后端工程师
20-40K
深圳·南山区
3-5年
本科
职位描述
1. 负责服务端研发。
公司信息
公司地址：深圳市南山区科技园
不需要融资
100-499人
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["company_display_name"] is None, "地址标签行不是公司名"


def test_company_block_above_description_keeps_body():
    """S1（review D）：公司块排在正文上方时，description 不得为 None。"""
    text = """高级后端工程师
20-40K
深圳·南山区
3-5年
本科
公司信息
云帆科技有限公司
互联网
不需要融资
100-499人
职位描述
1. 负责服务端研发。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["company_display_name"] == "云帆科技有限公司"
    assert job["company_anchor"] == "legal_name"
    assert job["description"].startswith("职位描述"), "正文在块下方，不得丢"
    assert "不需要融资" not in job["description"]
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"


@pytest.mark.parametrize("tag", sorted(REAL_PAGES))
@pytest.mark.parametrize("shape", ["full", "main"])
def test_real_boss_capture_page_never_invents_fields(tag, shape):
    """1.1 真实数据：实页 innerText（整页 / 正文区两种复制形态）解析结果可核。

    这是 review 打回的核心：「真实 BOSS 岗位页文本 → 五字段」不能只在手工整理过的
    fixture 上成立。整页复制带站点导航（首页/职位/公司/校园/无障碍专区），正文区复制带
    「招聘中/感兴趣 立即沟通/完善在线简历」；UI 词不得冒充 title/company/location。
    """
    path = EVIDENCE / f"{tag}_{shape}.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    text = path.read_text(encoding="utf-8")
    expect_title, expect_company, expect_city = REAL_PAGES[tag]

    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]

    assert job["title"] == expect_title, f"标题错位：{job['title']!r}"
    assert job["company_display_name"] == expect_company, "公司名必须与页面一致（无则 null）"
    assert job["location"] == expect_city, f"地点错位：{job['location']!r}"
    for word in UI_WORDS:
        assert job["location"] != word, f"UI 词 {word!r} 冒充地点"
        assert job["company_display_name"] != word, f"UI 词 {word!r} 冒充公司名"
    assert job["description"], "正文不得为空"
    M.JobPosting(**job)


@pytest.mark.parametrize("tag", ["job1", "job4"])
@pytest.mark.parametrize("shape", ["full", "main"])
def test_real_boss_capture_five_fields_non_empty(tag, shape):
    """1.1 真实数据：有雇主名的实页必须五字段非空 + 品牌名锚 unresolved。"""
    path = EVIDENCE / f"{tag}_{shape}.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    res = C.extract_manual_paste(path.read_text(encoding="utf-8"))
    assert res["status"] == "ok", res
    job = res["job"]
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    assert job["company_anchor"] == "unresolved", "只拿到品牌名，不得推定法律主体"
    assert job["salary_min"] is None and job["salary_max"] is None
    M.JobPosting(**job)


@pytest.mark.parametrize("token", [
    "Java", "MySQL", "SpringCloud", "MongoDB",
    "微服务经验", "物联网经验", "分布式经验", "硬件协议对接经验者优先",
])
def test_skill_token_is_not_a_company_or_city(token):
    """M1'（review 3.1 round2）：技能/经验标签词必须被认成标签，不是公司名也不是城市。

    这条谓词是 M1' 的核心守卫：修前 `any(h in line for h in _COMPANY_HINTS)` 是裸子串
    匹配（`"服务" in "微服务经验"`），技能标签因此被拔成公司名；同一个词又会被地点兜底
    当成城市。谓词本身用参数化正/反例钉住（见下一条反向保护）。
    """
    assert C._is_skill_tag_line(token) is True


@pytest.mark.parametrize("token", [
    "一能充电", "深圳泓森绿色科技", "云帆科技有限公司", "星火数据",
    "后端工程师（Java/区块链）", "岗位概述",
])
def test_real_company_or_title_is_not_skill_token(token):
    """M1' 反向保护：真公司名/标题不得被技能词守卫误伤（否则宁缺不假变成宁缺全丢）。"""
    assert C._is_skill_tag_line(token) is False


def test_skill_tag_only_text_never_invents_company_or_city():
    """M1'：只有技能标签、没有公司行与地点行时，公司/地点必须显式 null，不拿标签凑数。

    修前基线：`company_display_name='微服务经验'`（`"服务"` 子串命中公司提示词）。
    两个守卫各自被回退时这条都会红：回退公司守卫 → 修前同值；回退地点守卫 → `location`
    变成 `'微服务经验'`/`'物联网经验'`（中文短词兜底把技能词当城市）。
    """
    text = """后端工程师
20-35K
微服务经验
物联网经验
职位描述
1. 负责服务端研发。
SpringCloud
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["company_display_name"] is None, "技能标签不是公司名"
    assert job["location"] is None, "技能标签不是城市"


def test_real_boss_jd_only_page_rejected_not_fake_job():
    """M1'（本 change 自己的证据文件）：只贴「职位描述」块的真实复制 → 结构化拒绝。

    修前实际输出：`title='Java'`、`company_display_name='微服务经验'`、`location='物联网经验'`
    —— 技能标签冒充公司/城市，且假字段把缺失信号压到 1 项，`missing>=3` 的拒绝通道永不触发。
    同一页带标题/薪资/公司块的 main 形态必须仍能解析（下半段是区分力对照）。
    """
    path = EVIDENCE / "job1_jd_only.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    res = C.extract_manual_paste(path.read_text(encoding="utf-8"))
    assert res["status"] == "rejected", res
    assert res["code"] == "not_a_job_posting"
    assert "job" not in res, "拒绝时不得产出假岗位"
    assert {"title", "salary", "location", "company"} <= set(res["missing_signals"])

    same_jd = C.extract_manual_paste(
        (EVIDENCE / "job1_main.txt").read_text(encoding="utf-8"))
    assert same_jd["status"] == "ok", "同一段 JD 带页头时必须能解析"
    assert same_jd["job"]["company_display_name"] == "一能充电"
    assert same_jd["job"]["location"] == "深圳"


def test_real_boss_header_only_page_never_puts_meta_into_description():
    """M2'/S2：只复制页头（标题 + 「深圳 3-5年 本科」元信息行）时正文不得等于元信息行。"""
    path = EVIDENCE / "job1_header.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    res = C.extract_manual_paste(path.read_text(encoding="utf-8"))
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["title"] == "后端工程师（Java/区块链）"
    assert job["salary_text"] == "15-18K"
    assert job["location"] == "深圳"
    assert job["company_display_name"] is None, "页头没有公司行，宁缺不假"
    assert job["description"] is None, "元信息行不是职位描述"
    assert "3-5年" not in (job["description"] or "")


@pytest.mark.parametrize("tag", ["job2", "job3"])
@pytest.mark.parametrize("shape", ["full", "main"])
def test_headhunter_client_line_city_is_taken(tag, shape):
    """S1（review 3.1 round2）：猎头帖「客户公司：…公司深圳」行尾的城市必须取到。

    修前实际输出 `location=None`，4 个真实岗位里 2 个五字段不齐；旧用例把 None 写成期望值，
    判据因此自证清白（S1 的第二半）。
    """
    path = EVIDENCE / f"{tag}_{shape}.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    res = C.extract_manual_paste(path.read_text(encoding="utf-8"))
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["location"] == "深圳", f"客户行尾的深圳被丢：{job['location']!r}"
    assert job["company_display_name"] is None, "脱敏客户名仍不推定主体"
    assert job["company_anchor"] == "unresolved"


@pytest.mark.parametrize("line", [
    "客户公司：某知名通信公司 经验不限 本科",              # 尾部没有地名 → 不猜
    "客户公司：某大型硬件公司（智能视觉领域） 5-10年 本科",  # 括号里不是城市 → 不猜
])
def test_headhunter_client_line_without_city_stays_null(line):
    """S1 反向保护：客户行尾部没有已知地名时 location 仍为 null（宁缺不假，不按字长猜）。"""
    text = f"""高级后端工程师
15-30K
{line}
职位描述
1. 负责 Android 图形系统调优。
"""
    res = C.extract_manual_paste(text)
    assert res["status"] == "ok", res
    assert res["job"]["location"] is None, f"不得从 {line!r} 猜出地点"


def test_live_recapture_same_page_fields_stable():
    """S2：本 change 证据库里的第二份实页抓取（不同 sha、同页）必须同样可核。

    这份 `verify-20261212-080607-job1-live.txt` 是 verifier 另一回合真登录态抓的整页
    innerText（页面推荐位会变，故与 `job1_full.txt` sha 不同）；它此前没有任何用例引用（S2）。
    """
    path = EVIDENCE / "verify-20261212-080607-job1-live.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    res = C.extract_manual_paste(path.read_text(encoding="utf-8"))
    assert res["status"] == "ok", res
    job = res["job"]
    assert job["title"] == "后端工程师（Java/区块链）"
    assert job["company_display_name"] == "一能充电"
    assert job["location"] == "深圳"
    assert job["salary_text"] == "15-18K"
    for field in CORE_FIELDS:
        assert job.get(field), f"{field} 必须非空，实际 {job.get(field)!r}"
    assert job["company_anchor"] == "unresolved"
    M.JobPosting(**job)


#: 证据库全量清单（S2 的判据本体）：每个 `.txt` 都必须被某条用例消费，
#: 否则「12 份真页证据每条有用例」只靠口头承诺，新证据加进来也没人发现没用例。
EVIDENCE_CONSUMED = (
    {f"{tag}_{shape}.txt" for tag in REAL_PAGES for shape in ("full", "main")}
    | {
        "job1_header.txt",                              # M2'/S2：页头复制形态
        "job1_jd_only.txt",                             # M1'：JD-only 复制形态
        "verify-20261212-080607-job1-live.txt",          # S2：第二份实页抓取
    }
)
#: 抓取时重复落盘的别名（同 sha256，内容由正身文件消费，不另立期望值）
EVIDENCE_ALIASES = {
    "boss_job_detail_live.txt": "job1_full.txt",
    "boss_job_detail_main.txt": "job1_main.txt",
}


def test_every_evidence_file_is_consumed_by_a_case():
    """S2：证据目录里不允许存在「没有用例引用」的 txt。

    判据在真实数据上可红：往证据目录塞一份新 txt（或不给 `EVIDENCE_CONSUMED` 补条目），
    这条就会点名那个文件，而不是等下一轮 review 手工 grep 才发现。
    """
    import hashlib

    if not EVIDENCE.is_dir():
        pytest.skip(f"证据目录未入库：{EVIDENCE}")
    actual = {p.name for p in EVIDENCE.glob("*.txt")}
    declared = EVIDENCE_CONSUMED | set(EVIDENCE_ALIASES)
    assert actual == declared, (
        f"无用例消费的证据：{sorted(actual - declared)}；"
        f"清单里有但目录里没有：{sorted(declared - actual)}")

    def digest(name: str) -> str:
        return hashlib.sha256((EVIDENCE / name).read_bytes()).hexdigest()

    for alias, canonical in EVIDENCE_ALIASES.items():
        assert digest(alias) == digest(canonical), (
            f"{alias} 已不再与 {canonical} 同内容，别名前提失效，应改为独立用例")


@pytest.mark.parametrize("shape", ["full", "main"])
def test_real_boss_description_stops_before_page_footer(shape):
    """M2'（review 3.1 round2）：description 不得混入 BOSS 页脚/法务/SEO 段。

    job1 页脚里有 BOSS 运营方（北京华品博睿）的法律全称、公司地址、举报邮箱与备案号；
    这些写进 description 会让下游读者把 BOSS 当雇主。修前 tail 就是这几行。
    """
    path = EVIDENCE / f"job1_{shape}.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    res = C.extract_manual_paste(path.read_text(encoding="utf-8"))
    assert res["status"] == "ok", res
    desc = res["job"]["description"]
    assert desc, "真正文不得被截空"
    assert "负责公司内部系统和智能碳表项目后端" in desc, "JD 正文必须保留"
    for marker in ("北京华品博睿网络技术有限公司", "公司地址 北京市朝阳区",
                   "违法和不良信息举报", "Copyright", "京ICP", "页面更新时间",
                   "BOSS直聘严禁用人单位", "竞争力分析"):
        assert marker not in desc, f"页脚段 {marker!r} 混进了 description"


@pytest.mark.parametrize("tag", ["job2", "job3"])
@pytest.mark.parametrize("shape", ["full", "main"])
def test_real_boss_seo_footer_never_reaches_description(tag, shape):
    """M2'：猎头帖的 SEO 城市串（「安康招聘」「首页深圳招聘·…」）与更新时间不得进正文。"""
    path = EVIDENCE / f"{tag}_{shape}.txt"
    if not path.exists():
        pytest.skip(f"真实页证据未入库：{path.name}")
    res = C.extract_manual_paste(path.read_text(encoding="utf-8"))
    assert res["status"] == "ok", res
    desc = res["job"]["description"]
    assert desc, "真正文不得被截空"
    for marker in ("页面更新时间", "安康招聘", "首页深圳招聘", "竞争力分析"):
        assert marker not in desc, f"页脚/推荐位 {marker!r} 混进了 description"


# ── 验证记录（career-wave1-compat-entry 6.1 重做 · 2026-12-12 · 纯注释）──────────
# card: bl-career-wave1-compat-entry--6.1  kind=implement  gate=review-findings-closed
# 基线: 97498bdfdf72e5f0e31b7908ad8c179da1e77c95  branch=integrate/recruitment-boss
# 复跑（gate 原样命令）: /opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q
#   → 88 passed in 0.17s；advisory 复跑 tests/test_sources.py -q → 26 passed；
#   openspec validate career-wave1-compat-entry --strict → valid（skip_specs INFO）。
# 本轮收口（3.1 re-review 五条）：
#   S1 猎头帖城市丢失 → `_pick_location` 先认 `_client_line_city`（`_CITY_NAMES` 已知地名后缀），
#      job2/job3 × full/main 的 location 由 None 变 '深圳'；REAL_PAGES 期望值同步改（旧值 None 是自证清白）；
#      反向保护 `test_headhunter_client_line_without_city_stays_null` 两条（无地名 → 仍 null）。
#   S2 证据无用例 → 新增 `EVIDENCE_CONSUMED` / `EVIDENCE_ALIASES` 与
#      `test_every_evidence_file_is_consumed_by_a_case`（13 份 txt 全覆盖：11 消费 + 2 份同 sha 别名）；
#      `test_live_recapture_same_page_fields_stable` 消费第二份实页抓取 verify-20261212-080607-job1-live.txt。
#   M1' / M2' 由 5.1 提交的守卫承载（本文件 5.1 段已记红绿），本轮负向对照再证一次（见下 R2/R3）。
# 红绿矩阵（/tmp/g61 副本逐处回退，主线文件未动；每轮回退前副本 88 passed）：
#   R1 去掉 _pick_location 的客户行城市扫描 → 8 failed（headhunter ×4 + capture page job2/job3 ×4）
#   R2 去掉 _is_candidate_company_line 的技能词守卫 → 2 failed（skill-only + jd_only）
#   R3 去掉 _clean_lines 的页面尾部截断 → 6 failed（job1/job2/job3 × full/main 页脚断言）
#   R4 证据目录多塞一份没消费的 job5_main.txt → 1 failed（点名 job5_main.txt）
#   R5 别名 boss_job_detail_live.txt 换成别的内容 → 1 failed（同 sha 前提失效）
# 既有探针不回归：probe_live_page 8/8、probe_career_wave1 5/5、
#   career-compat-paste-fixes 16/16。
# 未收口（不在本卡可改范围）：①「先合后审」是流程违反（PR #1 合并早于审核卡创建），代码层无从修，
#   报回调度岗/主理人；②description 尾部仍带招聘者卡（「今日活跃 / 招聘者 / 猎头顾问」），
#   与 M2' 同类但不在本卡四条之内，留作下一 change 的候选 Finding。
# 本条只记证据，不参与任何用例；删除它不影响红绿。

# ── 验证记录（career-wave1-compat-entry 5.1 重做 · 2026-12-12 · 纯注释）──────────
# card: bl-career-wave1-compat-entry--5.1  kind=implement  gate=rework-findings-green
# 基线: 981a040a119308edb4347ec240d99c71cacfa6a0  branch=integrate/recruitment-boss
# 复跑（gate 原样命令）: /opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q
#   → 80 passed；harness python3（3.13）同命令 → 80 passed；
#   + tests/test_sources.py -q → 106 passed。
# 负向对照（/tmp 副本，HEAD 版 compat_entry.py + 本文件）→ 23 failed / 57 passed；
#   失败点就是本卡新增的 M1'/M2'/S2 用例（另 14 条是 `_is_skill_tag_line` 谓词在旧码上不存在）。
# 逐守卫红绿矩阵（/tmp 副本逐处回退，主线未动；恢复后 80 passed）：
#   R1 公司候选不排技能词 → 2 failed（skill-only + jd_only）
#   R2 地点兜底不排技能词 → 2 failed（skill-only：loc='微服务经验'；jd_only）
#   R3 不截页面尾部         → 6 failed（job1/job2/job3 × full/main 页脚断言）
#   R4 正文不排元信息行     → 1 failed（header 形态 description='深圳 3-5年 本科'）
#   R5 标题不排技能词       → 1 failed（jd_only：title='Java'，missing 不再含 title）
# 既有探针不回归：change 自带 probe_live_page 8/8；career-compat-paste-fixes 16/16；
#   probe_career_wave1 5/5；openspec validate career-wave1-compat-entry --strict → valid。
# 本条只记证据，不参与任何用例；删除它不影响红绿。

# ── 验证记录（career-wave1-compat-entry 1.1 实施岗回合 · 2026-12-12 · 纯注释）────
# card: bl-career-wave1-compat-entry--1.1  kind=implement  gate=compat-tests-green
# 基线: 973d5e92240ff4f8396b10d1e50b60c43c5a29c8  branch=integrate/recruitment-boss
# 复跑: python3 -m pytest tests/test_career_compat_entry.py -q  → 57 passed（harness python3 3.13）
#       + tests/test_sources.py → 83 passed；/opt/homebrew/bin/python3 → 57 passed
# 修前红（review-2026-12-12.md 第三节复现输入，逐条实测）：A2 标题冒充公司、A3 城市丢、
#   B1「20 - 35K」→「35K」、B2「20-35 万 / 年」→「20-35」、A2' 工作地址区顶掉城市、
#   C1 正文 token 当地点、F 介绍句拿 legal_name 且正文截断、G 公司地址行当公司、
#   D 块在正文上方 description=None；实页探针 8 例 0 pass。
# 红绿矩阵（/tmp 副本逐处回退，主线未动；恢复后 57 passed）：
#   R1 body_start=1          → 2 failed（M1 两条）
#   R2 薪资碎片不合并        → 2 failed（M3 两条）
#   R3 地点兜底扫全文        → 16 failed（含 M4 两条与旧兜底守护）
#   R4 介绍句放行            → 1 failed（M2-F）
#   R5 品牌兜底不过守卫      → 1 failed（M2-G）
#   R6 块上方不找正文        → 3 failed（S1 + 两条公司块用例）
#   R7 不切站点导航          → 4 failed（full 四例）
#   R8 区名不补城市          → 1 failed（「深圳 南山区」只留区）
# 实页判据（notes/evidence-20261212，verifier 抓的未整理 innerText）：job1–job4 ×
#   {full, main} 8/8 探针 PASS；job1/job4 五字段非空且 anchor=unresolved；job2/job3 是
#   猎头帖（客户名脱敏）→ company/location 显式 null，不推定。
# 既有探针不回归：career-compat-paste-fixes 的 16 条 16/16 PASS。
# 本条只记证据，不参与任何用例；删除它不影响红绿。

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
