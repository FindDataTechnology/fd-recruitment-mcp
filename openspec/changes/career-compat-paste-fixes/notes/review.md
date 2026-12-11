# 审核记录：career-compat-paste-fixes

verdict: block

- 角色：tide-reviewer（审核岗）
- 卡片：`bl-career-compat-paste-fixes--review`（legacy change 的 review 行，无 tasks.yaml）
- 波次：`backlog-1797026157915-mue8gx`
- 基线：`7d1d4d4e8f5360aa96ca5286408adb1404860f27`（= 当前 HEAD，`git rev-list --count <基线>..HEAD` = 0）
- 分支：`integrate/recruitment-boss`
- 审核对象：工作树未提交改动（`git diff` + 未跟踪的 `openspec/changes/career-compat-paste-fixes/`）
- 打回理由见下文 M1–M3 / S1–S3；**本文件不含任何通过行**，卡片停在未过。

## 一、真跑过的命令与真实输出

| 命令 | 真实输出 |
|---|---|
| `openspec context --json` | `root.path=/Users/chengsishi/finddata/fd-recruitment-mcp` |
| `openspec validate "career-compat-paste-fixes" --strict` | `Change 'career-compat-paste-fixes' is valid`，rc=0 |
| `/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py tests/test_sources.py -q` | `55 passed in 1.72s` |
| 同上（HEAD 基线副本 `/tmp/rev_head`） | `41 passed in 1.69s`（compat 15 + sources 26） |
| `/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q`（当前树） | `29 passed in 0.10s` |

红绿矩阵独立复跑（都在 `/tmp` 副本里改，主线文件未动）：

| 注入 | 我的复跑结果 | tasks.md 声称 | 是否一致 |
|---|---|---|---|
| 单回退 `_segments` 分隔符 → `[|｜]` | `2 failed, 27 passed` | 2 failed | 一致 |
| 单回退 `_pick_location` 调用 | `9 failed, 20 passed` | 9 failed | 一致 |
| 单回退 `_EXPERIENCE_RE` | `7 failed, 22 passed` | 7 failed | 一致 |

结论：**实施岗报的红绿数字是真的**，我没有找到夸大。打回不是因为数字造假，而是因为这些用例测的判据面本身有洞（见 M3），且补丁在别的真实形态上产出了错值（M1/M2）。

环境注记（下一轮会踩）：
- `/usr/bin/python3` = 3.9.6，**没有 pytest**；裸 `python3 -m pytest` 在本机直接报 `No module named pytest`。上面所有结果用 `/opt/homebrew/bin/python3`（3.14.3 / pytest 9.2.0）跑出。台账里直接抄 `python3 -m pytest` 的命令在复现时是红的，属于命令不可复现，不是测试红。
- `ocr` CLI 不存在 → 本次按 `ocr-code-review-delegate` 的降级纪律**手工圈定范围逐文件审**，报数标 `ocr-unavailable`，未声称跑过 ocr 管线。
- `fd-memory` 的 `memory_write_page` 本会话未接入（`tool_search` 无该工具，无对应 CLI），**没有伪造**；台账走卡片指定的 `tide review-state`。

## 二、逐条对拍（Requirement / Scenario → 最终文件 + 实跑）

| # | Requirement / Scenario（`specs/career-manual-paste-extraction/spec.md`） | 具名用例 | 实跑 | 判定 |
|---|---|---|---|---|
| R1-S1 | 空格连接元信息行（:17-20） | `tests:122 ::test_whitespace_joined_meta_line_extracts_fields[空格]` | 绿，`salary_text='20-35K'`、`location='深圳·南山区'` | 过 |
| R1-S2 | 制表符连接元信息行（:22-25） | 同用例 `[制表符]` | 绿 | 过 |
| R1-S3 | 竖线形态不回归（:27-30） | `tests:66` | 绿，`location='北京·朝阳区'` | 过 |
| R2-S1 | 无区县时地点只写城市（:37-41） | `tests:138` | 字面用例绿；**Requirement 一般句在真实变体上不成立** → M1 | **打回** |
| R2-S2 | 公司信息行不得被当成城市（:43-46） | `tests:78` | 用例绿，但 **THEN 的 location 半句没有断言** → M3 | **打回** |
| R3-S1..S3 | 经验不限 / 实习 / 大专 不是城市（:53-66） | `tests:158` | 绿（`location is None`） | 过 |
| R3-Requirement 正文 | 兜底只允许在**公司名之上**取短词（:50） | — | 被 A2 / C1 违反 | **打回** |
| R4-S1 | 真实版式正例仍五字段非空（:74-77） | `tests:45` | 绿，`company_anchor='unresolved'`、`job_id==raw_hash` | 过 |
| R4-S2 | 广告文本仍被结构化拒绝（:79-83） | `tests:246` | 绿，`code` / `hint` / 无 `job` | 过 |
| R4-Requirement 正文 | **薪资只留原文**（:70-72） | — | 被 B1 / B2 违反（`'35K'`、`'20-35'`） | **打回** |

合计 10 个 Scenario：具名用例 10/10 存在；但其中 1 个（R2-S2）只测了半句，2 个 Requirement 的一般句在真实输入上失效。

## 三、Must fix（block 依据）

### M1 地点兜底会「造地点 / 丢城市 / 越界到公司名以下」

- 位置：`fd_recruitment_mcp/compat_entry.py:121-130`（`_pick_location`），根因两处：
  - `:123` `loc = next((tok for tok in meta if _is_location_line(tok)), None)` —— `meta` 来自 `:239 meta = _segments(lines[1:])`，**覆盖公司名以下全部行**（正文、工作地址段）。
  - `:127` `cands = [tok for tok in lines[1:company_idx] ...]` —— 硬编码「标题一定在 `lines[0]`」，但 `:166 _pick_title` 自己会跳过 `lines[:3]` 里的站点头（`_PAGE_HEADERS`，`:34`），两者对「标题在第几行」的假设不一致。

- 复现 A1（站点头 + 只写城市）。输入：
  ```
  BOSS直聘
  资深后端工程师
  20-35K
  北京
  1-3年
  本科
  星火数据
  职位描述
  1. 负责服务端研发。
  ```
  实际输出：`status=ok title='资深后端工程师' location='资深后端工程师'`。
  期望：`location == '北京'`（R2-S1 的同一条规则；`北京` 就在文本里）。HEAD 上同样输入 `location=None` —— 也就是说本补丁把「留空」变成了「写标题」。

- 复现 A2（城市在上、JD 自带工作地址段；BOSS 详情页极常见）。输入在上面的基础去掉站点头，并在正文末尾加：
  ```
  工作地址
  北京 朝阳区 望京SOHO
  ```
  实际输出：`location='朝阳区'`（城市被丢）。HEAD：`location=None`。
  这条同时违反 R3 正文「兜底只允许在公司名之上」——`朝阳区` 来自公司名以下。
  `design.md:29-32` 决策 2 写着「不扫公司名以下，所以『互联网』这类公司信息行的碎片不可能被取到」，**该不变量被 `:123` + `:239` 直接证伪**。

- 复现 C1（正文空格分词）。输入正文 `负责 南山区 商户拓展` → `location='南山区'`。HEAD：`None`。
  `proposal.md:57` 写着「已确认 `_is_location_line` 对切碎 token 的判定**不产生新假阳性**」——这条断言是错的，C1/A2 就是新假阳性。

- 最小修法（不引黑名单）：把 location/salary 的扫描窗口收成「标题之后、公司之前」的一段——
  `_pick_title` 返回 `(title, title_idx)`，然后 `head = lines[title_idx+1 : company_idx]`，
  `_pick_location` 的 `meta` 与 `lines` 都用 `head`（`extract_manual_paste:239/246` 同步）。
  这样 A1 的标题、A2 的工作地址段、C1 的正文都不在窗口里，`design.md` 决策 2 的不变量才成立。

- 补用例（每条都要能红）：A1 → `location == '北京'`；A2 → `location == '北京'`；C1 → `location is None`。

### M2 薪资被切碎成错值（不是留空，是写错）

- 位置：`compat_entry.py:96` `re.split(r"[|｜\s]+", line)`。切分发生在 `_is_salary_line` 之前，而薪资识别本身是**刻意容忍内部空格**的：`:64-69` 的 `_SALARY_RE` 到处是 `\s*`，`:104` 还额外 `token.replace(" ", "")`。

- 复现 B1：一行 `20 - 35K 深圳·南山区 3-5年 本科` → 实际 `salary_text='35K'`（区间下界被静默丢掉）。HEAD：`salary_text=None`。
- 复现 B2：一行 `20-35 万 / 年` → 实际 `salary_text='20-35'`（**单位 万/年 掉了**）。HEAD：`salary_text='20-35 万 / 年'`（原文保留）。
  这是明确的回归：R4 正文要求「薪资只留原文」，`'20-35'` 既不是原文，也不是空。

- 最小修法：切分前先整段试判——每个 `chunk` 先跑 `_is_salary_line(chunk)` / `_is_location_line(chunk)`，命中就整段收进 `out`，不命中再按空白切。这样
  `20 - 35K`（`replace(" ","")` 后 `20-35K` 命中）与 `20-35 万 / 年`（命中 `万\s*/\s*(年|月)`）都保留原文，
  而 `20-35K 深圳·南山区 3-5年 本科` 整段不命中、照旧切四段。

- 补用例：`test_salary_alternate_formats_kept_verbatim`（`tests:202-218`）现在只有 `15K-25K` / `20-35万/年` 两个**无空格**形态，加 `20 - 35K`、`20-35 万 / 年` 两条并断言全等原文。

### M3 场景判据只测了半句（R2-S2 的 location 没有判据）

- 位置：`tests/test_career_compat_entry.py:78-99`，断言只有 `:95 company_display_name`、`:96 company_anchor`、`:97-98 description`。**从头到尾没有读 `job["location"]`**，而 spec 该 Scenario 的 THEN 是「该行不进入 `location`，也不进入 `description`」两句。
- 负向对照（我实际跑的变异）：在 `/tmp/rev_mut` 副本把 `_pick_location` 改成「有『互联网』就返回 `'互联网'`」，即**故意让公司信息行冒充地点**，再跑
  `pytest tests/test_career_compat_entry.py::test_company_meta_line_after_brand_does_not_hijack_company -q` → `1 passed`。
  判据面对这个错误完全不响应，`tasks.md:55` 却把它记成「验证链走到判事那一环」。
- 修法：该用例补 `assert job["location"] == "上海·浦东新区"`；上面变异必须让它变红。

## 四、Should fix

### S1 design 的 Goal 1 与实现相反（整页压一行）

`design.md:18` 写「三种真实分隔符……与**整页压一行**共用一条解析路径」，`proposal.md` 的 Impact 又说单行粘贴不在范围内。实测：
`extract_manual_paste("资深后端工程师 20-35K 深圳·南山区 3-5年 本科 云帆科技 职位描述 负责服务端研发")`
→ `status='rejected' code='not_a_job_posting' missing_signals=['salary','location','company','description']`。
`tasks.md:63-66` 已如实登记这个残留，但 design 的 Goal 没改，读 design 的人会以为已支持。二选一：删掉 Goal 1 里的「整页压一行」，或把它明确写成非目标。

### S2 多出一个未申报的脏文件，且台账自相矛盾

- `git diff --numstat` 实际是 **3 个文件**：`compat_entry.py 22/4`、`career-wave1-compat-entry/tasks.md 13/0`、`test_career_compat_entry.py 104/5`。
- 多出来的是 `openspec/changes/career-wave1-compat-entry/tasks.md:16-28`（另一个 change 的台账），而本 change 的 `tasks.md:59-60` 写「改动面：2 个文件」，`tasks.md:82` 又写「不回改 `career-wave1-compat-entry/tasks.md`（他人台账）」——**文件被改了，台账说没改**。
- 内容也带已知错数：`career-wave1-compat-entry/tasks.md:24` 写「回退 `_pick_location` … 共 **5 failed**」，而本 change `tasks.md:81` 自己更正过「5 failed 是三处全回退的数字」。同一组数字在两份台账里各说一套。
- `:28` 的「改动仅 2 文件（白名单内）」与 `git diff --numstat` 的 3 文件直接冲突。
- 处理：这份 hunk 要么归回 wave1 自己的回合并把数字改对，要么从本 change 的提交面里摘出去；无论哪种，`tasks.md:59-60` 的改动面要写成与实际一致。**Tide 按白名单提交时不要把这份未申报文件裹进去。**

### S3 城市与区之间用空格时只留区

输入 `深圳 南山区`（空格而非 `·`）→ `location='南山区'`，城市丢了；HEAD 为 `None`。
`朝阳区` / `南山区` 都是跨城重名的区名，单独存下来无法反推城市。这属于本 change 自己宣称支持的「空格分隔」家族，建议在 M1 收窗口后一并加用例（期望 `'深圳·南山区'` 或至少保留 `'深圳'`）。

## 五、Nice to have

- N1 `compat_entry.py:128` 用 `re.fullmatch(r"[一-龥]{2,10}", tok)`，而 `:76 _LOCATION_RE` 用 `[\u4e00-\u9fa5]{2,12}`。同一个字符类两种写法、两种长度上限，后续必然漂移；统一成一处常量。
- N2 `_segments(lines[1:])`（`:239`、`:182`）会把整段职位描述也切一遍。切完的正文 token 除了制造 M1/C1 这类假阳性没有任何消费者；收窗口（M1）后这段开销和风险一起消失。

## 六、三维结论与四约束

**① spec 一致性：BLOCK** —— M1（R2-S1 一般句、R3 正文）、M2（R4「薪资只留原文」）、M3（R2-S2 半句无判据）。

**② 代码质量：BLOCK** —— M1 / M2 都是「具体输入 → 错值」的必现缺陷，且都是相对 HEAD 的回归；不是风格问题。

**③ 工作区四约束（操作岗口径）**

| 约束 | 结果 | 证据 |
|---|---|---|
| 只改点名文件 | **FAIL** | 3 个文件脏，多出 `openspec/changes/career-wave1-compat-entry/tasks.md:16-28`，见 S2 |
| 未跑全量测试 | unknown | 台账自述未跑（`tasks.md:73`），无反向证据可查；本机 `tests/` 全量我也没有跑（8GB 规则） |
| 未合并 main | PASS | `git merge-base HEAD main` = main = `77e0bdf`；`git rev-list --count 7d1d4d4..HEAD` = 0；近期无新 merge commit |
| 未 commit | PASS | HEAD == 基线 `7d1d4d4`，基线之后 0 个 commit |

**工作区四条硬约束（审核岗口径）**

| 约束 | 结果 |
|---|---|
| 判据必须在真实数据上触发（有负向对照） | **部分** —— 三处回退矩阵可复现（2/9/7 failed），但 R2-S2 只有 description 半句有负向对照，location 半句变异仍绿（M3）；A1/A2/C1 三个新错值形态没有任何用例守护 |
| 验证链必须走到真正判定那一环 | **未到** —— `.github/workflows/test.yml` 只在 `push main` / `pull_request` 触发，本 change 未 commit 未 push，CI = `unknown`。本地绿测试不作为通过证据 |
| 闭环必须有探针与定时读者 | **N/A（须显式记 N/A，不算满足）** —— 本 change 只改纯解析函数，不写库、不接平台、无数据管道，没有可挂探针的写入面 |
| 抓数据必须走爬虫平台，不手搓 Job | **N/A** —— `compat_entry.py:11-12` 明确「不接平台、不登录、不爬、不批量」，本 change 无抓取动作 |

## 七、解除条件（下一轮实施按此收）

1. M1：location 扫描窗口收成「标题之后、公司之前」，`design.md` 决策 2 的不变量能被用例证明；补 A1 / A2 / C1 三条负向用例。
2. M2：薪资切分前先整段试判，`20 - 35K`、`20-35 万 / 年` 必须原样保留；补两条等值断言。
3. M3：`tests:78-99` 补 `location` 断言，并让「强制返回 `'互联网'`」的变异变红。
4. S1：design Goal 1 与 proposal 对齐（删「整页压一行」或改成非目标）。
5. S2：处理 `career-wave1-compat-entry/tasks.md:16-28` 的归属与错数，`tasks.md:59-60` 的改动面写成实际 3 文件或把文件摘出去。
6. 重跑：`/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py tests/test_sources.py -q`（当前 55 条，新增后条数会变），并贴 `git diff --numstat`。
7. CI 一栏保持在 gate 里记 `unknown`，直到真的 push 出 PR；不要用本地绿替代。

## 八、留痕

- `tide review-state bl-career-compat-paste-fixes--review --verdict fail --reasons "..."` 已执行（见回合正文返回值）。
- `fd-memory memory_write_page` **本会话未接入**，`tide/<wave>/review/<change>` 页未写成；需 tide/主理人侧代写或补接该 MCP。此处如实登记，不伪造。
