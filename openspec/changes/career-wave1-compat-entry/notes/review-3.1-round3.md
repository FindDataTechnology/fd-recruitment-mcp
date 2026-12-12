# 审核记录：career-wave1-compat-entry（3.1 review · 第三轮 / 6.1 重做后）

verdict: block

- 角色：tide-reviewer；卡片 `bl-career-wave1-compat-entry--3.1`（kind=review，gate=`review-tests`）
- 波次：`backlog-1797037311924-37spfb`；分支 `integrate/recruitment-boss`
- 基线 / HEAD：`50a01bfaa959bf5a0fc97026e9bcced519eb8a04`（两者相同；工作树无 tracked 改动）
- 审核对象：HEAD 最终文件内容（`compat_entry.py` / `tests/test_career_compat_entry.py` / change 四件套 / `notes/evidence-20261212/` 13 份 txt）
- `ocr` CLI 不存在 → 按 `ocr-code-review-delegate` 降级纪律逐文件读 diff/调用方，未声称跑过 ocr 管线
- 本文件只记证据：未改功能代码、未勾 tasks、未 commit、未合并

## 一、真跑过的命令与真实输出

| 命令 | 真实输出 |
|---|---|
| `python3 -m pytest tests/test_career_compat_entry.py -q`（gate 原样，harness 默认 PATH） | **88 passed in 0.15s**，rc=0 |
| `/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q` | **88 passed in 0.17s** |
| `/opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q` | **26 passed in 1.68s** |
| `openspec validate career-wave1-compat-entry --strict` | `Change 'career-wave1-compat-entry' is valid`（INFO：`skip_specs`，零 delta），rc=0 |
| `git diff --check` | rc=0 |
| CI `gh run view 48909754568` | head=`50a01bf`，`test (3.11)` / `test (3.12)` 均 **success** |
| `gh pr view 2` | state=MERGED，mergedAt=`2026-12-12T01:01:26Z`，mergeCommit=`37351ce` |
| `git merge-base --is-ancestor 50a01bf origin/main` | **YES** |
| `tide show bl-career-wave1-compat-entry--3.1` | `task.created` = `01:01:51`（比 PR #2 合并晚 25 秒） |

负向对照（`/tmp/review-probe/g61*` 的 `git archive 50a01bf` 副本；主线文件未动）：

| 注入 | 复跑 | 与 6.1 声称是否一致 |
|---|---|---|
| R1 去掉 `_pick_location` 客户行城市扫描 | **8 failed / 80 passed**（job2/job3 × full/main） | 一致（8 failed） |
| R2 去掉 `_is_candidate_company_line` 的技能词守卫 | **2 failed / 86 passed**（skill-only + jd_only） | 一致（2 failed） |
| R3 去掉 `_clean_lines` 的页面尾部截断 | **6 failed / 82 passed**（job1/job2/job3 × full/main） | 一致（6 failed） |
| R4 证据目录多塞一份未消费 `job5_main.txt` | **1 failed**（点名 job5_main.txt） | 一致（1 failed） |
| R5 别名 `boss_job_detail_live.txt` 换内容 | **1 failed**（同 sha 前提失效） | 一致（1 failed） |

结论：6.1 报的 88 passed 与 R1–R5 红绿矩阵是真的，未发现伪造。打回不是 gate 红，而是 gate 没有覆盖的新复现输入。

## 二、spec 一致性对拍

契约来源：本 change 的 `.openspec.yaml` 声明 `skip_specs: true`，无 `specs/` delta；取 proposal「归一化最小集」+ 上游 `career-compat-paste-fixes/specs/career-manual-paste-extraction/spec.md` 四条 Requirement（本 change 是它的下游）。

| # | Requirement / Scenario | 具名用例 / 实跑 | 判定 |
|---|---|---|---|
| P1 | 元信息竖线/制表符/空格三形态 | `test_whitespace_joined_meta_line_extracts_fields[2]`、`test_spaced_salary_kept_verbatim[2]`、`test_manual_paste_compact_meta_line_extracts_five_fields` | 过 |
| P2 | 只写城市的版式取出城市 | `test_city_only_location_not_dropped`、`test_site_header_with_city_only_location_not_dropped` | 过 |
| P3 | 地点兜底不得凭空造地点（经验/学历/用工标签） | `test_location_fallback_never_invents_a_location[3]`、`test_experience_forms_never_become_location[8]` | 过（但 `不需要融资`/`天使轮` 仍可冒充地点，见 S3） |
| P4 | 修补不得改变既有契约（薪资原文、面议 null、品牌 unresolved、广告拒绝） | 薪资/面议/广告/路径三态/`sources.py` deprecated 全绿 | 过 |
| P5 | JobPosting schema 不扩字段 | `models.py` 不在 diff；`M.JobPosting(**job)` 全页通过 | 过 |
| P6 | 1.3 路径建议三态 + 理由 + 非 bool 防御 | `paths.py` 5 条用例绿 | 过 |
| P7 | 2.1 旧抽取器标 deprecated、行为不变 | `sources.py:129` 首行 DEPRECATED；`test_sources.py` 26 passed | 过 |
| P8 | 1.1 五字段正例 + 锚 unresolved | job1/job4 × full/main 过；job1_jd_only 结构化拒绝；job2/job3 城市深圳 | 过 |
| P9 | M2' 页脚/法务/SEO 不进 description | job1/job2/job3 × full/main 的页脚断言绿 | 过（但新引入 footer 子串误截，见 M1） |

## 三、Must fix（block 依据，均带真实输入）

### M1 页脚子串过宽：合法 JD 提到「违法和不良信息举报」/「Copyright」时整个正文被截掉（数据丢失）

- 位置：`fd_recruitment_mcp/compat_entry.py:88-90`（`_FOOTER_SUBSTR` 裸子串）、`:207`（`_is_footer_start` 任意行命中）、`:226-230`（`_clean_lines` 整段截断）、`:733`（description 拼接）
- 复现 A（真实岗位类：内容安全运营，JD 首条即「负责违法和不良信息举报的受理与研判」）：
  `status=ok`，`description='职位描述'` —— 标题下的整段 JD 全丢。
- 复现 B（真实岗位类：版权法务，JD 含「Copyright 合规」）：
  `status=ok`，`description='职位描述'` —— 同样全丢。
- 根因：marker 是 `"违法和不良信息举报"` / `"Copyright"`，不是页脚限定短语（真实页脚是 `违法和不良信息举报邮箱/未成年人举报渠道 jubao@kanzhun.com` 与 `Copyright © 2026 BOSS直聘京ICP备…`）。
- 后果：`description` 非空，五字段 gate 仍绿；下游拿到的是一条没有 JD 内容的岗位。
- 最小修法：marker 收窄为 `举报邮箱` / `jubao@kanzhun.com` / `Copyright ©` / `京ICP备` / `页面更新时间`；或只在页尾锚点（`竞争力分析` 之后 / 最后 N 行）截断。补一条「JD 含『违法和不良信息举报』仍保留正文」的负向用例。
- 复跑：`/opt/homebrew/bin/python3 /tmp/review-probe/probe_review3.py` → `content_moderation_jd` / `copyright_jd` 两行。

### M2 真实证据 11/13 份的 description 尾部带招聘者卡（数据污染，且是 6.1 自认未收口项）

- 位置：`fd_recruitment_mcp/compat_entry.py:50-56`（`_CHROME_LINES` 无招聘者卡）、`:733`（description 拼接）；`tests/test_career_compat_entry.py:905` 只断言页脚 marker，没有招聘者卡断言。
- 真实输入：`notes/evidence-20261212/job1_main.txt` 尾部 → `description` 末四行 `彭巍巍 / 刚刚活跃 / 一能充电 / 产品研发经理`；`job2_main.txt` → `谷女士 / 科锐国际 / 猎头顾问`；`job4_main.txt` → `张涉 / 今日活跃 / 深圳泓森绿色科技 / 招聘者`。
- 复跑：同一 probe → `recruiter-card polluted: 11 file(s)`（13 份 txt 中 11 份；2 份是 job1 的别名，同内容）。
- 后果：`description` 里出现招聘者姓名、招聘者头衔与公司名；下游把「产品研发经理/猎头顾问」误读成岗位或把招聘者当雇主，与 M2' 同类。
- 修法：把招聘者卡起点纳入 `_clean_lines` 的尾部锚点（`刚刚活跃`/`今日活跃`/`招聘者`/`猎头顾问`，或「人物名 + 活跃行」配对），补两条真页断言（job1/job2 各一条）。

## 四、Should fix

### S1 地点兜底仍可把融资阶段/行业词当城市

- 位置：`compat_entry.py:385-389`（`cands` 只筛「纯中文 2-10 字」，不排 `_STAGE_LINE_RE` / `_BLOCK_INDUSTRY_TOKENS`）。
- 复现：`高级后端工程师 / 20-40K / 3-5年 / 本科 / 不需要融资 / 星火数据 / 职位描述` → `location='不需要融资'`；`天使轮` → `'天使轮'`。
- 违反：上游 spec「地点兜底不得凭空造地点」的意图（纯中文短词 ≠ 城市）。
- 修法：兜底改用 `_is_bare_city`，并在其中补 `_STAGE_LINE_RE` 排除。

### S2 公司候选用 `_COMPANY_HINTS` 裸子串，行业词可冒充公司

- 位置：`compat_entry.py:403-417`（`_is_candidate_company_line` 不排 `_BLOCK_INDUSTRY_TOKENS`）、`:524-535`（`_looks_like_company` 的 `any(h in line for h in _COMPANY_HINTS)`）。
- 复现：`高级后端工程师 / 20-40K / 3-5年 / 本科 / 互联网 / 星火数据 / 职位描述` → `company_display_name='互联网'`，真公司 `星火数据` 被跳过；`其他新能源` → `'其他新能源'`。
- 修法：`_is_candidate_company_line` 加 `_BLOCK_INDUSTRY_TOKENS` 排除（含后缀/包含匹配）；公司块路径已有该守卫，上方扫描路径没有。

### S3 纯 ASCII 品牌被当技能标签：公司丢失且品牌漏进 description

- 位置：`compat_entry.py:100`（`_ASCII_TOKEN_RE`）、`:235-250`（`_is_skill_tag_line` 把所有纯 ASCII token 当技能标签）、`:403-407`（公司候选直接排除）。
- 复现：`高级后端工程师 / 20-40K / 北京·朝阳区 / 3-5年 / 本科 / IBM / 职位描述` → `company_display_name=None`，`description='IBM\n职位描述\n1. 负责服务端研发。'`。BOSS 上 IBM/SAP/Oracle 等纯 ASCII 品牌是真实公司页。
- 修法：ASCII token 只有在 JD-only 形态或紧跟薪资/地点/标签锚点时才当技能标签；公司位的 ASCII 品牌保留为 `company_display_name`（`anchor=unresolved`）。

### S4 正文切片把「工作地址」段与无公司名的「公司信息」块带进 description

- 位置：`compat_entry.py:712-732`（block_used=None 与 head_before/head_after 分支）。
- 复现 A：`资深后端工程师 / 20-35K / 北京 / 1-3年 / 本科 / 星火数据 / 职位描述 / 1. 负责服务端研发。 / 工作地址 / 北京 朝阳区 望京SOHO` → `description` 含 `工作地址\n北京 朝阳区 望京SOHO`。
- 复现 B：`高级后端工程师 / 20-40K / 深圳·南山区 / 3-5年 / 本科 / 公司信息 / 互联网 / 不需要融资 / 100-499人 / 职位描述 / 1. 负责服务端研发。` → `description` 以 `公司信息\n互联网\n不需要融资\n100-499人\n职位描述` 开头。
- 修法：正文切片在 `工作地址` / `公司信息` 等页面段前截断；`block_used=None` 且块在正文上方时，从块后的第一个正文标题起。

## 五、Nice to have

- `compat_entry.py:390` `end = window_end if window_end >= start else len(lines)` 仍是死分支（上一轮 N1 未收）；两个调用点都保证 `window_end >= start`，但一旦有调用点传小窗就退回全文扫描。
- `tests/test_career_compat_entry.py:461-465` 的 `_EVIDENCE_HITS[0]` 跨 change 目录取第一个匹配，目录一多会静默指向别处；建议精确路径 + `assert path.exists()`。

## 六、四约束

### 卡片口径

| 约束 | 结果 | 证据 |
|---|---|---|
| 只改点名文件 | **PASS** | `50a01bf` 只动 `compat_entry.py` + `tests/test_career_compat_entry.py` + `tasks.md` + notes；`203334a` 同；`981a040` 加 `notes/evidence-20261212/` 与 verify notes（证据，非功能码）；`server.py` / `models.py` / `store.py` 0 diff |
| 未跑全量测试 | **PASS（按约束）** | 实施岗笔记只有单文件 + `test_sources.py`；全量跑在 CI，不在实施岗本地 |
| 未合并 main | **违反** | `git merge-base --is-ancestor 50a01bf origin/main` → YES；PR #2 state=MERGED，mergedAt=`2026-12-12T01:01:26Z`；review 卡 `task.created`=`01:01:51`，**先合后审** |
| 未 commit | **违反** | `973d5e9` / `981a040` / `50a01bf` 的 author=`B3-agent`（`git show -s --format='%h %an'`）；`203334a` 是 tide-collector。`integrate/recruitment-boss` 与 origin 同 `50a01bf` |

### 审核岗四条硬约束

| 约束 | 结果 |
|---|---|
| 判据必须在真实数据上触发（有负向对照） | **PASS**：88 用例、8 份真页、R1–R5 负向对照全复现 |
| 验证链必须走到真正判定那一环 | **PASS**：CI run 48909754568，head `50a01bf`，`test (3.11)`/`test (3.12)` success（不是「提交在祖先链」） |
| 闭环必须有探针与定时读者 | **N/A（显式记 N/A，不算满足）**：纯解析函数，不写库、不接平台、无数据管道 |
| 抓数据必须走爬虫平台，不手搓 Job | **N/A**：证据由 verifier 用浏览器登录态一次性抓取，未新增 Job/调度；不是本 change 的批量抓取 |

## 七、三维结论

- **① spec 一致性：PASS** —— P1–P9 的具名 Scenario 全部对拍通过；description 内容缺口记在代码质量维（M1/M2/S4），不拿 spec 维替代。
- **② 代码质量：BLOCK** —— M1 是「真实岗位类输入 → 正文全丢」的数据丢失；M2 是 11/13 真实证据的 description 污染；S1–S4 是同一类「页面元信息冒充字段」的未收口分支。
- **③ 四约束：BLOCK** —— 未合并 main、未 commit 双双违反；验证链（CI）与真实数据判据这两项达标。

## 八、解除条件

1. M1：`_FOOTER_SUBSTR` 收窄为页脚限定短语或只在页尾锚点后截断；补一条「JD 含『违法和不良信息举报』仍保留正文」的负向用例（当前 `test_real_boss_description_stops_before_page_footer` 只断言页脚不出现，无法防误截）。
2. M2：招聘者卡纳入尾部锚点；补 job1/job2 两条真页断言（description 不含「招聘者/猎头顾问/刚刚活跃/今日活跃」）。
3. S1–S4：按上文最小修法补守卫与用例；每条至少一条能红的输入。
4. 流程：PR #2 已 MERGED，无法回滚；需调度岗/主理人在下一 change 纠正「先 review 后 merge」的顺序，并停止实施岗手动 commit（`973d5e9`/`981a040`/`50a01bf` 的 author 是 `B3-agent`）。
5. 重跑 `python3 -m pytest tests/test_career_compat_entry.py -q`、`tests/test_sources.py -q`、`openspec validate ... --strict`，贴真实输出与 `git diff --numstat`。

## 九、留痕

- `tide review-state bl-career-wave1-compat-entry--3.1 --verdict fail --reasons "..." --db /Users/chengsishi/.facet/tide.db` 已执行（返回值见回合正文）。
- `fd-memory` 的 `memory_write_page` 本会话未接入（`tool_search` 无该工具、本机无 fd-memory 可执行文件），按前两轮同一处置如实登记，不伪造；台账以 `tide review-state`（`wave_reviews`，admit 读取源）为准。
