# 审核记录：recruitment-fail-closed

verdict: block

- 角色：tide-reviewer（审核岗）
- 卡片：`bl-recruitment-fail-closed--review`（legacy change 的 review 行，无 tasks.yaml）
- 波次：`backlog-1797043974016-sn07fa`
- 基线：`b93d8301ab8861bd992a0b9fcfabc368add83053`
- 分支：`integrate/recruitment-boss`
- 审核时 HEAD：`2d6035fbe9142949bf7db56438c52af52ba0bfcd`（审核期间由 `cf449c8` 前进而来；两者均无 CI run）
- 审核对象：`openspec/changes/recruitment-fail-closed/{proposal,design,tasks,specs}`、最终工作树、交付 commit `cf449c8433a8cd6088ab2a7c47429110b24abc17`
- 结论：①spec 一致性通过、②代码质量通过；③工作区硬约束的「验证链到真正判定那一环」不通过 → **BLOCK**。本文件不含通过行。

## 一、实跑命令与真实输出

| 命令 | 真实输出 |
|---|---|
| `openspec context --json` | `root.path=/Users/chengsishi/finddata/fd-recruitment-mcp` |
| `openspec validate recruitment-fail-closed --strict` | `Change 'recruitment-fail-closed' is valid`，rc=0 |
| `/opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q` | `26 passed in 1.69s` |
| `/opt/homebrew/bin/python3 -m pytest tests/test_e2e.py -q` | `9 passed in 0.20s`（含 `server.list_recruitment_sources()` ok/7） |
| 负向对照：`git archive 7d1d4d4^` + 当前 `tests/test_sources.py`，在 `/tmp/tide-redcheck` 跑 pytest | `2 failed, 24 passed in 1.71s`；`E Failed: DID NOT RAISE RuntimeError`（`tests/test_sources.py:54`）；`AssertionError: ['pydantic>=2.0']`（`:64`） |
| 真端点：`sys.modules['yaml']=None` 后调 `server.list_recruitment_sources()`，仓库真实 `sources.yaml` 1947B | `RuntimeError: PyYAML is required for source registry (fail-closed): pip install pyyaml`（cause=`ModuleNotFoundError`） |
| 同上，yaml 可用 | `status=ok`，`sources=7`，首条 `legal_basis=用户自行提供文本；不接入平台` |
| `git diff --check b93d830..HEAD` | rc=0 |
| `git log --merges --oneline b93d830..HEAD` | 空（无 main 合并） |
| `git show --name-only cf449c8` | 仅 `openspec/changes/recruitment-fail-closed/tasks.md`、`tests/test_sources.py` |
| `git show -s --format=%an cf449c8` | `tide-collector`（worker 未自行 commit） |
| `gh run list --commit cf449c8433a8cd6088ab2a7c47429110b24abc17` | `[]` |
| `gh run list --commit 2d6035fbe9142949bf7db56438c52af52ba0bfcd` | `[]` |
| `gh api repos/FindDataTechnology/fd-recruitment-mcp/commits/2d6035fbe9142949bf7db56438c52af52ba0bfcd/check-runs --jq .total_count` | `0` |
| `gh run view 48921504519 --json headSha` | `b93d8301ab8861bd992a0b9fcfabc368add83053`（=基线，非交付树） |
| `gh run view 48916283525 --json headSha,conclusion` | `3593a59576f7d2ee9f0ad2ff1b568559de474e09`，`success`（PR #5 head，3.11/3.12 双绿，跑的是 `pytest tests/ -q`） |
| `git diff --stat 3593a59..HEAD -- fd_recruitment_mcp/sources.py pyproject.toml` | 空（生产文件字节与 CI 绿 commit 一致） |

## 二、逐条对拍（spec → 最终文件 + 实跑）

| # | Requirement / Scenario（`recruitment-source-registry` delta） | 实现位置 | 判据用例 | 实跑 | 判定 |
|---|---|---|---|---|---|
| R1-S1 | 注册表在场但 PyYAML 缺失 → `RuntimeError`，message 含 `PyYAML is required`，不回退 `DEFAULT_SOURCES` | `fd_recruitment_mcp/sources.py:69-75` | `tests/test_sources.py:37-55`（tmp 非空 `sources.yaml` + `sys.modules['yaml']=None`） | 绿；真端点复现同一文案 | 过 |
| R1-S2 | PyYAML 可用 → 按文件内容加载，`legal_basis` 取文件原文 | `sources.py:76` | `tests/test_sources.py:18-34`（`TMP-MARKER-读自 YAML`，且不在 `DEFAULT_SOURCES`） | 绿；`len(rows)==1`、marker 命中 | 过 |
| R1-S3 | 条目缺 `legal_basis` → `ValueError`，不回退 | `sources.py:80-82` | `tests/test_sources.py:11-15` | 绿 | 过 |

合计 3/3 Scenario 有具名用例且真实触发；`openspec validate --strict` rc=0。

## 三、Findings

### M1（must fix / block）验证链停在祖先链：交付 HEAD 无 CI
- 位置：`openspec/changes/recruitment-fail-closed/tasks.md:45`（「本机未跑全量 pytest…全量交 CI」）；implement 卡 gate 的 ci 证据 `runId=48921504519`（`task_events.id=5248`）。
- 事实：`gh run list --commit cf449c8...` 与 `2d6035f...` 均为 `[]`；`check-runs` = 0。`run 48921504519` 的 `headSha=b93d830...` 是基线，`run 48916283525` 的 head 是 `3593a59...`（PR #5 head）。CI 探针的 `fallbackSha` 回退把基线绿当成了交付绿——正是「提交在祖先链」。
- 影响：交付树唯一新增的 `tests/test_sources.py`（+17/−3）从未在 CI 跑过；tasks.md 声明的「全量交 CI」没有 HEAD 结果。生产文件 `sources.py`/`pyproject.toml` 的字节与 CI 绿 `3593a59` 一致，这一半有 CI 证据；测试 delta 只有本机绿。
- 修复：从 `integrate/recruitment-boss` 开 PR 触发 `test` workflow（或让 steward 在合并快照上跑 `--ci-snapshot`），贴 run URL + 3.11/3.12 结论；在此之前不能把「全量交 CI」写成已完成。

### M2（must fix / block）验证记录不可复现且自称 verifier
- 位置：`openspec/changes/recruitment-fail-closed/notes/verify-1797044148965.md:3`（宣称 pass）、`:4`（`byRole: verifier`）、`:9`（`ci: pass`）、`:14`（复跑命令）。
- 事实：台账 `bl-recruitment-fail-closed--verify` 仍是 `status=offered`，`task_events` 只有 `created`/`offered`，无 claim/run；`node scripts/tide-regate.mjs` 在本仓不存在（`ls scripts` → `No such file or directory`；脚本实际在 `/Users/chengsishi/finddata/paas-tide/scripts/`）。该 note 的 `ci: pass` 与 M1 同源（基线 fallback），不是 verifier 的独立判定。
- 影响：admit 只读 `wave_reviews`，这条 note 对 admit 零权重，但它会误导 next reviewer/steward 以为 verify 已过。按「声称做完必须给 CI 与真端点证据」，这是假证据。
- 修复：删除或改标该文件为「preview, not verifier evidence」，让 `--verify` 卡真实跑完并落 `wave_reviews`（reviewer=tide-verifier）。

### S1（should fix）守卫测试在声明的 Python 3.10 上不可运行
- 位置：`tests/test_sources.py:60` `import tomllib`；`pyproject.toml:10` `requires-python = ">=3.10"`。
- 具体案例：在 Python 3.10 解释器上跑 `pytest tests/test_sources.py` → `ModuleNotFoundError: No module named 'tomllib'`（`tomllib` 3.11 才进标准库；本机 `/usr/bin/python3` 3.9.6 复现同错）。CI matrix 只有 3.11/3.12，掩盖了 3.10。
- 修复：`try: import tomllib; except ImportError: import tomli as tomllib`（dev 依赖补 `tomli; python_version<'3.11'`），或把 `requires-python` 提到 `>=3.11`。运行时不受影响，故不单独打回。

### N1（nice to have）依赖守卫的字符串解析对 `~=` 误报
- 位置：`tests/test_sources.py:64`。
- 具体案例：若 `pyproject.toml` 写成 `pyyaml~=6.0`（合法 PEP 440），`d.split(">=")[0].split("==")[0].strip().lower()` 得到 `pyyaml~=6.0` ≠ `pyyaml` → 守卫断言失败，即使依赖已声明。当前是 `pyyaml>=6`，不触发。
- 修复：用 `re.split(r"[<>=!~ ]", d, 1)[0].lower() == "pyyaml"` 或 `packaging.requirements.Requirement`。

## 四、四条工作区硬约束

| 约束 | 结果 | 证据 |
|---|---|---|
| 判据在真实数据上触发（有负向对照） | 过 | tmp 非空 YAML + 真实 `server.list_recruitment_sources()`；旧树 `7d1d4d4^` 同用例 2 failed（`DID NOT RAISE` / `['pydantic>=2.0']`） |
| 验证链到真正判定那一环 | **不过 → block** | 交付 HEAD 0 个 check-run；implement gate 的 ci 是基线 `b93d830` 的 run 48921504519；见 M1 |
| 闭环有探针与定时读者 | 未证 | `fd_recruitment_mcp/probe.py:53-58` 会在缺 yaml 时走 `_probe` → `unexpected` / exit 1，但本仓无 CLI/workflow 定时跑它；本 change 未新增调度。不单独作为打回理由，下一轮需说明是否接受「工具调用即报错」作为闭环。 |
| 抓数据走爬虫平台不手搓 Job | 不适用 | 本 change 不抓数据、不起 Job。 |

## 五、卡片四约束（只改点名文件 / 未跑全量 / 未合并 main / 未 commit）

- 只改点名文件：交付 commit `cf449c8` 仅 `tasks.md` + `tests/test_sources.py`，均在白名单；`b93d830..HEAD` 另有 `openspec/changes/recruitment-entry-wire-compat/*`（另一 change/并行会话的立项文档），不是本 change 的交付，未计入越界。
- 未跑全量测试：worker 未跑（tasks.md:45 明示），全量交 CI；但交付 HEAD 无 CI（M1）。
- 未合并 main：`git log --merges b93d830..HEAD` 为空。
- 未 commit：worker 未 commit；`cf449c8` author=`tide-collector`。

## 六、解除条件

1. 在交付 HEAD（或包含该 HEAD 的 PR head）跑 `test` workflow，3.11/3.12 双绿，贴 run URL 与结论；或提供覆盖 `2d6035f` 树的 `--ci-snapshot` 结果。
2. 修正 `notes/verify-1797044148965.md` 的 verifier/CI 表述，由 verify 卡真实落 `wave_reviews` 行。
3. （S1）补 3.10 的 tomllib 兼容或提高 `requires-python`。

## 七、环境注记

- `/usr/bin/python3` = 3.9.6，无 pytest/tomllib；本记录所有 pytest 均用 `/opt/homebrew/bin/python3`（3.14.3 / pytest 9.2.0）。
- `ocr` CLI 不存在 → 按 `ocr-code-review-delegate` 降级纪律逐文件自审，报数标 `ocr-unavailable`，未声称跑过 ocr 管线。
- `fd-memory` 的 `memory_write_page` 本会话未接入（tool_search 无该工具），未伪造调用；留痕走卡片指定的 `tide review-state`。

## 八、台账落点

- `tide review-state bl-recruitment-fail-closed--review --verdict fail --reasons "..." --as tide-reviewer --db /Users/chengsishi/.facet/tide.db` → 输出「打回（不可合）· 第 1 轮 · reviewer=tide-reviewer」，`EXIT_CODE=1`（1=打回已落）。
- `wave_reviews` 行：`task_id=bl-recruitment-fail-closed--review`，`change_id=recruitment-fail-closed`，`reviewer=tide-reviewer`，`verdict=block`，`round=1`。
