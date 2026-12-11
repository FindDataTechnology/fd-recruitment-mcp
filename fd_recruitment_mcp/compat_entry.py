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

# 页面顶部常见的站点名，不是职位名
_PAGE_HEADERS = frozenset({"boss直聘", "boss 直聘", "职位详情", "职位描述", "岗位详情"})

#: 正文小节标题（出现在公司名之后）
_SECTION_HEADINGS = frozenset({
    "职位描述", "职位详情", "岗位职责", "工作内容", "任职要求", "职位要求", "岗位要求",
    "岗位亮点", "公司介绍", "公司简介", "工作地址", "薪资范围", "福利待遇", "团队介绍",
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

_SALARY_RE = re.compile(
    r"^(?:"
    r"\d+(?:\.\d+)?\s*[-–—~]\s*\d+(?:\.\d+)?\s*(?:[Kk千万元])?(?:\s*[·・]\s*\d+薪)?"
    r"|\d+(?:\.\d+)?\s*[Kk]\s*[-–—~]\s*\d+(?:\.\d+)?\s*[Kk](?:\s*[·・]\s*\d+薪)?"
    r"|\d+(?:\.\d+)?\s*[-–—~]\s*\d+(?:\.\d+)?\s*万\s*/\s*(?:年|月)"
    r"|\d+(?:\.\d+)?\s*[Kk](?:\s*[·・]\s*\d+薪)?"
    r"|\d+(?:\.\d+)?\s*[-–—~]\s*\d+(?:\.\d+)?\s*元\s*/?\s*(?:天|时|月|年)"
    r"|\d+(?:\.\d+)?\s*元\s*/?\s*(?:天|时|月|年)"
    r"|面议|薪资面议|待遇面议"
    r")$"
)
_EXPERIENCE_RE = re.compile(
    r"^(?:经验)?(?:\d+(?:-\d+)?年(?:以上|以内)?|不限)$|^(?:应届生?|在校/应届|在校生|实习|全职|兼职)$"
)
_LOCATION_RE = re.compile(r"^[\u4e00-\u9fa5]{2,12}(?:[·・][\u4e00-\u9fa5A-Za-z0-9]{1,12}){0,3}$")
_SALARY_ANY_RE = re.compile(r"\d+\s*[Kk千万元]|元\s*/?\s*天")

#: 公司信息行：BOSS 详情页公司名下方「行业 · 融资阶段 · 规模」一行，不是公司名
_COMPANY_META_RE = re.compile(r"(?:融资|天使轮|[A-E]\+?轮|已上市|人以上|\d+\s*[-–—~]\s*\d+\s*人)")
_SCALE_LINE_RE = re.compile(r"^\d+\s*[-–—~]\s*\d+\s*人(?:以上)?$|^\d+人以上$")


def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _segments(lines: Iterable[str]) -> list[str]:
    """把「北京·朝阳区 | 5-10年 | 本科」这类压行拆成元信息片段。

    浏览器复制出来的元信息行分隔符不固定（竖线 / 制表符 / 空格都有），
    按「竖线或任意空白串」拆，避免整行都匹配不上而丢掉地点与薪资。
    """
    out: list[str] = []
    for line in lines:
        for seg in re.split(r"[|｜\s]+", line):
            seg = seg.strip()
            if seg:
                out.append(seg)
    return out


def _is_salary_line(token: str) -> bool:
    return bool(_SALARY_RE.match(token.replace(" ", "")))


def _is_tag_line(token: str) -> bool:
    return bool(_EXPERIENCE_RE.match(token.replace(" ", ""))) or token in _EDUCATION


def _is_location_line(token: str) -> bool:
    if any(h in token for h in _COMPANY_HINTS):
        return False
    if _is_salary_line(token) or _is_tag_line(token) or _SALARY_ANY_RE.search(token):
        return False
    if not _LOCATION_RE.match(token) or len(token) > 30:
        return False
    return "·" in token or "・" in token or token.endswith(("市", "区", "县"))


def _pick_location(meta: list[str], lines: list[str], company_idx: int | None) -> str | None:
    """Boss 有区时给「城市·区」；无区时只给城市（「北京」），此时版式里没有分隔符可依。"""
    loc = next((tok for tok in meta if _is_location_line(tok)), None)
    if loc is not None or company_idx is None:
        return loc
    # 公司名之上第一个纯中文短词就是地点位；公司名本身的品牌词在这条线之后，不会命中
    cands = [tok for tok in lines[1:company_idx]
             if re.fullmatch(r"[一-龥]{2,10}", tok)
             and not _is_tag_line(tok) and not _is_salary_line(tok)]
    return cands[0] if cands else None


def _is_company_meta_line(line: str) -> bool:
    """「互联网 · 不需要融资 · 100-499人」这类公司信息行不是公司名。"""
    compact = (line or "").replace(" ", "")
    if not compact or compact in _SECTION_HEADINGS:
        return False
    if _SCALE_LINE_RE.match(compact):
        return True
    return ("·" in compact or "・" in compact) and bool(_COMPANY_META_RE.search(compact))


def _looks_like_company(line: str, following: str | None) -> bool:
    """公司名行：短、无冒号/竖线，不是薪资/地点/标签/小节标题/公司信息行/正文句子。"""
    if not line or len(line) > 30:
        return False
    if any(sep in line for sep in ("：", ":", "|", "｜")):
        return False
    if line in _SECTION_HEADINGS or _is_company_meta_line(line):
        return False
    # 正文句子（句末标点）与枚举条目（「1. xxx」「1、xxx」）不是公司名
    if line.endswith(("。", "；", ";", "，", ",")) or re.match(r"^\d+\s*[.、)）]", line):
        return False
    if _is_salary_line(line) or _is_location_line(line) or _is_tag_line(line):
        return False
    if any(h in line for h in _COMPANY_HINTS):
        return True
    # 公司信息行紧上方的那一行，就是版式里的公司名位（品牌名可能不含任何提示词）
    if following is not None and _is_company_meta_line(following):
        return True
    # 紧邻正文小节标题的那一行，就是版式里的公司名位
    return following is not None and following.rstrip("：:") in _SECTION_HEADINGS


def _pick_title(lines: list[str]) -> str | None:
    for line in lines[:3]:
        if line.strip().lower() in _PAGE_HEADERS:
            continue
        return line
    return None


def _pick_company(lines: list[str]) -> tuple[str | None, int | None]:
    for idx in range(1, len(lines)):
        following = lines[idx + 1] if idx + 1 < len(lines) else None
        if _looks_like_company(lines[idx], following):
            return lines[idx], idx
    return None, None


def _structure_signals(lines: list[str]) -> dict[str, bool]:
    meta = _segments(lines[1:]) if len(lines) > 1 else []
    company, _ = _pick_company(lines)
    return {
        "title": bool(_pick_title(lines)),
        "salary": any(_is_salary_line(tok) for tok in meta),
        "location": any(_is_location_line(tok) for tok in meta),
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
    lines = _lines(text)
    signals = _structure_signals(lines)
    missing = [name for name, ok in signals.items() if not ok]
    markers = [m for m in _AD_MARKERS if m in text]

    if markers and (len(missing) >= 2 or "salary" in missing):
        return _reject(markers, missing, "广告/引流文本，不是岗位页")
    if len(missing) >= 3:
        return _reject(markers, missing, "文本缺少岗位结构")
    return None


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

    lines = _lines(text)
    meta = _segments(lines[1:]) if len(lines) > 1 else []
    title = _pick_title(lines)
    company, company_idx = _pick_company(lines)

    salary_text = next((tok for tok in meta if _is_salary_line(tok)), None)
    if salary_text and "面议" in salary_text:
        salary_text = None  # 面议 = 未知，不写 0、不估算
    location = _pick_location(meta, lines, company_idx)

    if company_idx is not None:
        start = company_idx + 1
        # 公司名下方可能紧跟一行「行业 · 融资 · 规模」，那行不属于职位描述
        if start < len(lines) and _is_company_meta_line(lines[start]):
            start += 1
    else:
        start = 1
    desc_lines = lines[start:]
    description = "\n".join(desc_lines).strip() or None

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
