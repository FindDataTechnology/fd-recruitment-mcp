# 审核记录：career-wave1-compat-entry（3.1 review · 第四轮 / 7.1 重做后）

verdict: **block**

- 角色：tide-reviewer；卡片 `bl-career-wave1-compat-entry--3.1`（kind=review，gate=`review-tests`）
- 波次：`backlog-1797038859805-551cl5`；分支 `integrate/recruitment-boss`
- 基线 / HEAD：`f008854c2e647ceedd8b3ac4dc0d7adb55677f34`（PR #3 merge commit `00321ad`，
  mergedAt `2026-12-12T01:27:20Z`；本 review 卡 `task.created` = `01:27:39Z`）
- 审核对象：HEAD 最终文件内容（`compat_entry.py` / `tests/test_career_compat_entry.py` /
  proposal + tasks + `.openspec.yaml` / `notes/evidence-20261212/` 13 份真页 txt）
- `ocr` CLI 不存在 → 按 `ocr-code-review-delegate` 降级纪律逐文件读 diff 与调用方，未声称跑过 ocr 管线
- 本文件只记证据：未改功能代码、未勾 tasks、未 commit、未合并

## 一、真跑过的命令与真实输出

| 命令 | 真实输出 |
|---|---|
| `python3 -m pytest tests/test_career_compat_entry.py -q`（gate 原样） | **111 passed in 0.20s**，rc=0 |
| `/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q` | **111 passed in 0.20s** |
| `python3 -m pytest tests/test_sources.py -q` | **26 passed in 1.65s** |
| `openspec validate career-wave1-compat-entry --strict` | `Change ... is valid`（INFO：`skip_specs`，零 delta） |
| `gh run view 48912826494` | head=`f008854`，conclusion=**success**，`test (3.11)` / `test (3.12)` 均 success |
| `git merge-base --is-ancestor f008854 origin/main` | **YES**（`origin/main` = `00321ad`） |
| 负向对照：`3a18ac7:compat_entry.py` + `f008854` 测试（/tmp 副本） | **19 failed / 92 passed**（与 7.1 记录一致） |
| 逐守卫回退矩阵（/tmp 副本，恢复后 111 passed） | R1 2 failed、R2 10、R3 2、R4 2、R5 1、R6 1、R8 1、R10 1（与 7.1 记录一致） |
| 13 份证据逐条跑 `extract_manual_paste` | job1/job4 五字段非空；job2/job3 `location='深圳'`、company null；footer/招聘者卡命中 **0** |

## 二、spec 一致性对拍

契约来源：`.openspec.yaml` 声明 `skip_specs: true`，无 delta；取 proposal「归一化最小集」+
上游 `career-compat-paste-fixes/specs/career-manual-paste-extraction/spec.md` 四条 Requirement。

| # | Requirement / Scenario | 具名用例 / 实跑 | 判定 |
|---|---|---|---|
| P1 | 元信息竖线 / 制表符 / 空格三形态 | `test_whitespace_joined_meta_line_extracts_fields[0..2]`、`test_spaced_salary_kept_verbatim`、`test_manual_paste_compact_meta_line_extracts_five_fields` | 过 |
| P2 | 只写城市的版式取出城市 | `test_city_only_location_not_dropped`、`test_site_header_with_city_only_location_not_dropped` | 过 |
| P3 | 地点兜底不得凭空造地点（经验 / 学历 / 用工标签） | `test_location_fallback_never_invents_a_location[3]`、`test_experience_forms_never_become_location[8]`、`test_location_fallback_never_picks_financing_stage[2]` | 过（`五险一金` 类福利单词见 S3） |
| P4 | 修补不得改变既有契约（薪资原文 / 面议 null / 品牌 unresolved / 广告拒绝） | 薪资、面议、广告三例、路径三态、`sources.py` deprecated 全绿 | 过 |
| P5 | JobPosting schema 不扩字段 | `models.py` 不在本 change 任何提交的改动内；`tests/test_sources.py` 绿 | 过 |
| P6 | 1.3 路径建议三态 + 理由 + 非 bool 防御 | `paths.py` 5 条用例 | 过 |
| P7 | 2.1 旧抽取器标 deprecated、行为不变 | `sources.py:129` 首行 DEPRECATED；`tests/test_sources.py` 26 passed | 过 |
| P8 | 1.1 真实页五字段 + 品牌锚 unresolved | job1/job4 × full/main 过；job1_jd_only 结构化拒绝；job2/job3 城市深圳 | 过 |

## 三、Must fix（block 依据，真实输入 → 错误结果）

### M1 页脚判据仍能在合法 JD 行上整段截断正文（round3 M1 未收口）

- 位置：`fd_recruitment_mcp/compat_entry.py:109-112`（`_FOOTER_SUBSTR` 仍收裸 `京ICP`）、
  `:116`（`_FOOTER_SHAPE_RE` 仍收裸 `京ICP` / `备案`）、`:241-253`（任意行命中即判页脚）、
  `:297-329`（`_clean_lines` 从命中行整段截断）、`:883`（`description` 只拼剩余行）
- 复现 A（合规/备案岗的真实 JD 句）：`1. 负责公司京ICP备案与增值电信业务许可证办理；`
  → `status=ok`、`description='职位描述'`（该 bullet 及其后全部正文丢失）。
- 复现 B：`1. 负责产品 ICP 备案、违法和不良信息举报的对接与处理；`
  → 同样 `description='职位描述'`（`违法和不良信息举报` 是弱标记，`备案` 被当页脚形状）。
- 复现 C：`1. 负责对接京ICP备案系统，维护备案信息；` → 同样整段丢失。
- 根因：round3 解除条件写的是「收窄为 `举报邮箱` / `jubao@kanzhun.com` / `Copyright ©` /
  `京ICP备` / `页面更新时间`」，实现保留了 `京ICP` 并把裸 `备案` 加进形状表；两者都能出现在
  ICP 备案岗/内容合规岗的 JD 正文里。
- 后果：`description` 非空（只剩小节标题），五字段 gate 仍绿；下游拿到一条没有 JD 的岗位。
- 最小修法：`_FOOTER_SUBSTR` 的 `京ICP` → `京ICP备` / `京ICP证`；`_FOOTER_SHAPE_RE` 的
  `京ICP|备案` → `京ICP备|京ICP证|备案号`；补两条「JD 含京ICP备案 / ICP 备案+举报词仍保留正文」用例。
- 复跑：`python3 /tmp/tide-review/probe_footer5.py` → `A_icp_beian_plus_weak` /
  `A2_jingicp_beian` / `A6_jingicp_mid_sentence` 三行均为 `desc='职位描述'`；
  对照 `A5_weak_only` 正文保留。

## 四、Should fix

### S1 招聘者卡 20 字上限 + 回溯 4 行：长公司名的真实卡形态会残留人物名/公司

- 位置：`compat_entry.py:262-284`（`_is_recruiter_card_part` 的 `len(compact) > 20`）、
  `:288-294`（`_RECRUITER_CARD_LOOKBACK = 4`）
- 复现（job2/job3 的「人物 / 公司 / · / 头衔」无活跃行形态，公司名 22 字）：
  `谷女士 / 新疆生产建设兵团建设工程（集团）有限责任公司 / · / 猎头顾问`
  → `description` 末尾 = `谷女士\n新疆生产建设兵团建设工程（集团）有限责任公司`（名片残留）。
  同一输入把公司换成「科锐国际」→ 正文干净（区分力对照）。
- 最小修法：名片回溯允许跨过「公司位」一行不受 20 字限制，或按 `·` 分隔的卡形态识别；
  补一条长公司名真页/构造用例。

### S2 公司信息块内的纯 ASCII 品牌丢公司

- 位置：`compat_entry.py:676`（`_pick_block_company` 调 `_is_candidate_company_line(line)`，
  未传 `following`）、`:516-529`（`_is_company_slot_ascii_brand` 需要 `following`）
- 复现：`职位描述 / 1. … / 公司信息 / IBM / 互联网 / 不需要融资 / 100-499人`
  → `company_display_name=None`（S3 用例只覆盖正文上方公司位，未覆盖块内）。
- 最小修法：块内品牌兜底把 `lines[idx+1]` 作为 `following` 传入，或 `idx == block+1` 时
  允许 ASCII 品牌；补一条块内 IBM 用例。

### S3 地点兜底可把福利单词当城市（真实页有地点行时不触发）

- 位置：`compat_entry.py:433-452`（`_is_bare_city` 只排小节/行业/融资/标签/薪资/公司信息）
- 复现：`高级后端工程师 / 20-40K / 五险一金 / 星火数据 / 职位描述 / 1. …` →
  `location='五险一金'`（无独立地点行时）。
- 最小修法：`_is_bare_city` 加 `_BENEFIT_TOKENS` 排除；补一条用例。

## 五、四约束

| 约束 | 结果 | 证据 |
|---|---|---|
| 只改点名文件 | **PASS** | `f008854` 只动 `compat_entry.py` + `tests/test_career_compat_entry.py` + `tasks.md` + 3 份 verify notes；`models.py` / `server.py` / `store.py` 0 diff；本 change 各提交均在 tasks.yaml 白名单内 |
| 未跑全量测试 | **PASS（按约束）** | 实施岗只跑单文件 + `tests/test_sources.py`；全量只在 CI |
| 未合并 main | **违反（继承）** | `git merge-base --is-ancestor f008854 origin/main` → YES；PR #3 mergedAt=`01:27:20Z`，review 卡 created=`01:27:39Z`（先合后审，round2/3 已记，无法回滚） |
| 未 commit | **违反（继承）** | `f008854` author=`B3-agent <agent@finddata.tech>`（非 tide-collector） |

审核岗四条硬约束：

| 约束 | 结果 |
|---|---|
| 判据必须在真实数据上触发（有负向对照） | **PASS**：13 份真页证据；19 failed/92 passed 修前红；R1/R2/R3/R4/R5/R6/R8/R10 逐守卫回退均红，恢复 111 green |
| 验证链必须走到真正判定那一环 | **PASS**：CI run 48912826494，head `f008854`，`test (3.11)`/`test (3.12)` success（不是「提交在祖先链」） |
| 闭环必须有探针与定时读者 | **N/A**：纯解析函数，不写库、不接平台、无数据管道 |
| 抓数据必须走爬虫平台，不手搓 Job | **N/A**：证据由 verifier 用浏览器登录态一次性抓取，未新增 Job/调度 |

## 六、三维结论

- **① spec 一致性：PASS** —— P1–P8 具名 Scenario 全部对拍通过；`skip_specs` 零 delta 经 strict 接受。
- **② 代码质量：BLOCK** —— M1 是「真实岗位类 JD → 整段正文丢失」的数据丢失，round3 M1 的解除条件未真正收口；
  S1/S2/S3 是同一「页面铬/版式词冒充字段」族的未收口分支。
- **③ 四约束：部分** —— 只改点名文件、未跑全量测试 PASS；未合并 main、未 commit 违反（继承，非本轮可修）。

## 七、解除条件

1. M1：`京ICP` → `京ICP备` / `京ICP证`（`_FOOTER_SUBSTR` 与 `_FOOTER_SHAPE_RE` 两处）；裸 `备案` → `备案号`；
   补两条 JD 含「京ICP备案」/「ICP 备案 + 违法和不良信息举报」仍保留正文的用例；复跑 gate 111+。
2. S1/S2/S3 按上文最小修法补守卫与用例（至少一条能红）。
3. 重跑 `python3 -m pytest tests/test_career_compat_entry.py -q`、`tests/test_sources.py -q`、
   `openspec validate ... --strict`，贴真实输出与 `git diff --numstat`。
4. 流程：PR #3 已 MERGED、无法回滚；「先合后审」与实施岗手动 commit 由调度岗/主理人在下一 change 纠正，
   不作为本轮代码修复项重复要求。

## 八、留痕

- 台账：`tide review-state bl-career-wave1-compat-entry--3.1 --verdict fail --reasons "..." --db /Users/chengsishi/.facet/tide.db`
  已执行（exit code 见回合正文）。
- `fd-memory` 的 `memory_write_page` 本会话未接入（`tool_search` 无该工具），按前两轮同一处置如实登记，
  不伪造；admit 读取的 `wave_reviews` 以 `tide review-state` 写入行为准。
