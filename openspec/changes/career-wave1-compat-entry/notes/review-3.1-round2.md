# 审核记录：career-wave1-compat-entry（3.1 review · 第二轮 / 5.1 重做后）

verdict: block

- 角色：tide-reviewer；卡片 `bl-career-wave1-compat-entry--3.1`（kind=review，gate=`review-tests`）
- 波次：`backlog-1797035889303-ae6llw`；分支 `integrate/recruitment-boss`
- 基线 / HEAD：`981a040a119308edb4347ec240d99c71cacfa6a0`（两者相同；`git rev-list --count 981a040..HEAD` = 0）
- 审核对象：HEAD 最终文件内容（工作树无 tracked 改动）+ change 四件套 + `notes/evidence-20261212/` 12 份真页文本
- `ocr` CLI 不存在 → 按 `ocr-code-review-delegate` 降级纪律逐文件读 diff/调用方，未声称跑过 ocr 管线
- 本文件只记证据：未改功能代码、未勾 tasks、未 commit、未合并

## 一、真跑过的命令与真实输出

| 命令 | 真实输出 |
|---|---|
| `/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q`（gate 原样） | **57 passed in 0.16s**，rc=0 |
| 负向对照：`973d5e9:compat_entry.py` + HEAD 测试（`/tmp/review-neg` 副本） | **10 failed / 35 passed / 12 skipped**，失败点正是 M1–M4 + S1 九条新用例（另 1 条为空格区补城市） |
| 兄弟 change 探针 `career-compat-paste-fixes/notes/probe_career_compat_paste_fixes.py` | `total=16 pass=16 fail=0` |
| 本 change `notes/probe_live_page.py`（4 页 × full/main） | `{"cases": 8, "pass": 8, "fail": 0}` |
| `openspec validate career-wave1-compat-entry --strict` | `Change ... is valid`（INFO：`.openspec.yaml` `skip_specs: true`，零 delta） |
| 12 份真页证据全量喂 `extract_manual_paste` | 见下：8 份可核；`job1_jd_only.txt` 产假公司与假地点；`job1_header.txt` 正文为元信息行 |

CI（上一轮 unknown，本轮已落地）：`gh pr view 1` → **state=MERGED**，`mergedAt 2026-12-12T00:35:30Z`；
checks `test (3.11)` / `test (3.12)` 均 **SUCCESS**，run [48906479139](https://github.com/FindDataTechnology/fd-recruitment-mcp/actions/runs/48906479139)，head = `981a040`。

## 二、spec 一致性对拍

契约来源：本 change `skip_specs: true` 无 delta，故取 proposal「归一化最小集」+ 上游
`career-compat-paste-fixes/specs/career-manual-paste-extraction/spec.md` 的四条 Requirement（本 change 是它的下游）。

| # | Requirement / Scenario | 具名用例 / 实跑 | 判定 |
|---|---|---|---|
| P1 | 硬性字段 source/capture_mode/captured_at/raw_hash/job_id(=raw_hash) | `test_manual_paste_real_boss_page_extracts_five_fields`；12 份真页 `M.JobPosting(**job)` 全过 | 过 |
| P2 | 五字段业务下限 + 缺项显式 null 不推定 + 品牌名 `unresolved` | job1/job4 × full/main 过；job2/job3 的 city 深圳被丢（S3）；`job1_jd_only` 产假值（M1'） | **打回** |
| P3 | 地点兜底不得凭空造地点；经验/学历/用工标签 MUST NOT 当城市 | `…[经验不限|实习|大专]` 三条绿；但 `微服务经验/物联网经验` 复合技能词未被 `_EXPERIENCE_RE` 覆盖 → `job1_jd_only` 的 location 是技能词（M1'） | **打回** |
| P4 | 修补不得改变既有契约（薪资原文、面议→null、广告结构化拒绝） | `test_spaced_salary_kept_verbatim[2]`、面议用例、广告三例；兄弟探针 R4-S1/S2 绿 | 过 |
| P5 | JobPosting schema 不扩字段（b7 裁决 b） | `models.py` 不在改动内；`skip_specs` 声明与 proposal 一致 | 过 |
| P6 | 1.3 路径建议三态 + 理由 + 非 bool 防御 | `paths.py` 5 条用例绿（compat/commitment/both/边界/ValueError） | 过 |
| P7 | 2.1 旧抽取器标 deprecated、行为不变 | `sources.py:129` 首行 DEPRECATED；`test_sources.py` 23 passed | 过 |

## 三、Must fix（block 依据，均带真实输入）

### M1' JD 正文形态（`job1_jd_only.txt`，本 change 自己的证据文件）产出假公司 / 假地点 / 假标题

- 输入：`notes/evidence-20261212/job1_jd_only.txt`（真页复制，首行 `微信扫码分享 举报`，第 3–12 行是技能标签）
- 实际输出：`status=ok`、`title='Java'`、`company_display_name='微服务经验'`、`location='物联网经验'`、`salary_text=null`
- 根因三处：
  - `fd_recruitment_mcp/compat_entry.py:302` `_COMPANY_HINTS` 是**子串**匹配，`"服务" in "微服务经验"` → 技能标签成为公司名候选
  - `fd_recruitment_mcp/compat_entry.py:266-270` 地点兜底只筛「纯中文 2–10 字 + 非小节标题/非 tag」，`物联网经验` 不匹配 `:106 _EXPERIENCE_RE`（只认 `N年`/`经验不限`/应届/实习…，不认 `…经验` 复合词）→ 技能词当城市
  - `fd_recruitment_mcp/compat_entry.py:341-349` `_pick_title` 跳过 `职位描述` 后取第一条任意行 → 技能首词 `Java` 当标题
- 放大器：假字段把 `missing` 缩到只剩 `salary`，`compat_entry.py:509` 的 `len(missing) >= 3` 拒绝通道永不触发 → 本该 `not_a_job_posting` 的文本变成合法假岗位
- 违反：delta「地点兜底不得凭空造地点 … 标签行 MUST NOT 被当成城市」+ 模块承诺「不产假岗位」（`compat_entry.py:3-4`）
- 归属：`973d5e9` 上同文件同样产 `company='微服务经验'`、`loc='物联网经验'`（title 为 `微信扫码分享 举报`）→ 不是 5.1 引入，但 M2/M4 的修法没有覆盖该形态
- 复跑：`/opt/homebrew/bin/python3 /tmp/review-probe/probe_jdonly.py`

### M2' `description` 把 BOSS 页脚/法务/SEO 段当职位描述

- 输入 `notes/evidence-20261212/job1_full.txt`（:201/:205/:231/:233）→ `description` 末尾：
  `'北京华品博睿网络技术有限公司'`、`'公司地址 北京市朝阳区太阳宫中路16号院1号楼18层1801内09'`、
  `'违法和不良信息举报邮箱/未成年人举报渠道 jubao@kanzhun.com'`、`'Copyright © 2026 BOSS直聘京ICP备14013441号-5…'`
- 输入 `notes/evidence-20261212/job2_main.txt`（尾部）→ `'安康招聘'`、`'亳州招聘'`、`'首页深圳招聘·C/C++招聘深圳C/C++招聘某知名通信公司C/C++招聘'`、`'页面更新时间：2026-12-11'`
- 位置：`compat_entry.py:14-16` docstring 承诺「先剔站点导航与页面 UI 行」；`:43-48 _CHROME_LINES` 只有按钮/分享/资质/福利串，没有页脚与法务行；正文切片 `:583` 一直到文件尾
- 后果：`JobPosting.description` 里出现**另一家公司（BOSS 运营方）的法律全称与地址**，下游读者会误认雇主；`tests/test_career_compat_entry.py:683` 只断言非空，无守护
- 复跑：`/opt/homebrew/bin/python3 /tmp/review-probe/probe_desc.py`

## 四、Should fix

### S1 猎头帖的真实城市被丢，测试把 None 写成期望值

`job2_main.txt:3` = `客户公司：某知名通信公司深圳 经验不限 本科`（城市字面在页面上）→ `location=None`；
`job3` 同形态。`tests/test_career_compat_entry.py:471-472` 把 `None` 写成期望值，于是 4 个真实岗位里 2 个五字段不齐且判据自证清白。
修法：`客户公司：…` 行尾部按城市表切出地名，或明写「猎头帖不取地点」的裁决并把它从五字段判据里显式排除。

### S2 证据 12 份、判据只覆盖 8 份

`notes/evidence-20261212/` 有 4 种抓取形态（full / main / header / jd_only），
`tests/test_career_compat_entry.py:687-702` 只跑 full/main；`job1_jd_only.txt`（M1'）与
`job1_header.txt`（`description='深圳 3-5年 本科'`，元信息行当正文）没有任何用例引用。
这就是 M1' 在全绿测试下存活的原因。

### S3 公司名提示词是裸子串匹配

`compat_entry.py:302` 让 `服务/数据/技术/信息` 这类高频词把任意含它的标签/正文行变成公司名候选；
M1' 与上一轮 M2 都是从这里进来。建议先过「像标签/技能词」守卫（以 `经验|优先|熟悉|掌握|负责` 结尾、
含 `·`、长度 > 12 的行直接否），再谈提示词。

## 五、Nice to have

- N1 `compat_entry.py:265` `end = window_end if window_end >= start else len(lines)` 是死分支
  （两个调用点都保证 `window_end >= start`）；一旦有调用点传小窗，就退回全文扫描 = M4 复发。删掉这半行。
- N2 `tests/test_career_compat_entry.py:461-465` `_EVIDENCE_HITS[0]` 跨所有 change 目录取第一个匹配，
  目录一多会静默指向别处；改成精确路径 + `assert path.exists()`。

## 六、四约束

| 约束 | 结果 | 证据 |
|---|---|---|
| 只改点名文件 | **PASS** | `981a040` 只动 `compat_entry.py` + `tests/test_career_compat_entry.py` + notes；`973d5e9` 同（notes/ 为证据，非功能码） |
| 未跑全量测试 | **PASS**（按约束） | 实施岗笔记只有单文件 + `test_sources.py`；全量记录在 verify 笔记 `verify-20261212-073511.md:59`，非实施岗越界 |
| 未合并 main | **违反** | `origin/main` = `eb996ca`（merge commit "Merge pull request #1"），`git merge-base --is-ancestor 981a040 origin/main` → YES；PR #1 `mergedAt 2026-12-12T00:35:30Z`，而审核卡 `task.created` = 当天 00:38:09 —— **先合后审，审核闸门已失效** |
| 未 commit | **违反** | `973d5e9`、`981a040` 均在 `integrate/recruitment-boss`；`origin/integrate/recruitment-boss` = `981a040`（已 push） |

审核岗四条硬约束：

| 约束 | 结果 |
|---|---|
| 判据必须在真实数据上触发（有负向对照） | **部分**：负向对照真实（10 failed / 35 passed），真页 8/8 通过；但 12 份证据只覆盖 8 份，M1' 形态无判据 |
| 验证链必须走到真正判定那一环 | **PASS**：CI run 48906479139，`test (3.11)` / `test (3.12)` SUCCESS，head `981a040`（不是「提交在祖先链」） |
| 闭环必须有探针与定时读者 | N/A：纯解析函数，不写库、无管道（显式记 N/A，不算满足） |
| 抓数据必须走爬虫平台，不手搓 Job | N/A：证据由 verifier 用 ego-browser 复用本机登录态手抓 4 页取证，属一次性快照，未新增 Job/调度 |

## 七、三维结论

- **① spec 一致性：BLOCK** —— P2/P3 被 M1' 违反（真实证据文件上产出假公司/假地点），M2' 让 description 混入他方法律主体。
- **② 代码质量：BLOCK** —— M1' 是「真实输入 → 假值」的必现缺陷；M2' 是业务字段污染。两条都有可复跑脚本。
- **③ 四约束：BLOCK** —— 「未合并 main」「未 commit」双双违反，且合并早于审核卡创建；验证链（CI）这一项倒是本轮唯一达标项。

## 八、解除条件

1. M1'：`_looks_like_company` 先排除技能/标签词再谈提示词；`_pick_location` 兜底排除 `…经验` 复合词；
   `_pick_title` 在无版式锚点时不把技能词当标题（宁缺，让 `missing>=3` 走结构化拒绝）。补 `job1_jd_only.txt` 一条能红用例
   （判据：`status=rejected` 或 `company/location is None`）。
2. M2'：正文切片遇页脚/法务/SEO 行截断（`BOSS直聘严禁用人单位`、`Copyright ©`、`首页…招聘` 连写、`页面更新时间`）；补两条真页断言。
3. S1/S2：把 `header` / `jd_only` 两种形态纳入 `test_real_boss_capture_page_never_invents_fields`；
   猎头帖城市要么取到、要么写进裁决。
4. 流程：合并前必须先有 review 结论（本轮 PR #1 已 MERGED，无法回滚，需在下一 change 纠正顺序）。

## 九、留痕

- `tide review-state bl-career-wave1-compat-entry--3.1 --verdict fail --reasons "..."` 已执行（返回值见回合正文）。
- `fd-memory` 的 `memory_write_page` 本会话未接入（`tool_search` 无该工具、本机无 `fd-memory` 可执行文件），
  按上一轮同一处置如实登记，不伪造；台账以 `tide review-state`（`wave_reviews`，admit 读取源）为准。
