# 提案：recruitment-fail-closed

## Why

`fd_recruitment_mcp/sources.py::load_sources` 在 `sources.yaml` 有内容、但运行环境缺 PyYAML 时，
静默 `except ImportError → raw = DEFAULT_SOURCES`。这是 fail-open：注册表文件在场却读不懂，
系统用内置矩阵顶替并照常对外报「来源注册表」，调用方（`list_recruitment_sources`、MCP 面）
无法区分「读到了 sources.yaml」与「依赖缺失、用了硬编码旧矩阵」。生产镜像少装一个依赖即可
让来源矩阵与注册表悄悄分叉，且无任何信号。

## What Changes

- `load_sources()`：`import yaml` 单独 try/except `ImportError`，命中即
  `raise RuntimeError("PyYAML is required for source registry (fail-closed): pip install pyyaml")`，
  不再回退 `DEFAULT_SOURCES`。
- `tests/test_sources.py` 补两态单测：正常路径（YAML 内容生效，区分于内置矩阵）+ 缺 PyYAML 时
  `RuntimeError`（`monkeypatch.setitem(sys.modules, "yaml", None)`）。
- 不改：空文件 / 文件不存在时仍走 `DEFAULT_SOURCES`（见 design.md「残留」，本轮不动）。

## Capabilities

- `recruitment-source-registry`（ADDED）：来源注册表在依赖缺失时失败关闭。

## Impact

- 代码：`fd_recruitment_mcp/sources.py`（1 处函数）、`tests/test_sources.py`（+2 用例）。
- 运行期：镜像缺 PyYAML 时 MCP 面从「静默降级」变为启动/首次调用即报错——这是本 change 的目的。
- 回滚：还原该函数体即可，无数据迁移。
