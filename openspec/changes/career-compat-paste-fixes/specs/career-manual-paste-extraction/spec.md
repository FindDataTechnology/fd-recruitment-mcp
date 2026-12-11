# career-manual-paste-extraction（delta）

## Purpose

把用户手动粘贴的一整页招聘详情文本，解析成一条可核 `JobPosting` 载荷（标题 / 公司显示名 /
地点 / 薪资原文 / 职位描述），并保证「取不到就留空，绝不猜」——解析结果要么可用于构造合法
`JobPosting`，要么给出结构化的「这不是岗位页」拒绝。

## ADDED Requirements

### Requirement: 元信息分隔符必须容忍浏览器复制的三种真实形态

岗位页顶部的元信息（薪资 / 城市·区 / 经验 / 学历）在复制时可能用**竖线**、**制表符**或
**空格**连接。解析器 SHALL 把竖线与任意空白串都视为片段分隔符，MUST NOT 因分隔符不同而丢掉
地点或薪资。

#### Scenario: 空格连接元信息行

- **WHEN** 粘贴文本第二行为 `20-35K 深圳·南山区 3-5年 本科`，其下依次为品牌名、职位描述小节
- **THEN** 解析结果 `status=ok`，`salary_text == "20-35K"`，`location == "深圳·南山区"`

#### Scenario: 制表符连接元信息行

- **WHEN** 同一版式的元信息行用制表符分隔（`20-35K\t深圳·南山区\t3-5年\t本科`）
- **THEN** 解析结果与空格形态一致：`salary_text == "20-35K"`，`location == "深圳·南山区"`

#### Scenario: 竖线形态不回归

- **WHEN** 元信息行仍用竖线分隔（`北京·朝阳区 | 5-10年 | 本科`）
- **THEN** 5 字段依旧非空，`location == "北京·朝阳区"`

### Requirement: 只写城市的版式必须取出城市

当页面不展示区县、地点行只有城市名（如「北京」）时，解析结果 SHALL 取该城市作为 `location`；
MUST NOT 因为缺少 `·` 或「市/区/县」后缀而把地点留空。

#### Scenario: 无区县时地点只写城市

- **WHEN** 粘贴文本依次为 职位名 / 薪资 / `北京` / `1-3年` / `本科` / 公司名 / 岗位职责
- **THEN** `status=ok`，`location == "北京"`，且 title / company_display_name / location /
  salary_text / description 五项均非空，能构造合法 `JobPosting`

#### Scenario: 公司信息行不得被当成城市

- **WHEN** 公司名下方紧跟「互联网 · 不需要融资 · 100-499人」这类公司信息行
- **THEN** 该行不进入 `location`，也不进入 `description`

### Requirement: 地点兜底不得凭空造地点

地点兜底只允许在**公司名之上**取纯中文短词；经验、学历、用工性质等标签行 MUST NOT 被当成城市。
这些标签行占着地点位时，`location` SHALL 为 `null`（宁缺不假），而不是由标签行顶替。

#### Scenario: 「经验不限」不是城市

- **WHEN** 文本中地点位缺失，该位置是 `经验不限`
- **THEN** `location is null`，且解析仍为 `status=ok`（不因缺地点拒绝成广告）

#### Scenario: 「实习」不是城市

- **WHEN** 文本中地点位缺失，该位置是 `实习`
- **THEN** `location is null`

#### Scenario: 学历标签不是城市

- **WHEN** 文本中地点位缺失，该位置是 `大专`
- **THEN** `location is null`

### Requirement: 修补不得改变既有抽取契约

本次版式容忍度修补 SHALL 保持 `extract_manual_paste` 的签名、返回信封与归一化裁决不变：
薪资只留原文（`salary_min` / `salary_max` 恒 `null`，"面议"→`salary_text=null`）；
只有品牌名时 `company_anchor == "unresolved"`；广告/非岗位文本仍返回结构化拒绝且不产 `job` 键。

#### Scenario: 真实版式正例仍然五字段非空

- **WHEN** 解析仓库内真实版式 fixture（职位名 / 薪资 / 城市·区 / 经验 / 学历 / 品牌名 / 正文）
- **THEN** 5 字段非空、`company_anchor == "unresolved"`、`job_id == raw_hash`、`salary_min/max is None`

#### Scenario: 广告文本仍被结构化拒绝

- **WHEN** 粘贴的是「限时福利 / 扫码加微信 / 保offer」这类引流文本
- **THEN** `status=rejected`、`code=not_a_job_posting`、带 `hint`、且无 `job` 键
