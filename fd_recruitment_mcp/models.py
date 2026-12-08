"""招聘来源的载荷模型（openspec: recruitment-source-connectors）。

口径来源（不复述，只引用）：
- 溯源字段与空值纪律：`JobPosting` 必备 `source`/`captured_at`/`capture_mode`；薪资未知存 null + salary_text。
- 企业主体锚三值闭集：`company_anchor` 只取 legal_name / credit_code / unresolved，品牌名不推定。
- 投递事件只追加、证据必填：`(job_id, stage, occurred_at, evidence_hash)` 幂等。

本模块只保证：规格里能机检的约束写不进去坏数据。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import (BaseModel, Field, ValidationError, field_validator,  # noqa: F401
                      model_validator)

#: 捕获模式闭集（系统侧 system + 本机侧 user）
CAPTURE_MODES = (
    "manual_paste",   # 用户手动粘贴岗位正文
    "user_export",    # 用户上传自己的平台数据导出
    "official_api",   # 官方 API（需合作方凭据，首版多为 gated）
    "local_mcp",      # 用户自跑的只读 MCP（linkedin-mcp-server）
    "local_cli",      # 用户自跑的只读 CLI（boss-agent-cli）
)
MODE_OPERATOR = {
    "manual_paste": "system",
    "user_export": "system",
    "official_api": "system",
    "local_mcp": "user",
    "local_cli": "user",
}

#: 企业主体锚三值闭集
COMPANY_ANCHORS = ("legal_name", "credit_code", "unresolved")

#: 投递事件阶段七值闭集（只记录用户自己的动作，不做平台写操作）
# 口径来源: spec delta § "投递事件只追加、不代投" — viewed/applied/screening/interview/offer/rejected/withdrawn
STAGES = (
    "viewed",
    "applied",
    "screening",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
)

RECRUITMENT_SOURCES = ("boss", "linkedin")


class SourceSpec(BaseModel):
    """一个来源的一种接入模式。`legal_basis` 缺失的条目加载器拒绝。"""

    source: str
    mode: str
    operator: str = Field(min_length=1)
    status: str
    auth: str
    legal_basis: str = Field(min_length=1)
    fields: list[str] = Field(default_factory=list)
    reason: Optional[str] = None


class CompanyAnchor(BaseModel):
    """企业主体锚。只取三值；品牌名一律 unresolved，不推定。"""

    value: str = "unresolved"

    @field_validator("value")
    @classmethod
    def _closed(cls, v: str) -> str:
        if v not in COMPANY_ANCHORS:
            raise ValueError(f"company_anchor must be one of {COMPANY_ANCHORS}")
        return v


class JobPosting(BaseModel):
    """一条岗位载荷。溯源三字段必填；薪资未知为 null。"""

    job_id: str
    source: str
    title: Optional[str] = None
    company_display_name: Optional[str] = None
    company_anchor: str = "unresolved"
    location: Optional[str] = None
    salary_text: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    salary_period: Optional[str] = None
    description: Optional[str] = None
    source_job_id: Optional[str] = None
    url: Optional[str] = None
    posted_at: Optional[str] = None
    captured_at: str = Field(min_length=1)
    capture_mode: str
    raw_hash: str = Field(min_length=1)
    source_tool: Optional[str] = None
    source_tool_version: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @field_validator("source")
    @classmethod
    def _source_in_closed(cls, v: str) -> str:
        if v not in RECRUITMENT_SOURCES:
            raise ValueError(f"source must be one of {RECRUITMENT_SOURCES}")
        return v

    @field_validator("capture_mode")
    @classmethod
    def _mode_in_closed(cls, v: str) -> str:
        if v not in CAPTURE_MODES:
            raise ValueError(f"capture_mode must be one of {CAPTURE_MODES}")
        return v

    @field_validator("company_anchor")
    @classmethod
    def _anchor_in_closed(cls, v: str) -> str:
        if v not in COMPANY_ANCHORS:
            raise ValueError(f"company_anchor must be one of {COMPANY_ANCHORS}")
        return v

    @field_validator("salary_min", "salary_max")
    @classmethod
    def _no_zero_when_unknown(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("salary must be null when unknown, never negative")
        return v

    def model_post_init(self, __context) -> None:
        # 本地模式必须带 source_tool 与 source_tool_version（溯源完整性）。
        if self.capture_mode in ("local_mcp", "local_cli"):
            if not self.source_tool or not self.source_tool_version:
                raise ValueError(
                    "capture_mode in local_* requires source_tool and source_tool_version")


#: 投递事件结果闭集（§6.3）；blocked/failed 不冒充 applied。
OUTCOMES = ("submitted", "already_applied", "unknown", "blocked", "failed")

#: §6.5 审计写回的错误码闭集：执行器/工具结果码。写进 intent_audit 前须在此闭集内。
AUDIT_ERROR_CODES = frozenset({
    "submitted", "already_applied", "unknown", "blocked", "failed",
    "tool_not_installed", "auth_required", "tool_error", "transport_error",
    "device_mismatch", "unsupported_source", "confirmation_invalid",
    "tool_not_implemented", "blocked_risk", "TIMEOUT", "UNPARSEABLE",
})


class ApplicationEvent(BaseModel):
    """一条投递事件（只追加，不代投）。证据与溯源必填，幂等键唯一。"""

    job_id: str
    source: str
    stage: str
    occurred_at: str = Field(min_length=1)
    recorded_at: str = Field(min_length=1)
    evidence: str = Field(min_length=1)
    evidence_hash: str = Field(min_length=1)
    outcome: str = "submitted"
    source_tool: str = ""
    source_tool_version: str = ""
    executed_at: str = ""
    verification_required: bool = False

    @field_validator("source")
    @classmethod
    def _source_in_closed(cls, v: str) -> str:
        if v not in RECRUITMENT_SOURCES:
            raise ValueError(f"source must be one of {RECRUITMENT_SOURCES}")
        return v

    @field_validator("stage")
    @classmethod
    def _stage_in_closed(cls, v: str) -> str:
        if v not in STAGES:
            raise ValueError(f"stage must be one of {STAGES}")
        return v

    @field_validator("outcome")
    @classmethod
    def _outcome_in_closed(cls, v: str) -> str:
        if v not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}")
        return v

    @model_validator(mode="after")
    def _outcome_stage_consistency(self):
        if self.outcome == "unknown":
            if self.stage != "applied" or not self.verification_required:
                raise ValueError("unknown outcome requires stage=applied and verification_required")
        if self.outcome in ("blocked", "failed") and self.stage == "applied":
            raise ValueError("blocked/failed must not write stage=applied")
        return self


class ImportDraft(BaseModel):
    """预览草稿。未确认不落库；过期返回 draft_expired。"""

    draft_id: str
    job: dict
    missing: list[str] = Field(default_factory=list)
    raw_hash: str = Field(min_length=1)
    expires_at: str = Field(min_length=1)
    capture_mode: str
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @field_validator("capture_mode")
    @classmethod
    def _mode_in_closed(cls, v: str) -> str:
        if v not in CAPTURE_MODES:
            raise ValueError(f"capture_mode must be one of {CAPTURE_MODES}")
        return v


# ---- §1.2 配对码模型 ----

class PairingCodeRequest(BaseModel):
    """签发配对码请求。"""

    user_id: str = Field(min_length=1)
    ttl_seconds: int = Field(default=600, ge=60, le=3600)  # 1-60 分钟，默认 10 分钟


class PairingCodeResponse(BaseModel):
    """签发配对码响应。只返回码与过期时间。"""

    code: str = Field(min_length=8, max_length=8, pattern=r"^\d{8}$")
    expires_at: str = Field(min_length=1)


class PairingCodeValidateRequest(BaseModel):
    """校验/兑换配对码请求（§1.3 pair 端点复用）。

    §8.7：bridge 只知道 code；user_id 可省略，由服务端按码反查。
    """

    code: str = Field(min_length=8, max_length=8, pattern=r"^\d{8}$")
    user_id: str | None = None
