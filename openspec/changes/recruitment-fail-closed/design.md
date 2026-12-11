# 设计：recruitment-fail-closed

## Context

`load_sources` 的职责是把 `sources.yaml` 解析成 `SourceSpec` 列表，并拒绝缺 `legal_basis` 的条目。
旧实现把「依赖缺失」与「没配注册表」混在一个 `try` 里：`import yaml` 与 `yaml.safe_load` 同处
`try`，任何 `ImportError` 都落到 `raw = DEFAULT_SOURCES`。结果：缺 PyYAML 的环境拿到的是与
`sources.yaml` 可能已经分叉的硬编码矩阵，且没有任何错误信号。

## Goals

- 依赖缺失必须显式失败（fail-closed），错误信息给出修复动作。
- 正常路径行为不变：有 YAML 就用 YAML；条目缺 `legal_basis` 仍拒绝。
- 改动面收敛在 `load_sources` 一个函数 + 同文件测试。

## Decisions

1. **只把 `import yaml` 放进 `try`，`safe_load` 放在 `try` 外。** 旧代码把两者放在同一 `try`，
   会把 YAML 内容错误之外的一切 `ImportError` 都当成「没装 yaml」。拆开后，
   `ImportError` 的唯一来源就是缺依赖，语义不再含混。
2. **异常类型选 `RuntimeError` 而不是 `SystemExit`/自定义异常。** 调用链是 MCP 工具面，
   `RuntimeError` 会被工具层当作执行错误透出，信息完整；不引入新异常类，避免下游 import 面变化。
3. **错误文案固定为 `PyYAML is required for source registry (fail-closed): pip install pyyaml`。**
   测试按 `match="PyYAML is required"` 断言，文案里带修复命令，运维看到即知动作。
4. **保留空文件/文件不存在 → `DEFAULT_SOURCES`。** 这条分支表达「没部署注册表，用内置首版矩阵」，
   与「文件在场但读不懂」是两种事实，本轮只修后者（operator 指定的 1.1 范围）。

## Risks

- 缺 PyYAML 的旧部署升级后首次调用即报错。这是有意的行为变更；修复动作写在错误信息里。
- `DEFAULT_SOURCES` 仍是双份真源（yaml + 代码常量），本轮不消除，只保证「文件在场时不会被它顶替」。

## Migration

无数据迁移。部署侧确保镜像/venv 装 `pyyaml`（`pyproject.toml` 已声明依赖则无需动作）。
