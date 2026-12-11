---
stories:
  - us-a-fetch-truth
---
# Proposal: career-compat-paste-fixes —— 把 reviewer 轮的粘贴形态修补正式落地

## Why

`career-wave1-compat-entry` 的 reviewer 轮拿 17 种**真实浏览器复制形态**压测 `extract_manual_paste`，
发现两类真缺陷（不是构造样本）：

- **空格/制表符连接的元信息行**（「20-35K 深圳·南山区 3-5年 本科」）：
  `_segments` 只按竖线 `[|｜]` 拆 → `location`、`salary_text` 双双为 `None`，本 change 的
  5 字段判据在真实粘贴上必红。
- **BOSS 无区时地点只写城市**（「北京」）：`_is_location_line` 要求含 `·` 或「市/区/县」结尾 →
  城市被当不存在丢掉，`location` 为 `None`。

修补当时只留在 reviewer 轮的存档里，没有对应的 change 台账，也没进任何 tasks.md——即
「有补丁、无账」，下一个人无法判断它是否已验证、是否可回退。本 change 把这份存档正式立账并落地。

## What Changes

- 「元信息行分隔符」从竖线闭集扩为**竖线或任意空白串**：`_segments` 的 `re.split(r"[|｜]", …)`
  → `re.split(r"[|｜\s]+", …)`。竖线 / 制表符 / 空格三种真实形态共用一条解析路径。
- 新增 `_pick_location(meta, lines, company_idx)`：优先用 `_is_location_line` 命中「城市·区」；
  未命中时在**公司名之上**找第一个纯中文短词作为只写城市的地点位。
- 扩 `_EXPERIENCE_RE` 认「经验不限 / 不限 / 应届(生) / 在校/应届 / 在校生 / 实习 / 全职 / 兼职 /
  N年以内」，避免上一条兜底把「经验不限」「实习」这类标签行当城市（宁缺不假被破坏）。
- 补 14 条用例：空格形态、制表符形态、只写城市、三条「兜底不得凭空造地点」守护，另加 8 条
  经验/用工性质新形态守护。
- **不**改 `JobPosting` schema、**不**改 `sources.extract_boss_paste`（deprecated 行为不变）、
  **不**接 MCP 工具面（`server._draft_from` 仍在簇外）。

## Capabilities

### New Capabilities

- `career-manual-paste-extraction`: 把用户手动粘贴的一整页招聘文本解析成一条可核 `JobPosting` 载荷；
  覆盖字段抽取的版式容忍度（分隔符、只写城市）与「宁缺不假」边界（标签行不得冒充地点）。

### Modified Capabilities

（无。`openspec/specs` 尚无既有能力，`career-wave1-compat-entry` 声明了 `skip_specs: true`。）

## Impact

- 代码：`fd_recruitment_mcp/compat_entry.py`（`_EXPERIENCE_RE`、`_segments`、新增 `_pick_location`、
  `extract_manual_paste` 调用点）。
- 测试：`tests/test_career_compat_entry.py` 新增用例——2 条空格/制表符参数、1 条只写城市、
  3 条兜底守护，外加 8 条「经验/用工性质新形态」参数守护（每条既证「无城市时 `location is None`」，
  也证「有城市时标签不会吃掉地点位」）。
- **不在本次范围（如实记录）**：整页被压成**单行**的粘贴仍会被结构化拒绝（缺行结构，
  `missing_signals` 含 salary/location/company/description）；要支持它需要行重建启发式，
  不在本 change，留给后续卡。
- 接口：`extract_manual_paste` 签名与返回信封不变；schema 不扩字段；无依赖新增。
- 风险面：`_segments` 加空白拆分后，正文行也会被切成 token——已确认 `_is_salary_line` /
  `_is_location_line` 对切碎 token 的判定不产生新假阳性（见 design.md 决策 3 与守护用例）。
