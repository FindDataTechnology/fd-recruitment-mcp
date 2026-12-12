# recruitment-source-registry（delta）

## ADDED Requirements

### Requirement: 来源注册表在 PyYAML 缺失时失败关闭

`load_sources()` SHALL 将「注册表文件在场但 PyYAML 不可用」判定为环境错误并抛出 `RuntimeError`，
MUST NOT 返回内置 `DEFAULT_SOURCES` 矩阵顶替注册表。异常信息 MUST 含 `PyYAML is required`。

#### Scenario: 注册表在场但 PyYAML 缺失

- **WHEN** `sources.yaml` 非空，且 `import yaml` 抛 `ImportError`
- **THEN** `load_sources()` 抛 `RuntimeError`，message 含 `PyYAML is required`
- **AND** 调用方拿不到任何 `SourceSpec` 列表（不回落到 `DEFAULT_SOURCES`）

#### Scenario: PyYAML 可用时按文件内容加载

- **WHEN** `sources.yaml` 含一条 `legal_basis` 非空的条目，且 PyYAML 可用
- **THEN** `load_sources()` 返回该文件的条目，`legal_basis` 取文件原文（不是内置矩阵的值）

#### Scenario: 条目缺 legal_basis 仍被拒绝

- **WHEN** `sources.yaml` 含一条缺 `legal_basis` 的条目，且 PyYAML 可用
- **THEN** `load_sources()` 抛 `ValueError`，不改回退行为
