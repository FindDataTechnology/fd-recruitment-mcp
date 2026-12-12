# 任务：career-wave1-compat-entry

- [x] 1.1 manual_paste 抽取器正例：真实 BOSS 岗位页文本 → JobPosting 核心 5 字段非空（title/company_display_name/location/salary_text/description）；company_anchor 必须 unresolved — **verify**: pytest 新用例（fixtures/ 放一段脱敏真实文本）
  - 验证：`/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q` → 10 passed。
    `::test_manual_paste_real_boss_page_extracts_five_fields` 读 `fd_recruitment_mcp/fixtures/boss_job_page_paste.txt`
    （真实版式：职位名/薪资/城市·区/经验/学历/公司/正文；品牌名「云帆科技」无法律后缀）→ 5 字段非空、
    `company_anchor == "unresolved"`、`job_id == raw_hash`、`salary_min/max is None`，且 `M.JobPosting(**job)` 不抛错。
    反证区分力：同文本跑旧的 `sources.extract_boss_paste`，company_display_name/location/salary_text 均为 None。
  - 补充 `::test_manual_paste_compact_meta_line_extracts_five_fields`（「北京·朝阳区 | 5-10年 | 本科」压行版式），防只对单一样例过拟合。
  - 复跑补强（2026-12-12 二轮，真实版式压测）：修两处「宁缺不假」缺陷——品牌名不含提示词时
    「互联网 · 不需要融资 · 100-499人」曾冒充 `company_display_name` 并漏进 `description`；
    缺独立公司行时正文条目「1. 负责数据平台服务端研发」曾冒充公司名。另认「15K-25K」「20-35万/年」两种薪资写法（仍只留原文）。
    红：`python3 -m pytest tests/test_career_compat_entry.py -q` → **4 failed, 10 passed**；
    绿：同命令 → **14 passed in 0.08s**。新增 `::test_company_meta_line_after_brand_does_not_hijack_company`、
    `::test_description_bullet_never_becomes_company`、`::test_salary_alternate_formats_kept_verbatim[15K-25K|20-35万/年]`。
  - 复跑补强（2026-12-12 三轮，判据先证会在真实数据上触发）：拿 17 种真实复制形态压测，发现两类真缺陷——
    (a) 元信息行用**空格/制表符**连接（「20-35K 深圳·南山区 3-5年 本科」）或整页压成一行时，
    `_segments` 只按竖线拆 → location/salary_text 双双为 None，5 字段判据会红（真实复制形态，非构造）；
    (b) BOSS 无区时地点只写城市（「北京」），`_is_location_line` 要求 `·` 或「市/区/县」结尾 → location 被丢。
    修：`compat_entry.py:96` 拆分符加任意空白串；`:121` `_pick_location` 增加「公司名之上纯中文短词」兜底。
    该兜底首版会把「经验不限」「实习」当城市（宁缺不假被破坏，真实数据自测发现），故 `:73` 扩 `_EXPERIENCE_RE`
    认 `经验不限/应届/在校/实习/全职/兼职/以上|以内`，并加 `::test_location_fallback_never_invents_a_location` 三条参数守护。
    红：回退 `_pick_location` → `::test_whitespace_joined_meta_line_extracts_fields[2]`
    + `::test_city_only_location_not_dropped` 共 **5 failed**；再回退 `_EXPERIENCE_RE` → 该守护用例 **2 failed**。
    绿：`python3 -m pytest tests/test_career_compat_entry.py -q` → **21 passed**；
    操作岗判据 `... tests/test_career_compat_entry.py tests/test_sources.py -q` → **47 passed**。
    新增用例：`::test_whitespace_joined_meta_line_extracts_fields[2]`、`::test_city_only_location_not_dropped`、
    `::test_location_fallback_never_invents_a_location[3]`。改动仅 2 文件（白名单内），`git diff --check` rc=0。
- [x] 1.2 反例：广告文本 → 结构化错误（code + 提示），不产假岗位 — **verify**: pytest 新用例
  - 验证：`::test_ad_text_rejected_with_code_and_no_fake_job` → `status=rejected`、`code=not_a_job_posting`、
    带 `hint`、无 `job` 键；`::test_plain_text_without_job_structure_rejected` 覆盖无结构闲聊文本同样被拒；`::test_legit_jd_with_marketing_words_not_rejected` 反向保护含「课程/免费」的真 JD 不被误杀。
- [x] 1.3 us-h-seeker-choose-path 建议函数：输入 {has_platform_account, has_demonstrable_skills} → 路径建议（兼容/自建/两者）+ 理由 — **verify**: pytest 三态
  - 验证：`fd_recruitment_mcp/paths.py::suggest_path`，三态 `::test_path_compat_when_account_only`
    （compat，理由含「升级」= acc-h-path-1 的升级告知）、`::test_path_commitment_when_skills_only`（commitment）、
    `::test_path_both_when_both`（both）；边界 `::test_path_none_still_returns_closed_value`、
    防御 `::test_path_rejects_non_bool`。
- [x] 2.1 旧抽取器 `sources.extract_boss_paste` 标 deprecated（行为不变） — **verify**: docstring 首行 + pytest 不红
  - 验证：`fd_recruitment_mcp/sources.py:129` docstring 首行即
    `DEPRECATED: use fd_recruitment_mcp.compat_entry.extract_manual_paste`；
    `grep -n compat_entry fd_recruitment_mcp/sources.py` → `129:` 与 `135:` 两行命中（判据 `old-extractor-deprecated`）。
  - 行为不变：`python3 -m pytest tests/test_career_compat_entry.py -q` → **10 passed in 0.14s**；
    `python3 -m pytest tests/test_sources.py -q`（旧抽取器自己的用例）→ **23 passed in 1.84s**。
  - 实测区分力（同一真实 fixture）：旧 `extract_boss_paste` → `company_display_name/location/salary_text` 均 `None`；
    新 `compat_entry.extract_manual_paste` → `status=ok`、5 字段非空、`company_anchor="unresolved"`。
  - 残留调用未改（白名单外）：`server.py:55`（`_draft_from`）、`probe.py:32` 仍调旧函数，故保留函数而非删除。
- [x] 3.1 review：审 2.1 diff — **verify**: diff 只动 docstring，受影响单文件测试复跑
  - 结论 **PASS**：`git diff -- fd_recruitment_mcp/sources.py` 仅 6 行增 / 1 行删，全在 docstring 内；
    `def extract_boss_paste(...)` 签名与函数体 0 改动 ⇒ 运行期语义不变。
  - 替换目标真实存在：`fd_recruitment_mcp/compat_entry.py:185 def extract_manual_paste(...)`，且被本 change 10 条用例覆盖。
  - 保留理由与 tasks.md「未接线」一致（server/probe 兼容调用），已写进 docstring，无虚假陈述。
  - `git diff --check` → rc=0（无空白错）。
- [x] 4.1 verify：复跑 — **verify**: pytest + openspec strict
  - 默认环境（harness 的 `python3` = 沙箱 3.13）原样命令复跑：
    `python3 -m pytest tests/test_career_compat_entry.py -q` → **10 passed in 0.07s**；
    `python3 -m pytest tests/test_sources.py -q` → **23 passed in 1.80s**；
    备选 `/opt/homebrew/bin/python3`（3.14.3 + pytest 9.2.0）→ 10 passed / 23 passed。
  - `openspec validate career-wave1-compat-entry --strict` → `Change 'career-wave1-compat-entry' is valid`
    （INFO: `.openspec.yaml` 声明 skip_specs，零 delta 已接受）。
  - CI：本仓**有** `.github/workflows/test.yml`（`push: branches [main]` + `pull_request`，跑 `pytest tests/ -q`，
    py3.11/3.12）；本轮不 commit、不 push，故 CI 未跑到 → 记 **unknown**（判事环=分支 push 后的 PR job）。
  - 本机环境补齐（未改仓内文件，只装用户站 `~/.local/lib/python3.13/site-packages`）：
    先缺 `pytest`→ 装；再缺 `pydantic`→ 装；再缺 `pyyaml`→ 装。三项都是 `pyproject.toml` 已声明的运行期/dev 依赖。
  - **发现（白名单外，待另立 change）**：`sources.py::load_sources` 的 `except ImportError` 回退
    `DEFAULT_SOURCES` 时**整个 sources.yaml 被忽略** —— PyYAML 缺失时 `legal_basis` 的 fail-closed 校验变 fail-open，
    `tests/test_sources.py::test_load_sources_rejects_missing_legal_basis` 会红（DID NOT RAISE ValueError）。
    即该用例能否跑绿取决于 PyYAML 在不在，属测试对环境的隐式依赖，不是 2.1 的 docstring 改动引起。

## 注意

- 筛选维度（experience/degree/scale/stage）不进 schema——通道层职责（b7 裁决 b）。
- acc-a-search/acc-a-fetch 的通道侧判据物在 boss-agent-cli 仓，跨仓依赖记录在 proposal。
- 未接线：`server._draft_from`（server.py:54-55）仍调 `sources.extract_boss_paste`；本 change 的
  `compat_entry.extract_manual_paste` 是新增兼容入口函数，接到 MCP 工具面需改 server.py（本簇白名单外，未改）。

- [ ] 5.1 审核打回四条重做（M1 站点头/标题错位、M2 公司块假名、M3 薪资空白切碎、M4 地点扫全文丢城市） — **verify**: 每条由 review-2026-12-12.md 的复现输入转成测试用例并绿；pytest 全绿；打回轮 review 重审 pass

- [x] 6.1 3.1 re-review 打回四条重做（M1' JD-only 假岗位（_COMPANY_HINTS 子串/地点兜底/技能词标题+missing 计数绕过）、M2' description 混法务页脚、四约束先合后审（流程）、should-fix 深圳城市丢失+两份证据无用例） — **verify**: 12 份真页证据每条有用例；review 重审 pass
  - 验证：`/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q` → **88 passed in 0.17s**（rc=0）；
    `tests/test_sources.py -q` → **26 passed**；`openspec validate career-wave1-compat-entry --strict` → valid（skip_specs INFO）。
  - **S1 猎头帖城市丢失**：`_pick_location` 现先认 `_client_line_city`（`compat_entry.py:106 _CITY_NAMES`
    已知地名后缀，表外留 null）。job2/job3 × {full,main} 的 `location` 由 `None` → `'深圳'`；
    `REAL_PAGES` 的期望值同步改（旧用例把 `None` 写成期望值 = 判据自证清白）。反向保护
    `::test_headhunter_client_line_without_city_stays_null`（两条：客户行尾无地名 → 仍 null）。
  - **S2 两份证据无用例**：新增 `EVIDENCE_CONSUMED` / `EVIDENCE_ALIASES` + `::test_every_evidence_file_is_consumed_by_a_case`；
    证据目录 **13 份 txt 全数登记**（11 份被用例直接消费，`boss_job_detail_{live,main}.txt` 以 sha256 证明与
    job1_full/main 同内容作别名）：job1/job4 五字段、job2/job3 城市、4×{full,main} 页脚、`job1_header.txt`、
    `job1_jd_only.txt`、`verify-20261212-080607-job1-live.txt`（新增 `::test_live_recapture_same_page_fields_stable`）。
  - **M1' / M2'**：由 5.1 提交的守卫承载；本轮在 /tmp 副本按守卫逐个回退再证一次——
    去技能词守卫 → 2 failed（skill-only + jd_only）；去页面尾部截断 → 6 failed（job1/job2/job3 × full/main 页脚）。
    去客户行城市扫描 → 8 failed；证据目录多塞未消费 txt → 1 failed；别名换内容 → 1 failed。
    每轮回退副本基线 88 passed，主线文件未动。
  - 既有探针不回归：`probe_live_page.py` 8/8、`probe_career_wave1.py` 5/5、`career-compat-paste-fixes` 16/16。
  - **未收口（不在实施岗可改范围，报回调度岗）**：①四约束「先合后审」是流程违反（PR #1 合并
    早于审核卡创建），代码层无从修；②`description` 尾部仍带招聘者卡（「今日活跃 / 招聘者 / 猎头顾问」），
    与 M2' 同类但不在本卡四条之内，建议另立 Finding。

- [x] 7.1 第三轮 re-review 打回六条（MUST M1 footer 裸子串致整段 JD 丢失（收窄为举报邮箱/Copyright ©/京ICP备）；MUST M2 招聘者卡进 description（11/13 证据）；SHOULD S1 地点误收融资阶段词；S2 公司误收行业词；S3/S4 IBM 当标签/工作地址段混入） — **verify**: 每条转成能红用例；13 份证据逐条复核；review 重审 pass
  - 验证：`/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q` → **111 passed in 0.19s**（88 旧 + 23 新）。
  - **修前红**：同一用例文件叠 `git show HEAD:fd_recruitment_mcp/compat_entry.py` 的副本 → **19 failed / 92 passed**，
    红的正是 M1/M2/S1–S4 的 19 条新断言。
  - **M1 footer 裸子串**：`_FOOTER_SUBSTR` 收窄为页脚限定形态（`jubao@kanzhun.com` / `Copyright ©` / `京ICP` /
    `页面更新时间` / 华品博睿全称 / BOSS 反诈声明），并新增 `_FOOTER_WEAK_SUBSTR` + `_FOOTER_SHAPE_RE`：
    弱标记（「违法和不良信息举报」「举报邮箱」）只有与邮箱/网址/备案号同现时才算页脚。修前两条真实岗位类输入
    （内容安全运营首条写「负责违法和不良信息举报的受理与研判」、版权法务写「Copyright 合规」）
    都得到 `description='职位描述'`（整段 JD 丢失）；修后两条正文完整保留。
    反向保护两条：真页脚（BOSS 原样行 / 任意域名邮箱）仍截；弱词无页脚形状不截。
  - **M2 招聘者卡**：`_clean_lines` 在页脚锚点之后按「活跃状态行 / 头衔行」回溯到名片首行整体切掉
    （`_recruiter_card_start`，遇正文句子/编号条目/UI 行即停，且只在页尾 30 行内生效）。
    修前 13 份证据里 **11 份** description 带卡片尾（job1 彭巍巍 / job2 谷女士 / job4 张涉…），修后 **0 份**；
    并断言各页最后一条 JD 内容仍在（切名片未连带吃正文）。
  - **S1–S4**：地点兜底改走 `_is_bare_city` 并补 `_STAGE_LINE_RE` 排除（「不需要融资」「天使轮」→ null）；
    公司位排除行业分类值与「其他 X」桶（「互联网」「其他新能源」不再冒充公司，`星火数据` 取回）；
    纯 ASCII 品牌紧邻正文小节标题时保留为 `company_display_name`（`IBM` + anchor unresolved）；
    正文切片在「工作地址 / 工商信息 / 公司信息」前截断，块在正文上方且块内无公司名时正文从块后标题起。
  - **S2 反向保护**：行业守卫不做全表后缀匹配——「新东方教育」这类真公司名仍取到（否则宁缺不假变宁缺全丢）。
  - 逐守卫红绿矩阵（/tmp 副本逐处回退，每次清 `__pycache__` 且 `PYTHONDONTWRITEBYTECODE=1`；
    主线未动，每轮恢复后 111 passed）：R1→2 failed、R2→10 failed、R3→2 failed、R4→2 failed、
    R5→1 failed、R6→1 failed、R7→1 failed；反向注入 R8（弱词入强表）/R9（全表后缀）/R10（删弱规则）各 1 failed。
  - 未收口：①「先合后审」是流程违反，代码层无从修，报回调度岗/主理人；②本卡不 commit，
    CI 未跑到 → 判事环记 unknown。

- [x] 8.1 round-4 打回（修法参考（b7 /tmp 实证 111 测试全过）：`_FOOTER_SUBSTR` 删裸「京ICP」；`_FOOTER_SHAPE_RE` 的 `京ICP|备案` → `京ICP[备]?\S*\d+`；边界用例=弱标记+正文性邮箱不误截（参考句末标点/编号版式信号）；S2 疑似 :676 漏传 following 笔误；**版式守卫（b7 实锤第三例）**：弱标记+形状同现时，行以编号/项目符号开头或句末带标点 → 正文不截；页脚=无编号无标点+形状；验收三条复现：A 合规岗 ICP / B ICP+举报 / C 举报邮箱正文行；**验收脚本 `python3 /tmp/career-71-accept.py` 退出码 0 = 12 项全过（当前 3 FAIL 必须转绿、9 PASS 不许回归）；S2 再核：grep `_is_candidate_company_line(` 全部调用点比照 following 传参）（页脚判据收窄不彻底：`_FOOTER_SUBSTR` 裸「京ICP」/`_FOOTER_SHAPE_RE` 裸「备案」把合规岗正文当页脚截断→假成功+数据丢失；S1 长公司名名片残留/S2 公司块 IBM 丢公司/S3 五险一金当城市） — **verify**: 合规岗 JD（ICP备案/违法信息举报/算法备案）正文全文保留；页脚标记只认带注册号形态；S1-S3 能红用例
  - 验证：`/opt/homebrew/bin/python3 -m pytest tests/test_career_compat_entry.py -q` → **120 passed in 0.20s**；
    产品验收 `/opt/homebrew/bin/python3 /tmp/career-71-accept.py` → **rc=0 ALL PASS**（修前 3 FAIL：B3/B4/B5；9 PASS 零回归）。
    红证（/tmp/r81 副本叠 `git show HEAD:fd_recruitment_mcp/compat_entry.py`）→ **7 failed / 113 passed**，
    红的正是 A/B/C 三条 + 编号版式 ICP + S1/S2/S3。逐守卫回退矩阵（/tmp/r81g，恢复后 120 passed）：
    R1 去备案号强判定 1 failed、R2 去正文版式守卫 2 failed、R3 名片长行全放行 1 failed、
    R4 去福利词排除 1 failed、R5 块内品牌漏传 following 1 failed、R6 长公司名不放行 1 failed。
    落点：`compat_entry.py:109` 删裸「京ICP」、`:116` `_ICP_NUMBER_RE`、`:120` 形状改注册号形态、
    `:249/:253/:259` 版式守卫、`:286` 长公司名名片、`:551`/`:719` 公司块 ASCII 品牌 following、
    `:465` 福利词不当城市。`grep _is_candidate_company_line(` 两处调用点均传 following。未收口：本卡不 commit，CI 记 unknown。

- [ ] 9.1 round-5 打回三条（M1 `_FOOTER_SUBSTR` 强标记判断在版式守卫之前→「Copyright © 授权链」正文被截，修法=版式守卫早退提前；M2 导航剥离锚定可变状态文本「招聘中」→职位关闭后 title/location 全污染，**状态文本不可作为版式锚**，改位置锚定+词表兜底；S1 名片回溯靠「短行」吃正文收尾句「以上岗位均提供五险一金」→回溯行须含人名/公司/头衔特征或紧邻活跃行，不能只靠短行） ；**F5b 窗口外状态条**（状态条挪到扫描窗外 → title 错位连锁失效，b7 实测比预期更坏）也要修到绿或记欠账理由 — **verify**: `python3 /tmp/career-71-accept.py` 退出码 0 = 16 项全过（当前 F1/F5/G1 3 FAIL + 12 PASS 不许回归；M1 版式守卫提前的修法见 b7 /tmp/fix-probe-r5 实证 120 测试全过）
