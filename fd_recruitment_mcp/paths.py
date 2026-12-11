"""us-h-seeker-choose-path：按手上的资源给出进入路径建议（career 蓝图 v4 wave 1）。

判据来源：`paas-tide/product-blueprints/career.yaml::us-h-seeker-choose-path`
- acc-h-path-1：有平台账号、无公开可验证成果 → 建议传统通道（筛岗→确认→投递→跟进），
  **不推销承诺市场**；同时告知「有可验证成果后可升级到竞契」。
- acc-h-path-2：有可展示的交付能力 → 同时给出两条路及差异（海投速度 vs 凭证议价），由求职者选择。

路径闭集：`compat`（兼容层：传统平台通道）/ `commitment`（竞契：可核凭证议价）/ `both`。
两个资源都没有时仍返回 `compat`：竞契需要可验证成果，没有账号也进不了竞契，
先注册平台账号走兼容层是唯一不需要成果的入口（理由里写清缺什么，不假装有资源）。
"""
from __future__ import annotations

#: 路径建议闭集
PATHS = ("compat", "commitment", "both")


def suggest_path(has_platform_account: bool, has_demonstrable_skills: bool) -> dict[str, str]:
    """输入两个资源布尔 → `{"path": PATHS 之一, "reason": 人话理由}`。"""
    for name, value in (("has_platform_account", has_platform_account),
                        ("has_demonstrable_skills", has_demonstrable_skills)):
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be bool, got {type(value).__name__}")

    if has_platform_account and has_demonstrable_skills:
        return {
            "path": "both",
            "reason": (
                "两条路你都能进：兼容通道胜在海投速度（筛岗→确认→投递→跟进），"
                "竞契胜在凭证议价（拿可核成果换条件）；先走哪条由你定，选择会留痕。"
            ),
        }
    if has_platform_account:
        return {
            "path": "compat",
            "reason": (
                "你只有平台账号、暂无公开可验证成果：先走兼容通道（筛岗→确认→投递→跟进），"
                "它不需要成果证明，也不推销承诺市场；等有了可验证成果，可升级到竞契。"
            ),
        }
    if has_demonstrable_skills:
        return {
            "path": "commitment",
            "reason": (
                "你有可展示的交付能力、没有可用的平台账号：走竞契，用可核凭证议价，"
                "无需平台账号也能进入；需要你先把成果整理成可复核的证据。"
            ),
        }
    return {
        "path": "compat",
        "reason": (
            "你还没有平台账号，也暂时没有可验证成果：竞契要求可验证成果，"
            "先注册平台账号走兼容通道是唯一不需要成果的入口；之后补上成果可升级到竞契。"
        ),
    }
