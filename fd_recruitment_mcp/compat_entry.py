"""兼容层入口（career 蓝图 v4 wave 1；openspec: career-wave1-compat-entry）。

职责：把用户**手动粘贴的一整页岗位文本**变成一条可核 JobPosting 载荷；文本不像岗位时
给出结构化拒绝，不产假岗位。

判据物（本 change tasks.md 1.1 / 1.2）：
- 正例：真实 BOSS 详情页版式 → title / company_display_name / location / salary_text /
  description 五字段非空；页面只有品牌名时 `company_anchor == "unresolved"`（不推定法律主体）。
- 反例：广告/引流文本 → `{"status": "rejected", "code": "not_a_job_posting", ...}`，无 `job` 键。

边界：不接平台、不登录、不爬、不批量；只解析用户自己粘贴的这一条。薪资只保留原文
（`salary_text`），`salary_min/max` 一律 null——单位 K/元/天 各异，推错比留空更坏。
公司名只从版式位置取：「行业 · 融资 · 规模」行与正文句子不当公司名（宁缺不假）。
整页 innerText 先剔站点导航与页面 UI 行（状态条以上、按钮、分享栏、福利串），
再按「标题之后、公司名/正文首节之前」的版式窗取字段；正文里的招聘者、工作地址、技能标签
不进 title/company/location。导航区按「职位名 + 尾部薪资」的位置形态切，状态词表只作兜底——
状态文案随职位状态变（「招聘中」→「已关闭」），不能当版式锚（round5 M2）。
页脚强标记（「Copyright ©」）也先过正文版式守卫：带编号/句末标点的正文条目不得整段截断
（round5 M1）；名片回溯只认带人名/头衔/公司特征的行，正文收尾短句不得被当人物名吃掉
（round5 S1）。判据物见 tests/test_career_compat_entry.py 的真实页用例。

页面尾部（「竞争力分析」之后的排名卡 / 安全提示 / 公司介绍 / 工商信息 / 工作地址 / 推荐位 /
SEO 与法务页脚）在 `_clean_lines` 就截断：那一整段是站点铬，不是职位描述，混进 description
会把 BOSS 运营方（北京华品博睿）的法律全称写成雇主的公司名（review M2'）。
页脚**之上**还挂着招聘者卡（人物名 / 刚刚活跃 / 公司 / 「·」 / 头衔）：整卡一起切掉，否则
下游会把「产品研发经理」「猎头顾问」这类 HR 头衔读成岗位、把 HR 所在公司当成雇主（round3 M2）。
页脚判据分强弱两档：弱标记（「违法和不良信息举报」「举报邮箱」）只有与页脚形状（邮箱 / 网址 /
备案号）同现时才算页脚——裸子串会把「负责违法和不良信息举报的受理」这条真 JD 整段截掉（round3 M1）。
只贴「职位描述」块的 JD-only 形态没有可核标题/薪资，宁缺不假 → 结构化拒绝，不硬凑假岗位；
猎头帖「客户公司：某知名…深圳」是脱敏客户名，不推定法律主体（company 留 null），但其行尾
粘着的招聘城市是页面明写的，按已知地名表取（表外留 null，见 `_CITY_NAMES`）。

字段守卫都守「版式位置」而不是「词长得像」：地点兜底只认 `_is_bare_city`（融资阶段 / 行业词
不得冒充城市，round3 S1）；公司位排除行业分类值（「互联网」「其他新能源」，round3 S2），但
纯 ASCII 品牌（IBM / SAP）紧邻正文小节标题时保留为 `company_display_name`（round3 S3）；
正文切片在「工作地址 / 工商信息 / 公司信息」等页面段前截断（round3 S4）。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from .models import RECRUITMENT_SOURCES
from .sources import resolve_company_anchor

#: 结构化拒绝码（闭集；新增码要同步判据物）
REJECT_NOT_JOB = "not_a_job_posting"

NOT_JOB_HINT = (
    "请粘贴 BOSS 岗位详情页正文（职位名 / 薪资 / 城市·区 / 公司 / 职位描述 五段）；"
    "本期只解析你手动粘贴的单条岗位，不收广告、引流与批量文本"
)

# 页面顶部常见的站点名/状态条，不是职位名
_PAGE_HEADERS = frozenset({
    "boss直聘", "boss 直聘", "职位详情", "职位描述", "岗位详情",
    "招聘中", "首页", "热门职位",
})

#: 整行页面 UI（状态条 / 按钮 / 分享栏 / 资质）：真实 innerText 复制会带出来，不是岗位字段
_CHROME_LINES = frozenset({
    "感兴趣 立即沟通", "感兴趣", "立即沟通", "完善在线简历", "新增附件简历",
    "查看全部职位", "微信扫码分享 举报", "微信扫码分享", "举报",
    "竞争力分析", "查看完整个人竞争力", "认证资质", "人力资源服务许可证",
    "劳务派遣经营许可证", "...", "…", "·",
})

#: 页面状态条：整页复制时它是「站点导航」与「职位名」之间的分界。
#: 状态文案会随职位状态变（「招聘中」→「已关闭」），故它只是**词表兜底**，
#: 真正的版式锚是位置——标题行的「职位名 + 尾部薪资」形态（round5 M2）。
_STATE_LINE_RE = re.compile(
    r"^(?:招聘中|已关闭|停止招聘|暂停招聘|已下线|下线|已结束|审核中)$"
)
#: 状态条只可能在页首导航区（实测第 23–24 行）；扫太深会把正文里的同名行当分界
_STATUS_SCAN_LINES = 60
#: 页首站点导航词（真实整页 innerText 的固定开头）：位置锚失效时的词表兜底
_NAV_WORDS = frozenset({
    "首页", "职位", "公司", "校园", "海归", "APP", "海外", "无障碍专区",
    "搜索", "消息", "简历", "我的", "登录", "注册",
})

#: 福利标签串（「交通补助生日福利…五险一金」整行连写）：不是地点/公司/正文首段
_BENEFIT_TOKENS = (
    "五险一金", "六险一金", "补助", "补贴", "福利", "年假", "奖金", "提成", "体检",
    "团建", "下午茶", "班车", "旅游", "节日", "餐",
)

#: 公司信息块标题：BOSS 桌面页在职位描述下方另起一块展示雇主 / 行业 / 融资 / 规模
_COMPANY_BLOCK_HEADINGS = frozenset({
    "公司信息", "公司基本信息", "公司介绍", "公司简介", "公司详情",
})

#: 正文小节标题（出现在公司名之后）；公司块标题同样不是公司名
_SECTION_HEADINGS = frozenset({
    "职位描述", "职位详情", "岗位职责", "工作内容", "任职要求", "职位要求", "岗位要求",
    "岗位亮点", "工作地址", "薪资范围", "福利待遇", "团队介绍", "工商信息",
    # 真实 JD 里最常见的小节名（「岗位概述」曾冒充地点兜底候选，review M1'）
    "岗位概述", "工作岗位要求", "工作职责",
}) | _COMPANY_BLOCK_HEADINGS

#: 正文之后才出现的页面段标题：这些段是雇主/站点信息区块，不是职位描述内容
#: （「工作地址」段曾整段混进 description，把办公地址写成正文，review 3.1 round3 S4）
_TRAILING_PAGE_HEADINGS = frozenset({"工作地址", "工商信息"})
#: 真正的正文小节标题：公司块标题与页面段标题都不算（正文起点、裁尾都以此为准）
_BODY_HEADINGS = _SECTION_HEADINGS - _COMPANY_BLOCK_HEADINGS - _TRAILING_PAGE_HEADINGS
#: 正文切片里遇到就必须在它之前截断的页面段标题。
#: 只收页面级的雇主/地址块：`公司介绍`/`公司简介` 在真实 JD 里也常是小节名，
#: 一律当页面段截断会把「任职要求」等后续正文整段丢掉（test_company_intro_sentence 的契约）
_CUT_PAGE_HEADINGS = _TRAILING_PAGE_HEADINGS | frozenset({"公司信息", "公司基本信息"})

#: 页面尾部起点：从这里起到文件末都不是职位描述（review M2'）
#: 整行相等才算的——这些是小节/卡片的独立标题行，正文出现同名句子时不会整行相等
_FOOTER_EXACT = frozenset({
    "竞争力分析", "BOSS 安全提示", "BOSS安全提示",
    "更多职位", "看过该职位的人还看了", "精选职位", "城市招聘 热门职位 推荐公司 热门企业",
})
#: 子串命中即截断：法务/举报/备案/SEO 页脚（BOSS 运营方的法律全称与地址都在这一段）。
#: 只收「JD 里不会出现」的短语——`违法和不良信息举报` / `Copyright` 裸词曾把一条内容安全
#: 运营 / 版权法务的真实 JD 整段截掉（review 3.1 round3 M1），已收窄到页脚限定形态
_FOOTER_SUBSTR = (
    "BOSS直聘严禁用人单位", "jubao@kanzhun.com", "Copyright ©", "Copyright©",
    "页面更新时间", "北京华品博睿网络技术有限公司",
)
#: 备案号形态（「京ICP备14013441号-5」）：ICP 只认**带注册号**的形态。
#: 裸「京ICP」会把合规岗正文（「负责京ICP备案与增值电信业务许可证办理」）当页脚截断，
#: 整段 description 只剩「职位描述」——五字段 gate 仍绿，属假成功 + 数据丢失（round4）。
_ICP_NUMBER_RE = re.compile(r"京ICP\s*[备]?\s*\S*\d+")
#: 弱标记：与页脚「形状」（邮箱 / 网址 / 备案号）同现时才算页脚。
#: 单看「违法和不良信息举报」会把「负责违法和不良信息举报的受理与研判」这条真 JD 截掉
_FOOTER_WEAK_SUBSTR = ("违法和不良信息举报", "举报邮箱", "未成年人举报")
_FOOTER_SHAPE_RE = re.compile(
    rf"[\w.+-]+@[\w-]+\.[\w.]+|https?://|{_ICP_NUMBER_RE.pattern}")
#: 猎头帖/直招帖页尾的招聘者卡（人物名 / 活跃状态 / 公司 / 「·」 / 头衔）：
#: 是页面铬，不是职位描述。留在 description 里会让下游把招聘者头衔（「产品研发经理」
#: 「猎头顾问」）读成岗位、把 HR 所在公司当成雇主（review 3.1 round3 M2）。
_RECRUITER_STATUS_RE = re.compile(
    r"^(?:刚刚|今日|本周|本月|近\d+日|\d+日内|三天内)活跃$|^今日已沟通$"
)
#: 招聘者头衔行（整行相等才算；正文长句里出现的「招聘者」不受影响）
_RECRUITER_ROLES = frozenset({
    "招聘者", "猎头顾问", "猎头", "招聘专员", "招聘经理", "人事", "HR", "HRBP",
})
#: 名片最多回溯几行（人物名 / 活跃 / 公司 / 「·」 / 头衔）
_RECRUITER_CARD_LOOKBACK = 4
#: 名片只可能在页尾：marker 距文件末尾超过这个行数就不当名片（防正文里偶然的同名行）
_RECRUITER_TAIL_WINDOW = 30
#: SEO 面包屑（「首页深圳招聘·Java招聘深圳Java招聘一能充电Java招聘」整行连写）
_SEO_LINE_RE = re.compile(r"^首页[\u4e00-\u9fa5]{1,10}招聘")

#: 技能/经验标签词尾：含这些尾的词是能力标签，不是公司名也不是城市（review M1'）
_SKILL_SUFFIXES = (
    "经验", "优先", "熟悉", "掌握", "负责", "能力", "精通", "了解", "实习经历",
)
#: 纯英文技术词（Java / SpringCloud / MySQL）：几乎不会是岗位标题或公司名
_ASCII_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+#./]*$")
#: 标签词里出现这些标点就是整句/列表项，不按技能词处理
_SKILL_BLOCKING_PUNCT_RE = re.compile(r"[。；;，,：:、（）()]")
#: 猎头帖的客户名行（「客户公司：某知名通信公司深圳 经验不限 本科」）：版式元信息，不是正文
_CLIENT_COMPANY_RE = re.compile(r"^客户公司\s*[：:]")

#: 猎头帖客户行尾可能粘着的城市（「客户公司：某知名通信公司深圳」）。
#: **只认表内地名**：表外留 null，不按字面猜城市（宁缺不假）。覆盖常见招聘城市即可，
#: 表越宽越容易把客户名尾巴误当地名，故不做全量行政区划。
_CITY_NAMES = frozenset({
    "北京", "上海", "广州", "深圳", "杭州", "成都", "武汉", "南京", "西安", "苏州",
    "长沙", "郑州", "重庆", "天津", "厦门", "合肥", "青岛", "珠海", "东莞", "佛山",
    "宁波", "无锡", "济南", "福州", "大连", "沈阳", "昆明", "南昌", "贵阳", "石家庄",
    "太原", "哈尔滨", "长春", "南宁", "海口", "兰州", "乌鲁木齐", "呼和浩特", "银川",
    "西宁", "拉萨", "香港", "澳门", "台北", "中山", "惠州", "江门", "汕头", "温州",
    "嘉兴", "绍兴", "金华", "泉州", "烟台", "潍坊", "威海", "徐州", "常州", "南通",
    "洛阳", "绵阳", "柳州", "桂林", "三亚", "保定", "唐山", "廊坊", "淄博", "芜湖",
})

#: 公司名常见词（只用来定位公司名所在行，不参与主体锚推定）
_COMPANY_HINTS = (
    "公司", "集团", "有限", "科技", "网络", "信息", "技术", "数据", "智能", "互联",
    "传媒", "文化", "实业", "管理", "咨询", "服务", "教育", "医疗", "电子", "软件",
    "金融", "资本", "人力", "电商", "物流", "地产", "能源", "制造", "生物", "医药",
    "游戏", "半导体", "通信", "广告", "设计", "研究院", "事务所", "工作室",
)

#: 广告/引流特征（只取 JD 里几乎不会出现的短语；命中后还要叠加结构缺失才拒绝）
_AD_MARKERS = (
    "扫码", "扫一扫", "加微信", "微信咨询", "私信", "免费领", "领取资料", "0元", "0 元",
    "限时", "名额有限", "包就业", "保offer", "保过", "报名", "点击链接", "集赞",
    "咨询老师", "课程", "体验课",
)

_EDUCATION = frozenset({
    "学历不限", "初中及以下", "中专/中技", "中专", "高中", "大专", "本科", "硕士", "博士",
    "MBA/EMBA", "不限",
})

#: 薪资语法本体：允许区间/单位内部出现空白（浏览器复制常见「20 - 35K」「20-35 万 / 年」）
_SALARY_CORE = (
    r"\d+(?:\.\d+)?\s*[-–—~]\s*\d+(?:\.\d+)?\s*(?:[Kk千万元])?(?:\s*[·・]\s*\d+薪)?"
    r"|\d+(?:\.\d+)?\s*[Kk]\s*[-–—~]\s*\d+(?:\.\d+)?\s*[Kk](?:\s*[·・]\s*\d+薪)?"
    r"|\d+(?:\.\d+)?\s*[-–—~]\s*\d+(?:\.\d+)?\s*万\s*/\s*(?:年|月)"
    r"|\d+(?:\.\d+)?\s*[Kk](?:\s*[·・]\s*\d+薪)?"
    r"|\d+(?:\.\d+)?\s*[-–—~]\s*\d+(?:\.\d+)?\s*元\s*/?\s*(?:天|时|月|年)"
    r"|\d+(?:\.\d+)?\s*元\s*/?\s*(?:天|时|月|年)"
    r"|面议|薪资面议|待遇面议"
)
_SALARY_TOKEN_RE = re.compile(rf"^(?:{_SALARY_CORE})$")
#: 标题行末尾粘着的薪资（「后端工程师 15-18K」）：只按「空格 + 整段薪资」切
_SALARY_SUFFIX_RE = re.compile(rf"(?<=\s)({_SALARY_CORE})\s*$")
_EXPERIENCE_RE = re.compile(
    r"^(?:经验)?(?:\d+(?:-\d+)?年(?:以上|以内)?|不限)$|^(?:应届生?|在校/应届|在校生|实习|全职|兼职)$"
)
_LOCATION_RE = re.compile(r"^[\u4e00-\u9fa5]{2,12}(?:[·・][\u4e00-\u9fa5A-Za-z0-9]{1,12}){0,3}$")
_SALARY_ANY_RE = re.compile(r"\d+\s*[Kk千万元]|元\s*/?\s*天")

#: 公司信息行：BOSS 详情页公司名下方「行业 · 融资阶段 · 规模」一行，不是公司名
_COMPANY_META_RE = re.compile(r"(?:融资|天使轮|[A-E]\+?轮|已上市|人以上|\d+\s*[-–—~]\s*\d+\s*人)")
_SCALE_LINE_RE = re.compile(r"^\d+\s*[-–—~]\s*\d+\s*人(?:以上)?$|^\d+人以上$")
#: 融资阶段行（公司块里紧跟行业词）
_STAGE_LINE_RE = re.compile(
    r"^(?:不需要融资|未融资|天使轮|种子轮|[A-E]\+?轮|D轮及以上|已上市|战略融资)$"
)
#: 公司块里的行业词：公司名缺失时紧跟的行业行不得冒充公司（宁缺不假）
_BLOCK_INDUSTRY_TOKENS = frozenset({
    "互联网", "电子商务", "人工智能", "大数据", "云计算", "企业服务", "金融", "金融科技",
    "教育培训", "教育", "医疗健康", "医疗", "游戏", "软件", "计算机软件", "硬件",
    "制造业", "物流", "房地产", "文化传媒", "广告营销", "消费生活", "能源", "生物医药",
    "半导体", "通信", "汽车", "招聘", "人力资源", "生活服务", "信息安全", "电子",
})
#: BOSS 行业分类里的「其他 X」桶（「其他新能源」「其他制造业」）：整行是行业值，不是公司名
_OTHER_INDUSTRY_RE = re.compile(r"^其他[\u4e00-\u9fa5]{1,8}$")
#: 法律主体后缀：判定公司块里的「公司名位」（锚状态仍由 resolve_company_anchor 定）
_LEGAL_SUFFIX_RE = re.compile(
    r"(?:有限公司|有限责任公司|股份有限公司|集团|事务所|研究院|工作室|中心|大学|厂)$"
)
#: 自我介绍/地址类标记词：以「有限公司」结尾的介绍句、标签行不是裸公司名（宁缺不假）
_SENTENCE_MARKERS = (
    "我们", "本公司", "是一家", "专注", "致力", "欢迎", "加入", "地址", "简介", "介绍",
)


def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _is_benefit_blob(line: str) -> bool:
    """「交通补助生日福利…五险一金」整行福利标签串：不是地点/公司/正文首段。"""
    compact = re.sub(r"\s+", "", line or "")
    if len(compact) < 12 or any(ch in compact for ch in "。；;，,：:"):
        return False
    return sum(1 for tok in _BENEFIT_TOKENS if tok in compact) >= 3


def _is_chrome_line(line: str) -> bool:
    """页面 UI 行（状态条 / 按钮 / 分享栏 / 资质 / 福利串）：真实复制会带出来，不算岗位字段。"""
    compact = re.sub(r"\s+", " ", (line or "").strip())
    return compact in _CHROME_LINES or _is_benefit_blob(compact)


#: 正文性版式：编号/项目符号开头，或句末带标点。
#: 页脚行是「无编号无标点 + 形状」；正文 bullet 即使同现弱标记 + 页脚形状
#: （「1. 负责维护举报邮箱 jubao@company.cn 的受理流程；」）也不得整段截断（round4 实锤第三例）。
_BODY_LAYOUT_START_RE = re.compile(r"^(?:\d+\s*[.、)）]|[-•*·]\s+)")
_BODY_LAYOUT_END = ("。", "；", ";", "，", ",", "、", "！", "!", "？", "?")


def _looks_like_body_layout(compact: str) -> bool:
    """这一行是正文版式（编号条目 / 项目符号 / 句末标点）而不是页脚行。"""
    return bool(_BODY_LAYOUT_START_RE.match(compact)) \
        or compact.endswith(_BODY_LAYOUT_END)


def _is_footer_start(line: str) -> bool:
    """页面尾部的起点行（竞争力卡 / 安全提示 / 推荐位 / 法务与 SEO 页脚）。"""
    compact = re.sub(r"\s+", " ", (line or "").strip())
    if not compact:
        return False
    if compact in _FOOTER_EXACT:
        return True
    # 正文版式守卫先行（round5 M1）：带编号/项目符号/句末标点的正文条目即使含强标记
    # （「1. 审核对外文案中的 Copyright © 声明与授权链；」）也属正文，不因一枚标记词
    # 把整段 description 截成标题一行。页脚=无编号无标点+页脚形状。
    if _looks_like_body_layout(compact):
        return False
    if any(marker in compact for marker in _FOOTER_SUBSTR):
        return True
    if _ICP_NUMBER_RE.search(compact):
        return True
    if any(marker in compact for marker in _FOOTER_WEAK_SUBSTR) \
            and _FOOTER_SHAPE_RE.search(compact):
        return True
    return bool(_SEO_LINE_RE.match(compact))


def _is_recruiter_marker(line: str) -> bool:
    """招聘者卡里的活跃状态行 / 头衔行：名片起点只从这两种行往回找。"""
    compact = re.sub(r"\s+", "", line or "")
    return bool(_RECRUITER_STATUS_RE.match(compact)) or compact in _RECRUITER_ROLES


#: 招聘者头衔词尾（名片里的「产品研发经理」「猎头顾问」「BOSS直聘猎头」）
_RECRUITER_TITLE_SUFFIXES = (
    "经理", "主管", "总监", "专员", "顾问", "工程师", "助理", "主任", "总裁",
    "HR", "HRBP", "CEO", "CTO", "COO", "招聘者", "猎头",
)
#: 人名行（「彭巍巍」「谷女士」「张涉」）：2–4 个汉字，或「X女士 / X先生」形态
_PERSON_NAME_RE = re.compile(r"^[\u4e00-\u9fa5]{2,4}$|^[\u4e00-\u9fa5]{1,3}(?:女士|先生)$")


def _is_person_name_line(compact: str) -> bool:
    return bool(_PERSON_NAME_RE.match(compact or ""))


def _is_recruiter_card_part(line: str) -> bool:
    """名片内的组成行（人物名 / 公司 / 头衔 / 「·」）。

    回溯时允许跨过它们，遇到正文句子（句末标点）、编号条目、冒号标签行或页面 UI 行即停。
    停的条件是「这条不是名片的一部分」，所以名片首行（人物名）能被原地留下、整卡一起切掉。

    round5 S1：**短行不等于名片行**——正文收尾句（「以上岗位均提供五险一金」）也是短行，
    旧实现只看「≤20 字 + 无句末标点」就把它当人物名吃掉。回溯行必须带名片特征：
    人名 / 头衔 / 公司名（法律后缀或公司提示词）/ 活跃状态行，否则就地停。
    """
    compact = re.sub(r"\s+", "", line or "")
    if not compact:
        return False
    # 「·」本身也在 `_CHROME_LINES` 里（片尾分享栏），但它是名片内的分隔行，
    # 必须先于去铬判断放行，否则「谷女士 / 科锐国际 / · / 猎头顾问」回溯在第一行就断
    if compact in {"·", "・", "•", "|", "｜"}:
        return True
    if _is_chrome_line(line):
        return False
    if _is_recruiter_marker(line):
        return True
    if len(compact) > 20:
        # 长公司名（「深圳市泓森绿色科技发展集团股份有限公司华南分公司」）仍是名片内的
        # 公司行：放行条件是显式公司名信号（法律后缀 / 公司提示词）且不是介绍句。
        # 正文长句通常带句末标点或「我们 / 是一家」类介绍词，不会通过（round4 S1）。
        if len(compact) > 40:
            return False
        if any(marker in compact for marker in _SENTENCE_MARKERS):
            return False
        return bool(_LEGAL_SUFFIX_RE.search(compact)
                    or any(hint in compact for hint in _COMPANY_HINTS))
    if compact.endswith(("。", "；", ";", "，", ",")):
        return False
    if re.match(r"^\d+\s*[.、)）]", compact):
        return False
    if any(sep in compact for sep in ("：", ":", "|", "｜")):
        return False
    # 名片特征三选一：人名 / 头衔 / 公司名；普通短句（无任何名片特征）就地停
    if _is_person_name_line(compact) and compact not in _SECTION_HEADINGS \
            and not any(benefit in compact for benefit in _BENEFIT_TOKENS):
        return True
    if compact in _RECRUITER_ROLES or compact.endswith(_RECRUITER_TITLE_SUFFIXES):
        return len(compact) <= 12
    return any(hint in compact for hint in _COMPANY_HINTS) \
        or bool(_LEGAL_SUFFIX_RE.search(compact))


def _recruiter_card_start(lines: list[str], idx: int) -> int:
    """从活跃/头衔标记行回溯到名片首行（人物名）。"""
    start = idx
    while start > 0 and idx - start < _RECRUITER_CARD_LOOKBACK \
            and _is_recruiter_card_part(lines[start - 1]):
        start -= 1
    return start


def _is_state_line(line: str) -> bool:
    """页首职位状态条（「招聘中 / 已关闭 / 停止招聘」）：文案可变，只作词表兜底。"""
    return bool(_STATE_LINE_RE.match(re.sub(r"\s+", "", line or "")))


def _is_nav_word(line: str) -> bool:
    """页首站点导航词（「首页 / 职位 / 公司 / 校园 / 海归 / 海外 / 无障碍专区」）。"""
    return (line or "").strip() in _NAV_WORDS


def _is_nav_line(line: str) -> bool:
    """导航/状态/页面 UI 行：位置锚用它判断「标题上一行是不是站点铬」。"""
    return (_is_state_line(line) or _is_nav_word(line) or _is_chrome_line(line)
            or (line or "").strip().lower() in _PAGE_HEADERS)


def _has_layout_row_within(lines: list[str], idx: int, span: int = 4) -> bool:
    """标题行之后 span 行内出现地点 / 经验学历 / 薪资 / 公司信息版式行。

    空格压行（「深圳 3-5年 本科」）整行不是任何单一版式行，要拆片段再判。
    """
    for nxt in lines[idx + 1: idx + 1 + span]:
        if (_is_salary_line(nxt) or _is_location_line(nxt) or _is_tag_line(nxt)
                or _is_company_meta_line(nxt)):
            return True
        if any(_is_salary_line(tok) or _is_location_line(tok) or _is_tag_line(tok)
               or _is_bare_city(tok) for tok in _segments([nxt])):
            return True
    return False


def _strip_page_nav(lines: list[str]) -> list[str]:
    """切掉页首站点导航区，返回从职位名起算的行。

    主锚是**位置**：职位名一行通常粘着薪资（「后端工程师（Java/区块链） 15-18K」），
    且紧跟在一行导航/状态/页面 UI 之后；它之前的一切（导航词 / 账号区 / 状态条）都是
    站点铬。状态条文案只作第一层词表兜底——职位关闭后「招聘中」会变「已关闭」，
    状态文本一换，导航词「职位」「海外·无障碍专区」就会冒充 title/location（round5 M2）。
    第三层是页首连续导航词的词表剥离（无状态条也无标题薪资形态时的最后兜底）。
    """
    # 1) 状态条（任意状态文案）在页首窗口内：导航与标题之间的分界
    for idx, line in enumerate(lines[:_STATUS_SCAN_LINES]):
        if _is_state_line(line):
            return lines[idx + 1:]
    # 2) 位置锚：第一处「职位名 + 尾部薪资」且其后紧跟版式元信息的行，
    #    其上一行是导航/状态/UI 行 ⇒ 它之前整段是站点导航区
    for idx, line in enumerate(lines):
        if idx == 0 or not _is_nav_line(lines[idx - 1]):
            continue
        match = _SALARY_SUFFIX_RE.search(line)
        if match is not None and match.start() > 0 and _has_layout_row_within(lines, idx):
            return lines[idx:]
    # 3) 词表兜底：页首连续的导航词 / UI 行 / 纯数字角标
    idx = 0
    while idx < len(lines) and (_is_nav_word(lines[idx]) or _is_chrome_line(lines[idx])
                                or lines[idx].isdigit()):
        idx += 1
    return lines[idx:] if idx else lines


def _is_trailing_body_line(line: str) -> bool:
    """整行是正文收尾句：≥8 个汉字、无数字/ASCII、不是导航/页脚/UI 词。

    页脚块之后粘着的行只在这一谓词下回收——页脚形状（邮箱/网址/备案号/日期/电话）
    与页面导航词一律不回收，避免把站点铬又带进 description。
    """
    compact = re.sub(r"\s+", "", line or "")
    if len(compact) < 8:
        return False
    if not re.fullmatch(r"[\u4e00-\u9fa5，。；、！？：…—]+", compact):
        return False
    if _is_state_line(line) or _is_chrome_line(line) or _is_footer_start(line):
        return False
    return compact not in _SECTION_HEADINGS and compact not in _NAV_WORDS


def _trailing_body_after_last_footer(lines: list[str], last_anchor: int) -> list[str]:
    """页脚块之后（最后一个页脚锚点之后）粘着的正文收尾句，按原顺序回收。

    真实整页复制的最后一个页脚锚点就是文件末行（13 份证据实测，回收恒为空）；
    但拖选/反向选择会把 JD 收尾句粘在页脚之后。静默丢弃它属数据丢失（round5 S1 的
    「以上岗位均提供五险一金」形态），故只回收**无任何页脚信号**的正文句子，
    页脚块本身仍整段剔除。
    """
    out: list[str] = []
    for line in reversed(lines[last_anchor + 1:]):
        if not _is_trailing_body_line(line):
            break
        out.append(line)
    return list(reversed(out))


def _clean_lines(text: str) -> list[str]:
    """去页面 UI 行；真实整页复制时从状态条之后起算（前面是站点导航）。

    BOSS 岗位页整页 innerText 的顺序是：站点导航（首页/职位/公司/校园/…）→ 账号区 →
    状态条（招聘中 / 已关闭）→ 职位名。状态文案会随职位状态变，版式锚以「职位名 +
    尾部薪资」的位置形态为主、状态词表为兜底（round5 M2，见 `_strip_page_nav`）。

    尾部同理按锚点截断：「竞争力分析」之后是排名卡、安全提示、公司介绍、工商信息、
    工作地址、推荐位与法务/SEO 页脚——整段都不是职位描述（review M2'）。
    页脚之上还挂着招聘者卡（人物名 / 刚刚活跃 / 公司 / 头衔）：那张卡同样不是正文，
    单独回溯到人物名一起切掉（review 3.1 round3 M2）；回溯只认带名片特征的行，
    正文收尾短句不得被当成人物名吃掉（round5 S1）。
    """
    lines = _strip_page_nav(_lines(text))
    # 先在**未去铬**的行上找尾部锚点：`竞争力分析` 同时是 UI 行，去铬后再找就永远命中不了。
    # 回收锚点只看**最后一个**页脚锚点之后：中间那段是已被锚点证明的站点铬。
    anchors = [idx for idx, line in enumerate(lines) if _is_footer_start(line)]
    tail_rescue: list[str] = []
    if anchors:
        tail_rescue = _trailing_body_after_last_footer(lines, anchors[-1])
        lines = lines[:anchors[0]]
    # 招聘者卡在页脚锚点之前（页尾倒数几行）：只有回溯到了名片首行（人物名）才切，
    # 正文里偶然出现的单行「招聘者」不会命中（start == idx → 不截断）
    tail_floor = max(0, len(lines) - _RECRUITER_TAIL_WINDOW)
    for idx, line in enumerate(lines):
        if idx < tail_floor or not _is_recruiter_marker(line):
            continue
        start = _recruiter_card_start(lines, idx)
        if start < idx:
            lines = lines[:start]
            break
    return [ln for ln in lines + tail_rescue if not _is_chrome_line(ln)]


def _is_skill_tag_line(token: str) -> bool:
    """技能/经验标签行（「微服务经验」「硬件协议对接经验者优先」「SpringCloud」）。

    这些词以「服务 / 技术 / 数据」等公司提示词为子串（`"服务" in "微服务经验"`），
    子串匹配会把它们拔成公司名候选，也会被地点兜底当成城市（review M1' / S3）。
    带句读的整句、超长行不算标签词，仍交给原有守卫判。
    """
    raw = (token or "").strip()
    compact = re.sub(r"\s+", "", raw)
    if not compact or len(compact) > 20:
        return False
    if _SKILL_BLOCKING_PUNCT_RE.search(compact):
        return False
    if compact.endswith(_SKILL_SUFFIXES):
        return True
    return bool(_ASCII_TOKEN_RE.match(raw))


def _has_layout_anchor(lines: list[str], idx: int, span: int = 4) -> bool:
    """标题候选后面紧跟薪资/地点/经验学历/公司信息行 ⇒ 版式锚点在，候选确实在标题位。"""
    for nxt in lines[idx + 1: idx + 1 + span]:
        if (_is_salary_line(nxt) or _is_location_line(nxt) or _is_tag_line(nxt)
                or _is_company_meta_line(nxt)):
            return True
    return False


def _split_tokens(line: str) -> list[str]:
    """按空白拆片段，但先把能被整体认成薪资的相邻词合并回去。

    「20 - 35K」按空白裸拆会留下 `'20' / '-' / '35K'`，取到 `'35K'` 就是把区间下界
    静默丢掉；这里由长到短试合并，命中整段薪资就原样保留。
    """
    toks = line.split()
    out: list[str] = []
    i = 0
    while i < len(toks):
        merged: str | None = None
        for j in range(min(len(toks), i + 4), i, -1):
            cand = " ".join(toks[i:j])
            if _is_salary_line(cand):
                merged = cand
                i = j
                break
        if merged is not None:
            out.append(merged)
        else:
            out.append(toks[i])
            i += 1
    return out


def _segments(lines: Iterable[str]) -> list[str]:
    """把「北京·朝阳区 | 5-10年 | 本科」这类压行拆成元信息片段。

    浏览器复制出来的元信息行分隔符不固定（竖线 / 制表符 / 空格都有）：先整行试判
    （整行就是薪资/地点/标签时不拆），再按竖线拆，最后才按空白拆并合并薪资碎片。
    """
    out: list[str] = []
    for raw in lines:
        line = (raw or "").strip()
        if not line or _is_chrome_line(line):
            continue
        if _is_salary_line(line) or _is_location_line(line) or _is_tag_line(line):
            out.append(line)
            continue
        for chunk in re.split(r"[|｜]", line):
            chunk = chunk.strip()
            if not chunk:
                continue
            if _is_salary_line(chunk) or _is_location_line(chunk) or _is_tag_line(chunk):
                out.append(chunk)
            else:
                out.extend(_split_tokens(chunk))
    return out


def _is_salary_line(token: str) -> bool:
    return bool(_SALARY_TOKEN_RE.match(re.sub(r"\s+", "", token or "")))


def _is_tag_line(token: str) -> bool:
    return bool(_EXPERIENCE_RE.match((token or "").replace(" ", ""))) or token in _EDUCATION


def _is_location_line(token: str) -> bool:
    if _is_chrome_line(token) or _is_skill_tag_line(token):
        return False
    if any(h in token for h in _COMPANY_HINTS):
        return False
    if _is_salary_line(token) or _is_tag_line(token) or _SALARY_ANY_RE.search(token):
        return False
    if not _LOCATION_RE.match(token) or len(token) > 30:
        return False
    return "·" in token or "・" in token or token.endswith(("市", "区", "县"))


def _is_bare_district(token: str) -> bool:
    return token.endswith(("区", "县")) and "·" not in token and "・" not in token


def _is_bare_city(token: str) -> bool:
    """没有「·」也没有「市」后缀的纯中文短词（「深圳」）：只在紧邻区名时用来补城市。

    也是地点兜底的**唯一通道**：纯中文短词不等于城市，融资阶段行（「不需要融资」「天使轮」）
    与行业词不得冒充地点（review 3.1 round3 S1）。
    """
    if not re.fullmatch(r"[\u4e00-\u9fa5]{2,4}", token or ""):
        return False
    if token in _SECTION_HEADINGS or token in _BLOCK_INDUSTRY_TOKENS:
        return False
    if _STAGE_LINE_RE.match(token):
        return False
    # 福利词（「五险一金」）是纯中文短词，会整行落进兜底筛里冒充城市（round4 S3）
    if any(benefit in token for benefit in _BENEFIT_TOKENS):
        return False
    return not (_is_tag_line(token) or _is_salary_line(token)
                or _is_company_meta_line(token) or _is_location_line(token))


def _client_line_city(token: str) -> str | None:
    """猎头帖「客户公司：<脱敏客户名><城市>」行尾的城市；表外地名一律 null。

    客户名是脱敏的（「某知名通信公司」），拿不到可核法律主体，**但城市是页面上明写的**
    （review 3.1 round2 S1：job2/job3 的深圳因此被丢，五字段不齐）。这里只做「已知城市名
    后缀」这一种切法：客户名尾巴不在地名表里就返回 None，绝不按字面长短猜。
    """
    compact = (token or "").strip()
    m = _CLIENT_COMPANY_RE.match(compact)
    if m is None:
        return None
    body = compact[m.end():].strip()
    for city in sorted(_CITY_NAMES, key=len, reverse=True):
        if body.endswith(city) or body.endswith(city + "市"):
            return city
    return None


def _pick_location(meta: list[str], lines: list[str], start: int,
                   window_end: int) -> str | None:
    """Boss 有区时给「城市·区」；无区时只给城市（「北京」），此时版式里没有分隔符可依。

    扫描窗**只到公司名/公司块/正文首节为止**（`meta` 已按窗切好）：正文里的
    「负责 南山区 商户拓展」与「工作地址」段不得冒充地点。城市兜底也只在窗内取纯中文短词。
    「深圳 南山区」空格形态要把城市补回去——单存「南山区」跨城重名，无法反推城市。
    猎头帖的城市只粘在「客户公司：…」行尾、版式里没有独立地点行：按 `_CITY_NAMES`
    切出已知地名（S1），表外留 null。
    """
    for tok in meta:
        client_city = _client_line_city(tok)
        if client_city is not None:
            return client_city
    for idx, tok in enumerate(meta):
        if not _is_location_line(tok):
            continue
        if _is_bare_district(tok) and idx > 0 and _is_bare_city(meta[idx - 1]):
            return f"{meta[idx - 1]}·{tok}"
        return tok
    end = window_end if window_end >= start else len(lines)
    # 兜底只认「裸城市」谓词：纯中文 2–10 字的旧筛法会让「不需要融资」「天使轮」这类
    # 融资阶段行、行业词冒充地点（review 3.1 round3 S1）
    cands = [tok for tok in _segments(lines[start:end]) if _is_bare_city(tok)]
    return cands[0] if cands else None


def _is_company_meta_line(line: str) -> bool:
    """「互联网 · 不需要融资 · 100-499人」这类公司信息行不是公司名。"""
    compact = (line or "").replace(" ", "")
    if not compact or compact in _SECTION_HEADINGS:
        return False
    if _SCALE_LINE_RE.match(compact):
        return True
    return ("·" in compact or "・" in compact) and bool(_COMPANY_META_RE.search(compact))


def _is_industry_token(line: str) -> bool:
    """整行是行业分类值（「互联网」「其他新能源」）时不是公司名。

    `_COMPANY_HINTS` 是裸子串匹配（「互联」在「互联网」里、「能源」在「其他新能源」里），
    不排行业值就会把行业行拔成公司、真公司被跳过（review 3.1 round3 S2）。
    只认「整行落在已知行业值集」与 BOSS 的「其他 X」桶，不对全表做后缀匹配——
    那会把「新东方教育」「和睦家医疗」这类真公司名一起误杀。
    """
    compact = re.sub(r"\s+", "", line or "")
    return compact in _BLOCK_INDUSTRY_TOKENS or bool(_OTHER_INDUSTRY_RE.match(compact))


def _is_company_slot_ascii_brand(line: str, following: str | None) -> bool:
    """版式公司位的纯 ASCII 品牌（IBM / SAP / Oracle）：是真公司名，不是技能标签。

    `_is_skill_tag_line` 把所有纯 ASCII token 当技能标签——对正文里的 Java/MySQL 是对的，
    但 BOSS 上纯英文品牌是真实公司页。区分信号是**位置**：紧邻正文小节标题
    （「IBM」下一行就是「职位描述」）即公司名位；正文里的 Java/MySQL 上一行是小节标题、
    下一行是别的技能词，不会命中（review 3.1 round3 S3）。
    """
    if not _ASCII_TOKEN_RE.match((line or "").strip()):
        return False
    if following is None:
        return False
    follow = following.rstrip("：:").strip()
    if follow in _BODY_HEADINGS:
        return True
    # 公司块版式（公司名 / 行业 / 融资 / 规模）：下一行是行业、融资阶段或规模行时，
    # ASCII 品牌同样在「公司名位」，不是正文技能词（round4 S2：公司块 IBM 丢公司）
    return _is_company_meta_line(following) or _is_industry_token(follow) \
        or bool(_STAGE_LINE_RE.match(re.sub(r"\s+", "", follow)))


def _is_candidate_company_line(line: str, following: str | None = None) -> bool:
    """公司名位的**结构守卫**（不含位置信号）：冒号/竖线、句末标点、编号条目、版式行都不算。"""
    if not line or len(line) > 30 or _is_chrome_line(line):
        return False
    if _is_skill_tag_line(line) and not _is_company_slot_ascii_brand(line, following):
        return False
    if _is_industry_token(line):
        return False
    if any(sep in line for sep in ("：", ":", "|", "｜")):
        return False
    if line in _SECTION_HEADINGS or _is_company_meta_line(line):
        return False
    # 正文句子（句末标点）与枚举条目（「1. xxx」「1、xxx」）不是公司名
    if line.endswith(("。", "；", ";", "，", ",")) or re.match(r"^\d+\s*[.、)）]", line):
        return False
    return not (_is_salary_line(line) or _is_location_line(line) or _is_tag_line(line))


def _looks_like_company(line: str, following: str | None,
                        *, allow_heading_below: bool = True) -> bool:
    """公司名行：结构守卫 + 位置信号（公司提示词 / 紧跟公司信息行 / 紧邻小节标题）。"""
    if not _is_candidate_company_line(line, following):
        return False
    if any(h in line for h in _COMPANY_HINTS):
        return True
    # 公司信息行紧上方的那一行，就是版式里的公司名位（品牌名可能不含任何提示词）
    if following is not None and _is_company_meta_line(following):
        return True
    # 紧邻正文小节标题的那一行，就是版式里的公司名位。
    # 但公司块标题不是「公司名在其上方」的信号（那块的标题在上、名字在下）。
    return allow_heading_below and following is not None \
        and following.rstrip("：:") in _SECTION_HEADINGS


def _looks_like_legal_name(line: str) -> bool:
    """公司块里的候选行是否**裸公司名**（不是介绍句 / 标签行）。

    「我们是一家专注于企业数据服务的科技有限公司」也以「有限公司」结尾，但它不是法律
    主体名；认成公司就会拿到假 `legal_name` 锚。故先排除冒号/竖线/句末标点/编号条目，
    再排除自我介绍类标记词。
    """
    compact = (line or "").strip()
    if not compact or len(compact) > 30:
        return False
    if any(sep in compact for sep in ("：", ":", "|", "｜", "·", "・")):
        return False
    if compact.endswith(("。", "；", ";", "，", ",")):
        return False
    if re.match(r"^\d+\s*[.、)）]", compact):
        return False
    if any(marker in compact for marker in _SENTENCE_MARKERS):
        return False
    return bool(_LEGAL_SUFFIX_RE.search(compact))


def _pick_title(lines: list[str]) -> tuple[str | None, int, str | None]:
    """返回 `(职位名, 行下标, 标题行自带的薪资原文)`。

    下标要交给下游：从标题之后开始扫，站点头（「BOSS直聘」「招聘中」「职位详情」）才不会
    把标题本身带进公司名/地点候选（review M1）。标题行末尾常粘着薪资（「后端工程师 15-18K」），
    按「空格 + 整段薪资」切出来，薪资仍保留原文。
    """
    for idx, raw in enumerate(lines[:5]):
        line = (raw or "").strip()
        if not line or line.lower() in _PAGE_HEADERS or line in _SECTION_HEADINGS \
                or _is_state_line(line):
            continue
        if _is_skill_tag_line(line):
            # JD-only 复制（「职位描述 / Java / 物联网经验 / …」）里没有标题位：
            # 纯英文技术词只有紧跟版式锚点（薪资/地点/标签/公司信息）时才算标题，
            # 否则宁缺不假，让缺失信号走结构化拒绝（review M1'）
            if not (_ASCII_TOKEN_RE.match(line) and _has_layout_anchor(lines, idx)):
                continue
        match = _SALARY_SUFFIX_RE.search(line)
        if match is not None and match.start() > 0:
            return line[:match.start()].strip(), idx, match.group(1).strip()
        return line, idx, None
    return None, -1, None


def _company_block_start(lines: list[str]) -> int | None:
    """BOSS 桌面页的「公司信息」块标题行下标；没有该块返回 None。"""
    for idx, line in enumerate(lines):
        if idx == 0:
            continue  # 首行是职位名
        if line.rstrip("：:") in _COMPANY_BLOCK_HEADINGS:
            return idx
    return None


def _has_scale_line_within(lines: list[str], idx: int, span: int = 3) -> bool:
    return any(_SCALE_LINE_RE.match((ln or "").replace(" ", ""))
               for ln in lines[idx + 1: idx + 1 + span])


def _first_body_heading(lines: list[str], stop: int) -> int | None:
    """正文第一处小节标题（公司块标题与「工作地址/工商信息」页面段不算）：正文从这里开始。"""
    for idx in range(1, stop):
        if lines[idx].rstrip("：:") in _BODY_HEADINGS:
            return idx
    return None


def _first_body_heading_after(lines: list[str], block: int) -> int | None:
    """公司块下方的第一处正文小节标题（块在正文上方的真实版式）。"""
    for idx in range(block + 1, len(lines)):
        if lines[idx].rstrip("：:") in _BODY_HEADINGS:
            return idx
    return None


def _cut_page_tail(rows: list[str]) -> list[str]:
    """正文切片遇到页面段标题（工作地址 / 工商信息 / 公司块）即在它之前截断。

    这些段在真实页里排在 JD 之后，属于雇主/站点信息区块，不是职位描述：
    「工作地址」段会把办公地址写成正文（review 3.1 round3 S4）。
    """
    for idx, line in enumerate(rows):
        head = (line or "").rstrip("：:").strip()
        if head in _CUT_PAGE_HEADINGS:
            return rows[:idx]
    return rows


def _pick_block_company(lines: list[str], block: int) -> tuple[str | None, int | None]:
    """公司块里的公司名位：块标题下第一处像公司名的行。

    BOSS 块内版式：公司名 / 行业 / 融资 / 规模。法律全称要过 `_looks_like_legal_name`
    （整句介绍、标签行、地址行不当公司名）；品牌名要其后 3 行内出现规模行才认
    （宁缺不假：行业词、融资行、规模行都不当公司名）。
    """
    for idx in range(block + 1, len(lines)):
        line = lines[idx]
        compact = (line or "").replace(" ", "")
        if not compact or compact in _SECTION_HEADINGS or _is_chrome_line(line):
            continue
        if _SCALE_LINE_RE.match(compact) or _STAGE_LINE_RE.match(compact):
            continue
        if _is_salary_line(line) or _is_tag_line(line) or _is_location_line(line):
            continue
        if compact in _BLOCK_INDUSTRY_TOKENS:
            return None, None
        if _looks_like_legal_name(line):
            return line.strip(), idx
        # 品牌名兜底同样要过「像公司名」守卫：地址行/标签行/整句不得冒充公司（review M2-G）。
        # following 必须传：块内版式的下一行（行业 / 融资 / 规模）是公司名位的信号，
        # 漏传会让 ASCII 品牌（IBM）被当成技能标签丢掉（round4 S2）。
        if (idx == block + 1 and _has_scale_line_within(lines, idx)
                and _is_candidate_company_line(
                    line, lines[idx + 1] if idx + 1 < len(lines) else None)):
            return line.strip(), idx
        return None, None
    return None, None


def _pick_company_above(lines: list[str], start: int,
                        block: int | None) -> tuple[str | None, int | None]:
    upper_end = block if block is not None else len(lines)
    for idx in range(max(start, 1), upper_end):
        following = lines[idx + 1] if idx + 1 < len(lines) else None
        block_below = following is not None \
            and following.rstrip("：:") in _COMPANY_BLOCK_HEADINGS
        if _looks_like_company(lines[idx], following,
                               allow_heading_below=not block_below):
            return lines[idx], idx
    return None, None


def _layout_end(lines: list[str], start: int) -> int:
    """版式区（标题/薪资/地点/标签/公司名）的右边界：正文真正开始的第一处小节标题。

    标题下面还挂着公司名/版式行的（BOSS 页「职位描述」标题之下先给公司名），正文要从
    下一处标题算起；正文里的招聘者（「谷女士 · 猎头顾问」）、技能标签
    （「软件开发-应届生也可以」）不得被当成地点或公司名（review M4 的同源缺陷）。
    """
    for idx in range(max(start, 1), len(lines)):
        head = lines[idx].rstrip("：:")
        if head not in _BODY_HEADINGS:
            continue
        following = lines[idx + 1] if idx + 1 < len(lines) else None
        if following is not None and _looks_like_company(
                following, lines[idx + 2] if idx + 2 < len(lines) else None):
            continue  # 这个标题下仍是版式区（公司名），正文还没开始
        return idx
    return len(lines)


def _resolve_company(lines: list[str], start: int,
                     layout_end: int) -> tuple[str | None, int | None, int | None]:
    """`(公司名, 行下标, 公司块标题下标或 None)`；块内取到就用块（通常是法律全称）。

    公司块在 desktop 页通常位于正文**下方**，所以块不受 `layout_end` 限制；
    正文上方那一路扫描才受（否则正文里的标签会被当成公司名）。
    """
    block = _company_block_start(lines)
    if block is not None and start <= block:
        name, idx = _pick_block_company(lines, block)
        if name is not None:
            return name, idx, block
    name, idx = _pick_company_above(lines, start, min(block, layout_end)
                                    if block is not None else layout_end)
    return name, idx, None


def _structure_signals(lines: list[str]) -> dict[str, bool]:
    title, title_idx, title_salary = _pick_title(lines)
    start = title_idx + 1 if title_idx >= 0 else 1
    layout_end = _layout_end(lines, start)
    block = _company_block_start(lines)
    company, company_idx, _ = _resolve_company(lines, start, layout_end)
    window_end = min([x for x in (company_idx, block, layout_end)
                      if x is not None and x >= start], default=len(lines))
    meta = _segments(lines[start:window_end])
    return {
        "title": bool(title),
        "salary": bool(title_salary) or any(_is_salary_line(tok) for tok in meta),
        "location": _pick_location(meta, lines, start, window_end) is not None,
        "company": company is not None,
        "description": len(lines) >= 3,
    }


def _reject(markers: list[str], missing: list[str], why: str) -> dict[str, Any]:
    detail = f"{why}：缺少 {', '.join(missing) if missing else '岗位结构'}"
    if markers:
        detail += f"；命中广告特征 {', '.join(markers[:5])}"
    return {
        "status": "rejected",
        "code": REJECT_NOT_JOB,
        "detail": detail,
        "hint": NOT_JOB_HINT,
        "matched_markers": markers,
        "missing_signals": missing,
    }


def reject_ad_text(text: str) -> dict[str, Any] | None:
    """广告/引流文本或根本不像岗位的文本 → 结构化错误；像岗位则返回 None。

    两路判据（都要，避免把带「免费」的 JD 误杀）：
    - 命中广告特征，且岗位结构缺 2 项以上（或连薪资都没有）；
    - 岗位结构缺 3 项以上（没标题/薪资/地点/公司/正文，硬凑就是假岗位）。
    """
    lines = _clean_lines(text)
    signals = _structure_signals(lines)
    missing = [name for name, ok in signals.items() if not ok]
    # 广告特征只在**去掉页面 UI 行之后**的文本里找：真实页的「微信扫码分享」不是广告
    markers = [m for m in _AD_MARKERS if m in "\n".join(lines)]

    if markers and (len(missing) >= 2 or "salary" in missing):
        return _reject(markers, missing, "广告/引流文本，不是岗位页")
    if len(missing) >= 3:
        return _reject(markers, missing, "文本缺少岗位结构")
    return None


def _is_meta_only_line(line: str) -> bool:
    """整行都是版式元信息（「深圳 3-5年 本科」空格压行）：不是职位描述正文。

    header-only 复制形态（只贴标题与元信息）里，description 曾等于这一行（review M2'/S2）。
    带句读的整句、含非元信息 token 的行不算。
    """
    segs = _segments([line])
    if not segs:
        return True
    if _CLIENT_COMPANY_RE.match((line or "").strip()):
        return True
    return all(
        _is_salary_line(seg) or _is_location_line(seg) or _is_bare_city(seg)
        or _is_tag_line(seg) or _is_company_meta_line(seg) or _is_chrome_line(seg)
        or _SCALE_LINE_RE.match(seg.replace(" ", ""))
        or _STAGE_LINE_RE.match(seg.replace(" ", ""))
        or seg.replace(" ", "") in _BLOCK_INDUSTRY_TOKENS
        for seg in segs
    )


def _drop_layout_rows(rows: list[str], start: int) -> list[str]:
    """跳过版式行（薪资 / 地点 / 经验 / 学历 / 公司块元信息）：正文从第一条真句子起。"""
    while start < len(rows):
        line = rows[start]
        compact = line.replace(" ", "")
        if (_is_salary_line(line) or _is_tag_line(line) or _is_location_line(line)
                or _is_company_meta_line(line) or _is_meta_only_line(line)
                or _SCALE_LINE_RE.match(compact) or _STAGE_LINE_RE.match(compact)
                or compact in _BLOCK_INDUSTRY_TOKENS):
            start += 1
            continue
        break
    return rows[start:]


def extract_manual_paste(text: str, *, source: str = "boss",
                         captured_at: str | None = None) -> dict[str, Any]:
    """一条手动粘贴文本 → `{"status": "ok", "job": JobPosting 载荷}` 或结构化拒绝。"""
    if source not in RECRUITMENT_SOURCES:
        raise ValueError(f"source must be one of {RECRUITMENT_SOURCES}")
    if not isinstance(text, str) or not text.strip():
        return _reject([], ["title", "salary", "location", "company", "description"], "空文本")

    rejected = reject_ad_text(text)
    if rejected is not None:
        return rejected

    lines = _clean_lines(text)
    title, title_idx, title_salary = _pick_title(lines)
    # 标题之后才是版式区：站点头/标题本身不进公司名、地点、薪资的候选（review M1）
    body_start = title_idx + 1 if title_idx >= 0 else 1
    layout_end = _layout_end(lines, body_start)
    block = _company_block_start(lines)
    company, company_idx, block_used = _resolve_company(lines, body_start, layout_end)

    # 扫描窗只到公司名/公司块/正文首节标题为止：正文与「工作地址」段不得冒充地点/薪资（review M4）
    window_end = min([x for x in (company_idx, block, layout_end)
                      if x is not None and x >= body_start], default=len(lines))
    meta = _segments(lines[body_start:window_end])

    salary_text = title_salary or next((tok for tok in meta if _is_salary_line(tok)), None)
    if salary_text and "面议" in salary_text:
        salary_text = None  # 面议 = 未知，不写 0、不估算
    location = _pick_location(meta, lines, body_start, window_end)

    if block_used is not None:
        # 公司名就在块里：正文要么在块上方（到块标题为止），要么在块下方（S1）
        head_before = _first_body_heading(lines, block_used)
        if head_before is not None:
            desc_lines = lines[head_before:block_used]
        else:
            head_after = _first_body_heading_after(lines, block_used)
            if head_after is not None:
                desc_lines = lines[head_after:]
            else:
                desc_lines = _drop_layout_rows(
                    lines, (company_idx + 1) if company_idx is not None else block_used + 1)
    else:
        desc_start = (company_idx + 1) if company_idx is not None else body_start
        # 公司名下方可能紧跟一行「行业 · 融资 · 规模」，那行不属于职位描述
        if desc_start < len(lines) and _is_company_meta_line(lines[desc_start]):
            desc_start += 1
        # 块没给出公司名时它不是雇主块：正文还有后续小节（「任职要求」）就继续，
        # 否则块是正文末尾的行业/融资/规模表，切掉（review M2-F）
        if block is not None and block_used is None and block > desc_start:
            head_after = _first_body_heading_after(lines, block)
            if head_after is None:
                desc_end = block
            elif _first_body_heading(lines, block) is None:
                # 块排在正文标题**之上**（页头公司信息块，块下才是「职位描述」）：
                # 块自身（行业/融资/规模）不是正文，正文从块后的第一个正文标题起
                # （review 3.1 round3 S4-B：旧实现把它整块写进 description）
                desc_start = head_after
                desc_end = len(lines)
            else:
                desc_end = len(lines)
        else:
            desc_end = len(lines)
        desc_lines = _drop_layout_rows(lines[desc_start:desc_end], 0)
    description = "\n".join(_cut_page_tail(desc_lines)).strip() or None

    raw_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    job = {
        # manual_paste 没有平台真 id：按 proposal 用 raw_hash 派生
        "job_id": raw_hash,
        "source": source,
        "capture_mode": "manual_paste",
        "captured_at": captured_at or datetime.now(timezone.utc).isoformat(),
        "raw_hash": raw_hash,
        "title": title,
        "company_display_name": company,
        # 只有品牌名 → unresolved；legal_name / credit_code 由 resolve_company_anchor 判
        "company_anchor": resolve_company_anchor(company, text),
        "location": location,
        "salary_text": salary_text,
        "salary_min": None,
        "salary_max": None,
        "description": description,
    }
    return {"status": "ok", "job": job}
