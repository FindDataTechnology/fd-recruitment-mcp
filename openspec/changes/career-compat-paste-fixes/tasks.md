# 任务：career-compat-paste-fixes

> 来源：`career-wave1-compat-entry` reviewer 轮的 22 行修补存档（本仓无 `notes/reviewer-pollution-*.md`，
> 存档事实从工作树中未提交的补丁（`git diff -- fd_recruitment_mcp/compat_entry.py` = +22/−4）与
> 该 change `tasks.md` 1.1 的「复跑补强（第三轮）」条目重建）。本轮把它正式立账、补齐用例并逐条验红绿。
> 本轮**不 commit**（操作岗要求：Tide 在闸门后统一提交白名单文件）。

- [x] 1.1 元信息分隔符：`_segments` 从只认竖线扩为「竖线或任意空白串」，空格 / 制表符两种真实复制形态共用一条解析路径 — **verify**: `python3 -m pytest tests/test_career_compat_entry.py -q`
  - 改动：`fd_recruitment_mcp/compat_entry.py:96` `re.split(r"[|｜]", line)` → `re.split(r"[|｜\s]+", line)`；
    docstring（`:89-92`）写明「浏览器复制的分隔符不固定（竖线 / 制表符 / 空格）」。
  - 用例：`tests/test_career_compat_entry.py:118-135 ::test_whitespace_joined_meta_line_extracts_fields[2]`
    （`20-35K 深圳·南山区 3-5年 本科` 与制表符版各一条）断言 `salary_text == "20-35K"`、`location == "深圳·南山区"`。
  - 红：在 `/tmp` 副本把分隔符回退成 `[|｜]` → **2 failed, 27 passed**，两条失败点均为
    `assert job["salary_text"] == "20-35K"` → `assert None == '20-35K'`。
  - 绿：恢复后同命令 → **29 passed in 0.13s**。
  - 竖线不回归：`:66 ::test_manual_paste_compact_meta_line_extracts_five_fields`（`北京·朝阳区 | 5-10年 | 本科`）仍绿。

- [x] 1.2 只写城市的地点：新增 `_pick_location(meta, lines, company_idx)`——先取 meta 命中「城市·区」，未命中时在**公司名之上**取第一个纯中文 2–10 字短词 — **verify**: `python3 -m pytest tests/test_career_compat_entry.py -q`
  - 改动：`fd_recruitment_mcp/compat_entry.py:121-130` 新增 `_pick_location`；调用点 `:246`
    `location = _pick_location(meta, lines, company_idx)`（原为 `next((tok for tok in meta if _is_location_line(tok)), None)`）。
  - 用例：`:138-155 ::test_city_only_location_not_dropped`——版式 职位名 / `15-25K` / `北京` / `1-3年` / `本科` / 公司 / 岗位职责
    → `location == "北京"` 且 5 字段非空、`M.JobPosting(**job)` 可构造。
  - 红：副本里删掉 `_pick_location` 并恢复旧内联 `next(...)` → **1 failed**（21 条用例的旧口径）/
    **9 failed**（29 条用例口径：只写城市 1 + 新形态 with_city 断言 8），失败点为
    `assert job["location"] == "北京"` → `assert None == '北京'`。
  - 绿：恢复后 **29 passed**。
  - 宁缺不假未破坏：`:158-170 ::test_location_fallback_never_invents_a_location[3]`（`经验不限` / `大专` / `实习`）断言 `location is None`。

- [x] 1.3 经验 / 用工性质形态：扩 `_EXPERIENCE_RE` 认「不限 / 应届(生) / 在校/应届 / 在校生 / 实习 / 全职 / 兼职 / N年以内」，并给每种新形态补一条守护 — **verify**: `python3 -m pytest tests/test_career_compat_entry.py -q`
  - 改动：`fd_recruitment_mcp/compat_entry.py:73-75`
    `r"^(?:经验)?(?:\d+(?:-\d+)?年(?:以上|以内)?|不限)$|^(?:应届生?|在校/应届|在校生|实习|全职|兼职)$"`。
    该谓词的两个真实消费者：`_is_location_line`（`:114` 排除标签行）与 `_looks_like_company`（`:154` 排除标签行）——
    不是为测试单开的旁路。
  - 用例：`tests/test_career_compat_entry.py:173-199 ::test_experience_forms_never_become_location[8]`
    （`不限 / 应届 / 应届生 / 在校/应届 / 在校生 / 全职 / 兼职 / 3年以内`）。每条两断言：
    无城市时 `location is None`（不得冒充地点）；有城市（`北京`）时 `location == "北京"`（标签不得吃掉地点位）。
  - 红：副本里把 `_EXPERIENCE_RE` 回退成 `^(?:经验)?\d+(?:-\d+)?年(?:以上)?$` →
    **7 failed, 22 passed**，失败点 `应届 / 应届生 / 在校生 / 全职 / 兼职`（新用例 5 条）
    + `经验不限 / 实习`（旧守护 2 条）；`不限` 仍绿（`_EDUCATION` 本就含它）、`在校/应届` 仍绿（含 `/` 不满足纯中文）、
    `3年以内` 仍绿（含数字）——如实记录，不夸大区分力。
  - 绿：恢复后 **29 passed**。
  - 形态实测（同一函数直调）：12 种标签（含 `5-10年` / `1-3年`）在无城市版式下 `status=ok` 且 `location=None`。

- [x] 1.4 verify：strict 校验 + 受影响单文件测试 + 红绿矩阵 + 残留登记 — **verify**: `openspec validate "career-compat-paste-fixes" --strict` + pytest
  - `openspec context --json` → `root.path=/Users/chengsishi/finddata/fd-recruitment-mcp`；
    `openspec validate "career-compat-paste-fixes" --strict` → **`Change 'career-compat-paste-fixes' is valid`**（rc=0）。
  - 操作岗判据原样复跑：`python3 -m pytest tests/test_career_compat_entry.py tests/test_sources.py -q`
    → **55 passed in 1.70s**（compat 29 + sources 26；基线 41 = 15 + 26，本轮 +14 条）。
  - 红绿矩阵（`/tmp/redcheck` 副本，逐处回退后恢复，主线文件未动）：单回退 `_EXPERIENCE_RE` **7 failed**、
    单回退分隔符 **2 failed**、单回退 `_pick_location` **9 failed**、三处全回退 **11 failed / 18 passed**。
  - spec 场景 → 用例对拍（10 个 Scenario 全部有具名用例，验证链走到判事那一环）：
    `空格连接元信息行`→`::test_whitespace_joined_meta_line_extracts_fields[空格]`；
    `制表符连接元信息行`→同用例 `[制表符]`；`竖线形态不回归`→`::test_manual_paste_compact_meta_line_extracts_five_fields`；
    `无区县时地点只写城市`→`::test_city_only_location_not_dropped`；
    `公司信息行不得被当成城市`→`::test_company_meta_line_after_brand_does_not_hijack_company`；
    `经验不限不是城市`/`实习不是城市`/`学历标签不是城市`→`::test_location_fallback_never_invents_a_location[3]`；
    `真实版式正例仍然五字段非空`→`::test_manual_paste_real_boss_page_extracts_five_fields`；
    `广告文本仍被结构化拒绝`→`::test_ad_text_rejected_with_code_and_no_fake_job`。
  - `git diff --check` → rc=0。改动面：`fd_recruitment_mcp/compat_entry.py` +22/−4、
    `tests/test_career_compat_entry.py` +104/−5（含上一轮存档用例与本轮注释记录）；**未 commit**（按操作岗要求）。
  - `JobPosting` schema 未改、`sources.extract_boss_paste` 未改、`server._draft_from` 未接线（簇外，未改）。
  - **残留（如实登记，不在本 change）**：
    1. 整页被压成**单行**的粘贴仍被结构化拒绝——
       `extract_manual_paste("资深后端工程师 20-35K 深圳·南山区 3-5年 本科 云帆科技 职位描述 负责服务端研发")`
       → `status=rejected`、`code=not_a_job_posting`、`missing_signals=['salary','location','company','description']`。
       要支持它需要行重建启发式，属新判据面，另立卡；本 change 不宣称覆盖该形态。
    2. 地点兜底的**已知限制**（构造样本实测，非真实粘贴）：`30-60K` 下紧跟 `五险一金` / `周末双休`
       且无真实城市时 → `location` 取到该词（`'五险一金'` / `'周末双休'`）；有真实城市（`上海`）时不误取。
       修它需要城市白名单或标签黑名单（与 design 决策 3 相反），本 change 不改，写进 design 风险 2。
    3. `_pick_company` 的既有限制（**非本补丁引入**，HEAD 同样行为）：公司名之上有含提示词的部门行
       （「技术部」含「技术」）会被当成公司名 → `company_display_name='技术部'`。未修。
  - 未验到的一环：CI（`.github/workflows/test.yml`）——本轮不 commit、不 push，判事环未跑到，记 **unknown**；
    本机未跑全量测试（8GB 机器，规则禁止），全量交 CI。

## 注意

- `design.md` 决策 3 解释了「扩 `_EXPERIENCE_RE` 而不是在兜底里加黑名单」：该谓词有两个真实消费者
  （地点排除、公司名排除），黑名单会把同一概念写两处。
- `design.md` 风险 2 承认兜底的近似：公司名之上若有**非地点**的中文短词（部门名 / 福利词）会被误取为地点；
  只影响一个字段，不让解析失败，真实 fixture 与 17 种压测形态未触发。
- 上一轮存档里「回退 `_pick_location` → 5 failed」的数字不准确（那是三处全回退的数字）；
  已在 `tests/test_career_compat_entry.py` 末尾验证记录块里更正，不回改 `career-wave1-compat-entry/tasks.md`（他人台账）。
