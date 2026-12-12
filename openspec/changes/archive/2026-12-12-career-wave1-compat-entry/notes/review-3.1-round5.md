# 审核记录：career-wave1-compat-entry（3.1 review · 第五轮 / 8.1 重做后）

verdict: **block**

- 角色：tide-reviewer；卡片 `bl-career-wave1-compat-entry--3.1`（kind=review，gate=`review-tests`）
- 波次：`backlog-1797039782408-yxh6ec`；分支 `integrate/recruitment-boss`
- 基线 / HEAD：`b1c1c934aa32ade482f8457cbbb92a87af852fab`（两者相同；工作树无 tracked 改动）
- 审核对象：HEAD 最终文件内容（`compat_entry.py` / `paths.py` / `sources.py` / `tests/test_career_compat_entry.py` /
  change 四件套 / `notes/evidence-20261212/` 13 份真页 txt）
- `ocr` CLI 不存在 → 按 `ocr-code-review-delegate` 降级纪律逐文件读 diff 与调用方，未声称跑过 ocr 管线
- 本文件只记证据：未改功能代码、未勾 tasks、未 commit、未合并

## 一、真跑过的命令与真实输出

| 命令 | 真实输出 |
|---|---|
| `$SANDBOX/bin/python3 -m pytest tests/test_career_compat_entry.py -q`（gate 原样，沙箱 3.13.13 + pytest 9.2.0） | **120 passed in 0.23s**，rc=0 |
| `/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q` | **120 passed in 0.22s** |
| `/opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q` | **26 passed in 1.69s** |
| `openspec validate career-wave1-compat-entry --strict` | `Change 'career-wave1-compat-entry' is valid`（INFO：`skip_specs`，零 delta），rc=0 |
| `gh run view 48914376316` | head=`b1c1c93`，conclusion=**success**，`test (3.11)` / `test (3.12)` 均 success（`pytest tests/ -q` green） |
| `git merge-base --is-ancestor b1c1c93 origin/main` | **YES**（`origin/main` = `34b4a42`，PR #4 merge） |
| 负向对照：`b1c1c93~1:compat_entry.py` + HEAD 测试（/tmp/r5-neg 副本） | **7 failed / 113 passed**（与 8.1 自报一致；红的是 A/B/C 三条 + 编号版式 ICP + S1/S2/S3） |
| 13 份证据逐条跑 `extract_manual_paste` | job1/job4 五字段非空；job2/job3 `location='深圳'`、company null；footer/招聘者卡命中 **0** |
| `python3 -m pytest tests/test_career_compat_entry.py -q`（harness 原样 PATH，`python3` = 沙箱 3.13.13） | **120 passed in 0.14s**，rc=0（gate 绿） |
| 本机 `/usr/bin/python3` | 3.9.6，无 pytest —— 只有把 `/usr/bin` 提到 PATH 前面才会踩到，不是 gate 的实际解释器 |

## 二、spec 一致性对拍

契约来源：`.openspec.yaml` 声明 `skip_specs: true`，无 delta；取 proposal「归一化最小集」+
上游 `career-compat-paste-fixes/specs/career-manual-paste-extraction/spec.md` 四条 Requirement +
blueprint `career.yaml` 的 `acc-h-path-1/2`。

| # | Requirement / Scenario | 具名用例 / 实跑 | 判定 |
|---|---|---|---|
| P1 | 元信息竖线 / 制表符 / 空格三形态 | `test_whitespace_joined_meta_line_extracts_fields[0..2]`、`test_spaced_salary_kept_verbatim`、`test_manual_paste_compact_meta_line_extracts_five_fields` | 过 |
| P2 | 只写城市的版式取出城市 | `test_city_only_location_not_dropped`、`test_site_header_with_city_only_location_not_dropped` | 过 |
| P3 | 地点兜底不得凭空造地点（经验 / 学历 / 用工标签） | `test_location_fallback_never_invents_a_location[3]`、`test_experience_forms_never_become_location[8]`、`test_location_fallback_never_picks_financing_stage[2]`、`test_benefit_word_never_becomes_location` | 过（站点导航词漏洞见 M2） |
| P4 | 修补不得改变既有契约（薪资原文 / 面议 null / 品牌 unresolved / 广告拒绝） | 薪资、面议、广告三例、路径三态全绿 | 过 |
| P5 | JobPosting schema 不扩字段 | `models.py` 零 diff；`M.JobPosting(**job)` 全页通过 | 过 |
| P6 | 1.3 路径建议三态 + 理由 + 非 bool 防御 | `paths.py` 5 条用例 | 过（`acc-h-path-2` 的「选择结果留痕」无落点，记 gap） |
| P7 | 2.1 旧抽取器标 deprecated、行为不变 | `sources.py:135` 首行 DEPRECATED；`test_sources.py` 26 passed | 过 |
| P8 | 1.1 真实页五字段 + 品牌锚 unresolved | job1/job4 × full/main 过；job1_jd_only 结构化拒绝；job2/job3 城市深圳 | 过（proposal 的「五字段非空」在 4 张真页里只对 2 张成立，猎头帖 company 按裁决为 null） |
| P9 | M2' 页脚 / 法务 / SEO 不进 description | 13 份证据 footer 断言全绿 | 过（但页脚判据误截正文见 M1） |
| P10 | 接线：故事「走通兼容通道」 | `server.py:54-55` 仍调 `S.extract_boss_paste`；`compat_entry.extract_manual_paste` / `paths.suggest_path` 无生产调用方 | gap（proposal 的 What Changes 只要求函数本体，任务表白名单也不含 server.py，故不记 block） |

## 三、Must fix（block 依据，真实输入 → 错误结果）

### M1 页脚强标记绕过正文版式守卫，合法 JD 条目仍整段截断

- 位置：`fd_recruitment_mcp/compat_entry.py:266`（`_FOOTER_SUBSTR` 命中即 True）、
  `:270`（正文版式守卫在这之后才判）、`:109-112`（`Copyright ©` 等强标记）、
  `:927`（description 只拼剩余行）；模块自己的规则写在 `:246-251`：页脚 = 无编号无标点 + 形状。
- 复现（编号 + 句末标点的正文条目，版权法务真实岗位类）：
  `1. 审核对外文案中的 Copyright © 声明与授权链；` + `2. 输出合规月报。`
  → `status=ok`、`description='职位描述'`，第 1、2 条全丢；五字段 gate 仍绿。
- 负向对照：同句去掉 `©`（`Copyright 声明`）→ 正文完整；ICP 注册号 + 编号 + `；` → 正文完整。
- 后果：`description` 非空（只剩小节标题），下游拿到一条没有 JD 的岗位；与 round4 打回属同一
  「假成功 + 数据丢失」族，只是这次从 `_FOOTER_SUBSTR` 这条路径绕过了新加守卫。
- 最小修法：把 `_looks_like_body_layout` 的早退提到 `_FOOTER_SUBSTR` 判断之前（真实页脚行
  「Copyright © 2026 BOSS直聘京ICP备…」「…jubao@kanzhun.com」都不以标点结尾，不会误放行）；
  补一条「编号 + 句末标点 + Copyright ©」保留正文的用例。
- 复跑：`/opt/homebrew/bin/python3 openspec/changes/career-wave1-compat-entry/notes/probe-review-3.1-round5.py`
  → `F1_copyright_numbered_punct`（`desc_len=4`），对照 `F2`（45）/`F4`（46）。

### M2 状态条不在「招聘中」形态时，站点导航词变成 title / location（真实页）

- 位置：`fd_recruitment_mcp/compat_entry.py:342-345`（只按整行 `招聘中` 切导航）、
  `:67` `_STATUS_LINE`、`:53-56` `_PAGE_HEADERS`（缺 `职位` / `海外` / `无障碍专区`）、
  `:634-647` `_pick_title`、`:449-458` `_is_location_line`。
- 复现 1（真实证据 `job1_full.txt` 第 24 行 `招聘中` → `已关闭`）：
  `title='职位'`、`location='海外·无障碍专区'`、`status=ok`（company/description 正常）。
- 复现 2（`job4_full.txt` 同样替换）：`title='职位'`、`location='海外·无障碍专区'`。
- 负向对照：原文（`招聘中` 在）→ `title='后端工程师（Java/区块链）'` / `location='深圳'`（job1）；
  `title='高级Java后端工程师（商城交易）'`（job4）。
- 后果：已关闭 / 停止招聘的岗位页（用户粘贴旧页面的常见形态）产出一条 title 为「职位」、
  location 为站点导航词的假记录；五字段 gate 全绿，现有 `UI_WORDS` 断言只覆盖带 `招聘中` 的
  两份证据，拦不住。
- 最小修法：把导航词（首页 / 职位 / 公司 / 校园 / 海归 / APP / 海外 / 无障碍专区 / 搜索 / 消息 / 简历）
  并入 `_CHROME_LINES` 或 `_PAGE_HEADERS`；补一条「状态条缺省 / 已关闭」的真实页用例。
- 复跑：`/opt/homebrew/bin/python3 .../notes/probe-review-3.1-round5.py` F5/F6（`title='职位'`、
  `loc='海外·无障碍专区'`）、G2（job4 同）；对照 F7（`title='后端工程师（Java/区块链）'`、`loc='深圳'`）。

## 四、Should fix

### S1 招聘者名片回溯多吃正文末行（`_RECRUITER_CARD_LOOKBACK = 4`）

- 位置：`compat_entry.py:133`、`:320-326`、`:286-317`（短行无分隔符即算名片组成）。
- 复现：`job1_main.txt` 末行换成无编号、无句末标点的 `以上岗位均提供五险一金` →
  该行被吃进名片，`desc_len 444 → 407`（正文末行丢失）。
- 最小修法：回溯到人物名后停止（首行用「上一行是正文锚点」判定），或把 lookback 改为 3。

### S2 没有公司名时 anchor 仍可被全文信用代码置 `credit_code`

- 位置：`compat_entry.py:940`（把整段原文传给 `resolve_company_anchor`）、`sources.py:110`（全文找信用代码）。
- 复现：猎头帖 `客户公司：某知名通信公司深圳` + `统一社会信用代码：91110108551385082Q`
  → `company_display_name=None`、`company_anchor='credit_code'`（锚指向的不是这条岗位的雇主）。
- 最小修法：`company` 为 None 时直接 `unresolved`；或信用代码只在公司块内取。

### S3 description 信号只判行数，假成功 gate 不会红

- 位置：`compat_entry.py:789`（`"description": len(lines) >= 3`）。
- 说明：M1 的 `description='职位描述'` 之所以五字段仍绿，就是这条信号不判正文实体；
  建议信号改成「切片去掉标题 / 版式 / 标签后仍非空」。

### S4 越界改动与陈旧台账

- `7d1d4d4` 改 `pyproject.toml`（+3，`pyyaml>=6`）与 `tests/test_sources.py`（+38），均不在
  `tasks.yaml` 任何卡的文件表（2.1 只允许 `sources.py`）。
- `tasks.md` 4.1 仍写「load_sources 的 except ImportError 回退 DEFAULT_SOURCES … 待另立 change」，
  但 HEAD 的 `sources.py:61-69` 已改成 fail-closed（`RuntimeError`）——台账陈述与最终文件不一致。

## 五、四约束

| 约束 | 结果 | 证据 |
|---|---|---|
| 只改点名文件 | **部分违反** | 本 change 累计 diff 只动 `compat_entry.py` / `paths.py` / `sources.py` / fixture / tests；但 `7d1d4d4` 带出 `pyproject.toml` 与 `tests/test_sources.py`（白名单外） |
| 未跑全量测试 | **PASS** | 实施岗只跑单文件 + `tests/test_sources.py`；全量只在 CI |
| 未合并 main | **违反** | `origin/main` = `34b4a42`（PR #4），mergedAt `01:41:39Z`；本卡 `task.created` = `01:43:02Z`（先合后审第 4 次） |
| 未 commit | **违反（继承）** | `b1c1c93` / `f008854` / `50a01bf` 等 author=`B3-agent`，非 tide-collector |

审核岗四条硬约束：

| 约束 | 结果 |
|---|---|
| 判据在真实数据上触发（有负向对照） | **PASS**：13 份真页证据；8.1 负向对照 7 failed/113 passed；M1/M2 均在真实页/真实岗位类输入上复现并有对照 |
| 验证链走到真正判定那一环 | **PASS**：CI run 48914376316，head `b1c1c93`，3.11/3.12 的 `pytest tests/ -q` success；merge 后 push run 48914473356 亦 success |
| 闭环必须有探针与定时读者 | **N/A**：纯解析函数，不写库、不接平台、无数据管道 |
| 抓数据走爬虫平台，不手搓 Job | **N/A**：证据为 verifier 登录态一次性抓取，未新增 Job/调度 |

## 六、三维结论

- **① spec 一致性：PASS（带 2 个 gap）** —— P1–P9 对拍通过；P10 未接线与 `acc-h-path-2` 留痕无落点
  记 gap（proposal 只要求函数本体，任务表也不含 server.py）。
- **② 代码质量：BLOCK** —— M1 数据丢失（页脚强标记绕过版式守卫）、M2 真实页假字段（导航词当 title/location）。
- **③ 四约束：部分违反** —— 只改点名文件有 `pyproject.toml` / `tests/test_sources.py` 越界；
  未合并 main、未 commit 违反（先合后审第 4 次）。

## 七、解除条件

1. M1：`_looks_like_body_layout` 早退置于 `_FOOTER_SUBSTR` 之前；补「编号 + 句末标点 + Copyright ©」用例；
   13 份证据页脚断言不得回归。
2. M2：导航词并入 chrome/header；补「状态条缺省 / 已关闭」的真实页用例（title/location 必须仍是真值或 null）。
3. S1–S4 按上文最小修法处理（至少各一条能红）。
4. 重跑 `pytest tests/test_career_compat_entry.py -q`、`tests/test_sources.py -q`、`openspec validate --strict`，
   贴真实输出与 `git diff --numstat`；CI 跑到新 head。
5. 流程：PR #4 已 MERGED、无法回滚；「先合后审」与实施岗手动 commit 由调度岗/主理人在下一 change 纠正。

## 八、留痕

- 台账：`tide review-state bl-career-wave1-compat-entry--3.1 --verdict fail --reasons "..." --db /Users/chengsishi/.facet/tide.db`
  已执行（exit code 见回合正文）。
- `fd-memory` 的 `memory_write_page` 本会话未接入（`tool_search` 无该工具），按前几轮同一处置如实登记，
  不伪造；admit 读取的 `wave_reviews` 以 `tide review-state` 写入行为准。
