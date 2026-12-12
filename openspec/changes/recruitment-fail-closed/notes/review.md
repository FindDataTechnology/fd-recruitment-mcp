# 审核记录：recruitment-fail-closed（round 2）

verdict: pass

- 角色：tide-reviewer（审核岗）
- 卡片：`bl-recruitment-fail-closed--review`（legacy change 的 review 行，无 tasks.yaml）
- 波次：`backlog-1797046913531-1pskrq`
- 基线：`e757b0820dc79a0c8260b022beae35d77a1ece1e`
- 分支：`integrate/recruitment-boss`
- 审核时 HEAD：`e757b0820dc79a0c8260b022beae35d77a1ece1e`；审核期间并行 steward 把分支推进到 `b59b8bbd06701467c44a29de65542ee5a970c6b5`（`chore(openspec)`，13 个文件全在 `openspec/changes/**/notes/`，无代码/测试，无 CI run；产品代码树与 CI 绿的 `e757b08` 相同）。`origin/main` = `e33035bf52d7e021b5dd01dee43e13b740563143`（PR #9 merge，`e757b08` 为其祖先）
- 审核对象：change 四件套 + 最终工作树 + 实现 commit `7d1d4d4` / 交付 commit `cf449c8`
- 一句话：spec 3/3 逐条对上、代码质量无 must-fix、四条工作区约束有真 CI 与负向对照 → PASS。round 1 的 block（M1 交付树无 CI / M2 假 verify 记录）已解除。

## 一、实跑命令与真实输出

| 命令 | 真实输出 |
|---|---|
| `openspec validate recruitment-fail-closed --strict` | `Change 'recruitment-fail-closed' is valid`，rc=0 |
| `python3 -m pytest tests/test_sources.py -q` | `26 passed in 1.69s` |
| `python3 -m pytest tests/test_career_compat_entry.py -q` | `131 passed in 0.28s`（含 7d1d4d4 带入的 +35 用例） |
| `python3 openspec/changes/recruitment-fail-closed/notes/acceptance-probe-20261212.py` | `J1=PASS; J1b=PASS; J2=PASS; J3=PASS; J4=PASS`，`5/5 judges PASS`，EXIT=0 |
| 负向对照：`git archive 7d1d4d4^` + 当前 `tests/test_sources.py`，在 `/tmp/tide-oldtree` 跑 pytest | `2 failed, 24 passed`；`FAILED test_load_sources_fails_closed_when_pyyaml_missing`、`FAILED test_pyproject_declares_pyyaml_dependency`（`:64` `AssertionError`） |
| `gh run view 48926513224 --json headSha,conclusion,jobs` | `headSha=e757b08`（=本轮 HEAD），`success`，`test (3.11)`/`test (3.12)` 双绿 |
| `gh run view --job 150478216538 --log`（3.11） | `Run pytest tests/ -q` → `308 passed, 2 skipped in 7.82s` |
| `gh run view --job 150478216858 --log`（3.12） | `Run pytest tests/ -q` → `308 passed, 2 skipped in 9.97s` |
| `gh run view 48923755601 --json headSha,conclusion` | `headSha=2d6035f`（fail-closed 交付树），`success`，3.11/3.12 双绿 |
| `gh run list --commit e33035b`（origin/main head） | `test` run `48926616580` success（3.12 log `308 passed, 2 skipped`）；`image` run `48926617300` success |
| `gh pr view 7` / `9` | PR #7 `head=2d6035f` merged 03:14Z；PR #9 `head=e757b08` merged 03:42Z（steward 方向：branch → main） |
| `git log --merges b93d830..HEAD` | 空（无 main 合并进分支） |
| `git diff --check b93d830..HEAD` | rc=0 |
| `git show --name-only cf449c8` | 仅 `openspec/changes/recruitment-fail-closed/tasks.md`、`tests/test_sources.py` |
| `git status --short` | 仅 `.facet*` 未跟踪，无产品代码改动（本 review 未改代码） |

## 二、逐条对拍（spec → 最终文件 + 实跑）

| # | Requirement / Scenario（`recruitment-source-registry` delta） | 实现位置 | 判据用例 | 结果 |
|---|---|---|---|---|
| R1 | 来源注册表在 PyYAML 缺失时失败关闭；异常含 `PyYAML is required`；不回退 `DEFAULT_SOURCES` | `fd_recruitment_mcp/sources.py:69-75` | `tests/test_sources.py:37-55` + acceptance J1/J1b | PASS |
| S1 | 注册表在场（非空）+ `import yaml` ImportError → `RuntimeError`，message 含 `PyYAML is required`，调用方拿不到 `SourceSpec` | `sources.py:66-75` | `test_load_sources_fails_closed_when_pyyaml_missing`；J1（server 面）/J1b（CLI 面）真子进程 | PASS |
| S2 | PyYAML 可用 → 按文件内容加载，`legal_basis` 取文件原文 | `sources.py:76` | `test_load_sources_reads_yaml_registry`（`TMP-MARKER-读自 YAML` 不在 `DEFAULT_SOURCES`）；J3 | PASS |
| S3 | 条目缺 `legal_basis` → `ValueError`，不回退 | `sources.py:80-82` | `test_load_sources_rejects_missing_legal_basis`；J4（server 面 `rejected/invalid_payload`） | PASS |

补充：`openspec show recruitment-source-registry --type spec` → not found；delta 是 ADDED 新能力，归档时创建 capability，不是改既有 spec。

## 三、Findings（ponytail 分级）

### S1（should fix，非 block）新守卫测试在声明的 Python 3.10 上不可收集
- 位置：`tests/test_sources.py:60` `import tomllib`；`pyproject.toml:10` `requires-python = ">=3.10"`。
- 具体案例：Python 3.10 解释器跑 `pytest tests/test_sources.py` → `ModuleNotFoundError: No module named 'tomllib'`（tomllib 3.11 才进标准库）；CI matrix 只有 3.11/3.12，掩盖 3.10。
- 修复：`try: import tomllib; except ImportError: import tomli as tomllib`，dev 依赖补 `tomli; python_version<'3.11'`；或把 `requires-python` 提到 `>=3.11`。运行时不受影响，故不 block。

### S2（should fix，非 block）实现 commit 带入并行 change 的测试
- 位置：`tests/test_career_compat_entry.py:369-390`（`test_salary_negotiable_is_null_not_estimated`；`git show --numstat 7d1d4d4` 该文件 +35/−0）。
- 事实：该用例属于 career wave 1.1（「面议→null」），不是本 change 的 Requirement；`tasks.md:33-37` 已披露是 collector 收进来的，文件也在本卡允许清单；`pytest tests/test_career_compat_entry.py -q` → 131 passed，无产品行为影响。
- 修复：后续拆分时把该用例归到 career change 的提交；本轮不 block（严格按 commit 粒度属卫生问题）。

### N1（nice to have）依赖守卫的字符串解析不认 `~=`
- 位置：`tests/test_sources.py:64`。
- 案例：`pyyaml~=6.0` 是合法 PEP 440，`d.split(">=")[0].split("==")[0]` 得到 `pyyaml~=6.0` ≠ `pyyaml` → 守卫误红。当前 `pyyaml>=6` 不触发。

### N2（nice to have）Requirement 正文与实现边界措辞不完全一致
- 位置：`openspec/changes/recruitment-fail-closed/specs/recruitment-source-registry/spec.md:7`（「注册表文件在场」）vs `sources.py:69`（`text.strip()` 非空才 fail-closed）。
- 案例：0 字节 `sources.yaml` + 缺 PyYAML → 走 `DEFAULT_SOURCES`，不抛 `RuntimeError`；`design.md` 决策 4 明确保留该分支，Scenario 也写「非空」，故实现与设计一致、Requirement 正文措辞偏宽。建议把正文改为「非空注册表文件在场」，避免 archive 后读者误解。

## 四、工作区四条硬约束

| 约束 | 判定 | 证据 |
|---|---|---|
| 判据在真实数据上触发（有负向对照） | 过 | J1 用仓内真实 1947B `sources.yaml` + 真子进程；J2 在 `git archive b1cd3d2`（`7d1d4d4^`）同一 shim 下返回 7 条 `DEFAULT_SOURCES`；本机旧树单测 2 failed |
| 验证链到真正判定那一环 | 过 | CI run 48926513224 `headSha=e757b08`（本轮代码 HEAD）3.11/3.12 全量 `308 passed`；run 48923755601 `headSha=2d6035f`（交付树）双绿；`origin/main` e33035b 的 push run 48926616580 也绿。审核期间分支前进到 `b59b8bb`，但该 commit 只有 `openspec/changes/**/notes/`（`git show --stat b59b8bb` 13 files、0 代码/测试），代码树与 e757b08 相同，故 CI 证据覆盖同一代码；b59b8bb 本身无 CI run，是 notes-only 余额，不是「提交在祖先链」的 fallback |
| 闭环有探针与定时读者 | 本 change 未声明新增闭环 | 既有 `fd_recruitment_mcp/probe.py:56-61` 的 `no_legal_mode` 会在缺 yaml 时经 `_probe` → `unexpected`/exit 1，可作探针；仓内无 cron/定时读者（属平台部署层）。本 change 不新增调度，不据此打回；若要闭环需另开 change 接定时读者 |
| 抓数据走爬虫平台不手搓 Job | 不适用 | 本 change 只读本地 YAML，无网络抓取、无 Job |

## 五、卡片四约束（只改点名 / 未跑全量 / 未合并 main / 未 commit）

- 只改点名文件：本 change 声明的 `fd_recruitment_mcp/sources.py`、`tests/test_sources.py`、`pyproject.toml` 均在；交付 commit `cf449c8` 仅 `tasks.md` + `tests/test_sources.py`；实现 commit `7d1d4d4` 额外含 `tests/test_career_compat_entry.py` +35（S2，已披露、在允许清单、非产品代码）。
- 未跑全量测试：worker 未跑（`tasks.md:45` 明示），全量交 CI；CI run 48926513224 的 `pytest tests/ -q` → `308 passed, 2 skipped`（3.11 与 3.12）。
- 未合并 main：`git log --merges b93d830..HEAD` 空；`origin/main` 不是 HEAD 的祖先（HEAD 是 `origin/main` 的祖先）。PR #7/#9 是 steward 把本分支合入 main（方向正确），不是 worker 把 main 合进分支。
- 未 commit：本轮 reviewer 未 commit；交付 `cf449c8` author=`tide-collector`；实现 `7d1d4d4` author=`B3-agent` 属 legacy lane 的历史提交，早于本 review 波次。

## 六、round 1 block 的解除

- M1：round 1 的「交付 HEAD 无 CI」已由 run 48923755601（`2d6035f`，PR #7）与 run 48926513224（`e757b08`，PR #9）解除；HEAD 是 `origin/main`（`e33035b`）的祖先，merge 后 push run 48926616580 也绿。
- M2：round 1 指的假 verifier 记录 `verify-1797044148965.md` 已不在 notes/；现行 `verify.md` 为诚实 block（verify 卡仍 offered，未落 `wave_reviews`）——这是 verify 卡自身未完成，不由本 review 代判。

## 七、台账与工具面

- 台账：`tide review-state bl-recruitment-fail-closed--review --verdict pass --reasons "..." --as tide-reviewer --db /Users/chengsishi/.facet/tide.db`（本文件写完后执行；执行结果见本轮最终回执）。
- `fd-memory` 的 `memory_write_page` 本会话未接入（tool_search 无该工具），未伪造调用；留痕走卡片指定的 `tide review-state` + 本文件。
- `ocr` CLI 不存在 → 按 `ocr-code-review-delegate` 降级纪律逐文件自审（`sources.py`、`tests/test_sources.py`、`pyproject.toml`、`server.py`/`cli.py` 调用点、`probe.py`），未声称跑过 ocr 管线。
- 本 review 未改产品代码、未 commit、未合并。
