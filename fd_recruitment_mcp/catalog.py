"""fd-recruitment-mcp 的 DatasourceCatalog 注册面（fd-open-data-protocol 自动发现）。

招聘来源连接器是 process provider（在内部账本上读写），不是产生 observation 的 data
provider，故声明一个 addressable capability 供注册表投影。真实读面走本包的 MCP 工具。
"""
from __future__ import annotations

from . import sources as S


def _manifest():
    try:
        from fd_open_data_protocol.schema import CapabilitySpec, DatasourceManifest
    except ModuleNotFoundError:
        # 协议未安装时返回占位对象；注册时会由 fd-open-data-mcp 实例化
        return None

    return DatasourceManifest(
        version="1",
        name="fd-recruitment-mcp",
        label="招聘来源连接器（BOSS 手动粘贴 / 领英用户导出 / 只读本地桥）",
        source_url=None,
        scanner_mode="upstream-curated",
        placement="cloud",
        credential="user",
        provider_kind="process",
        capabilities=[
            CapabilitySpec(
                external_key="recruitment.source.one-job-import",
                description="单条岗位导入：preview → confirm → import；带 source/captured_at/capture_mode 溯源",
                returns="job_id 与溯源字段",
                required_scopes=["recruitment.read"],
            )
        ],
        requires=["recruitment.read"],
        functions=[],
    )


CATALOG = _manifest()


def list_source_entries() -> list[dict]:
    """供 server.list_recruitment_sources 复用的注册表。"""
    return S.list_recruitment_sources()