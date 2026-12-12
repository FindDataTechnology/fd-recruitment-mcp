# 验证记录：recruitment-fail-closed

verdict: block

- 角色：tide-verifier（验证岗）
- 卡片：`bl-recruitment-fail-closed--verify`（legacy change 的 verify 行，无 tasks.yaml）
- 波次：`backlog-1797043974016-sn07fa`
- 基线：`b93d8301ab8861bd992a0b9fcfabc368add83053`
- 分支：`integrate/recruitment-boss`
- 验证时 HEAD：`2d6035fbe9142949bf7db56438c52af52ba0bfcd`（= `origin/integrate/recruitment-boss`）
- 判事对象：`openspec/changes/recruitment-fail-closed/{proposal,design,tasks,specs}` + 工作树
- 一句话结论：**acceptance 3/3 Scenario 打到真实判点且全过（5/5 判点）；CI 对交付树 0 个 run、0 个 check-run → 硬判据「CI 绿」不成立，本卡不写通过行。**

## 一、完成判据对照

| 判据 | 结论 | 依据 |
|---|---|---|
| CI 绿（公开仓真实 run，不是本地测试） | **不成立（BLOCKED）** | `gh run list --commit 2d6035f…` → 空；`check-runs.total_count` → `0`；`test` workflow 只在 `push[main]` / `pull_request` 触发、无 `workflow_dispatch`，分支无 open PR ⇒ 交付树取不到 run |
| acceptance 打到真实判点 | **成立** | 5/5 判点：3 个 Scenario + S1 双入口（server 面 / CLI 面）+ 改前树负向对照；全部子进程跑生产入口，见 §二 |
| 结论 | **未完成 → change 保持 ready，不得进 merged** | 本文件不含通过行 |

## 二、acceptance 实跑（命令 + 真实输出）

判点脚本（本次新增，只读证据）：`openspec/changes/recruitment-fail-closed/notes/acceptance-probe-20261212.py`
每个判点都是**子进程**跑生产入口，不用 pytest、不 monkeypatch。

```
$ /opt/homebrew/bin/python3 openspec/changes/recruitment-fail-closed/notes/acceptance-probe-20261212.py
# repo=/Users/chengsishi/finddata/fd-recruitment-mcp
# python=/opt/homebrew/opt/python@3.14/bin/python3.14 (3.14.3)
# HEAD=2d6035fbe9142949bf7db56438c52af52ba0bfcd
# sources.yaml=1947B sha256=b455412885564442…
# host PyYAML importable: yes (6.0.3)
[PASS] J1 (S1 注册表在场/缺 PyYAML) rc=17 — RuntimeError 含 'PyYAML is required'，不回退 DEFAULT_SOURCES
   stdout: {"raised": "RuntimeError", "message": "PyYAML is required for source registry (fail-closed): pip install pyyaml", "cause": "ImportError"}
[PASS] J1b (S1 注册表在场/缺 PyYAML（CLI 面）) rc=1 — 非 0 退出 + 同一 RuntimeError，stdout 无 sources 列表
[PASS] J2 (S1 负向对照（改前 fail-open 树）) rc=0 — 同样缺 PyYAML → 静默返回 7 条 DEFAULT_SOURCES（判点有分辨力）
   stdout: {"returned": "ok", "sources": 7}
[PASS] J3 (S2 PyYAML 可用/按文件内容加载) rc=0 — legal_basis 取文件原文 'VERIFIER-MARKER-20261212-读自文件'，且不在 DEFAULT_SOURCES
   stdout: {"n": 7, "first_legal_basis": "VERIFIER-MARKER-20261212-读自文件", "marker_in_defaults": false}
[PASS] J4 (S3 条目缺 legal_basis 仍被拒绝) rc=17 — load_sources 抛 ValueError；server 面映射 rejected/invalid_payload
   stdout: {"raised": "ValueError", "message": "source entry missing legal_basis: boss/manual_paste", "server_face": {"status": "rejected", "code": "invalid_payload", "detail": "source entry missing legal_basis: boss/manual_paste"}}
# real sources.yaml vs DEFAULT_SOURCES: {"identical_to_defaults": true, "n": 7}

## summary: J1=PASS; J1b=PASS; J2=PASS; J3=PASS; J4=PASS
## 5/5 judges PASS
EXIT=0
```

判点机制（可复跑）：

- **缺 PyYAML 怎么造**：`PYTHONPATH` 前置一个 `yaml.py`，内容只有一行 `raise ImportError(...)`。真实进程里 `import yaml` 抛 `ImportError`，命中 `sources.py:70-75`，不是测试里替换 `sys.modules`。
- **J1** 跑 `server.list_recruitment_sources()`（= `build_mcp()` 注册成 MCP 工具的同一个函数，`server.py:64-70`），仓内真实 1947B `sources.yaml` 在场。
- **J1b** 跑 `python -m fd_recruitment_mcp.cli sources`（`cli.py:59-60`，文档自述「与 MCP 面同一层」）：rc=1，stderr 尾部同一句 RuntimeError，stdout 无 `sources` 键。
- **J2 负向对照** 用 `git archive b1cd3d2`（=`7d1d4d4^`，fail-closed 之前的树）解到临时目录，同一 shim：旧代码 `except ImportError → raw = DEFAULT_SOURCES`，返回 `{"returned":"ok","sources":7}`。证明 J1 判的是改动，不是环境。
- **J3** 把包复制到临时目录、只改它自己的 `sources.yaml` 第一条 `legal_basis` 为 marker，再跑 `load_sources()`：拿到 marker 且 marker 不在 `DEFAULT_SOURCES` 里。
- **J4** 临时副本删掉第一条 `legal_basis`：`load_sources()` 抛 `ValueError`，server 面被 `_wrap` 映射为 `rejected/invalid_payload`。

补充事实（影响判点设计，见 §六 F3）：仓内真实 `sources.yaml` 的内容与 `DEFAULT_SOURCES` **完全相同**（`identical_to_defaults: true`），所以「拿到 7 条」本身分辨不出「读文件」与「回落内置矩阵」——S2 的区分力只能靠 marker 夹具，J3 就是这么做的。

## 三、CI 实跑（命令 + 真实输出）

```
$ gh repo view --json name,visibility,url
{"name":"fd-recruitment-mcp","visibility":"PUBLIC","url":"https://github.com/FindDataTechnology/fd-recruitment-mcp"}

$ gh run list --commit 2d6035fbe9142949bf7db56438c52af52ba0bfcd
（空）

$ gh api repos/FindDataTechnology/fd-recruitment-mcp/commits/2d6035fbe9142949bf7db56438c52af52ba0bfcd/check-runs --jq .total_count
0

$ gh pr list --head integrate/recruitment-boss --state open --json number,state
[]

$ gh run list --commit b93d8301ab8861bd992a0b9fcfabc368add83053 --json …
48921504519 b93d8301a success pull_request test
$ gh run view 48921504519 --json …
{"conclusion":"success","headSha":"b93d8301ab8861bd992a0b9fcfabc368add83053","event":"pull_request",
 "jobs":[{"conclusion":"success","name":"test (3.12)"},{"conclusion":"success","name":"test (3.11)"}],
 "url":"https://github.com/FindDataTechnology/fd-recruitment-mcp/actions/runs/48921504519"}

$ gh run list --branch main --limit 5
48921654014 f78b56fad success push
48921653169 f78b56fad success push

$ head -8 .github/workflows/test.yml
on:
  push:
    branches: [main]
  pull_request:
```

`test` workflow 无 `workflow_dispatch`；分支 HEAD `2d6035f` 已推到 `origin/integrate/recruitment-boss`，但其 PR #6 的 head 是 `b93d830`（已 MERGED），当前无 open PR ⇒ **这个 workflow 结构上不会为 `2d6035f` 触发**，除非开 PR 或由 steward 在合并快照上跑 `--ci-snapshot`。验证岗不 commit / 不 push / 不开 PR，故无法在本轮造出交付树的 run。

已存在的绿与它到底覆盖什么（逐字节核对）：

| 事实 | 命令 | 结果 |
|---|---|---|
| 交付树的生产字节 == CI 绿 commit 的生产字节 | `git diff --stat b93d830..HEAD -- fd_recruitment_mcp/sources.py pyproject.toml` | 空 |
| 交付树相对基线只多测试 delta | `git diff --numstat b93d830..HEAD` | `tests/test_sources.py 17 3`；`openspec/changes/recruitment-fail-closed/tasks.md 29 2`；其余是另一 change 的立项文档 |
| 测试 delta 是什么 | `git diff b93d830..HEAD -- tests/test_sources.py` | 仅 `test_load_sources_fails_closed_when_pyyaml_missing` 从「用仓内 sources.yaml」改为「自带 tmp 夹具（tmp_path）」；断言（RuntimeError + `match="PyYAML is required"`）未变 |
| 生产改动确实在基线里 | `git merge-base --is-ancestor 7d1d4d4 b93d830` | 真（`7d1d4d4` 是 `sources.py` fail-closed + `pyproject` pyyaml 的实施提交） |
| CI 真的全量跑过并装到 pyyaml | `gh run view 48921504519 --log \| grep …` | `test (3.12) … 262 passed, 41 skipped in 9.02s`；`test (3.11) … 262 passed, 41 skipped in 7.50s`；`Collecting pyyaml>=6 (from fd-recruitment-mcp==0.1.0)` → `pyyaml-6.0.4` 已装 |

⇒ **生产改动有真实 CI 绿**（run 48921504519，3.11+3.12，262 passed），**但交付树 `2d6035f` 上那份测试文件从未进过 CI**。按「CI 绿」是对被验证树的要求，这一格只能是 BLOCKED，不能拿祖先/主线的绿冒充交付树的绿。

注记（读台账的人必看）：`tide-regate` 的 `ci` 探针判的是 `task.baseSha`（=`b93d830`），所以它会打印 `ci: pass` —— 那是**基线绿**，不是交付树绿。本卡的 block 来自 `acceptance` 的机械项（`notes/verify.md` 无通过行），但**实质阻塞是这一格**。

## 四、逐 Scenario 判定

| # | Scenario（`specs/recruitment-source-registry/spec.md`） | 判点 | 真实输出 | 判定 |
|---|---|---|---|---|
| S1 | 注册表在场但 PyYAML 缺失 → `RuntimeError`，message 含 `PyYAML is required`，不回退 `DEFAULT_SOURCES` | J1 `server.list_recruitment_sources()`、J1b CLI、J2 改前树对照 | `RuntimeError: PyYAML is required for source registry (fail-closed): pip install pyyaml`（cause=ImportError）；CLI rc=1 同句；改前树同环境返回 7 条 | PASS |
| S2 | PyYAML 可用 → 按文件内容加载，`legal_basis` 取文件原文 | J3 临时包副本 + marker `sources.yaml` | `{"n":7,"first_legal_basis":"VERIFIER-MARKER-20261212-读自文件","marker_in_defaults":false}` | PASS |
| S3 | 条目缺 `legal_basis` → `ValueError`，不回退 | J4 临时包副本删 `legal_basis` | `ValueError: source entry missing legal_basis: boss/manual_paste`；server 面 `rejected/invalid_payload` | PASS |

`openspec validate --strict`：`Change 'recruitment-fail-closed' is valid`，rc=0。

## 五、逐 task 判定（`tasks.md`）

| task | 判定 | 证据 |
|---|---|---|
| 1.1 `load_sources` fail-closed | **PASS** | J1/J1b/J2；生产字节 == CI 绿 `b93d830`（run 48921504519，262 passed ×2） |
| 1.2 显式声明 `pyyaml>=6` | **PASS** | `pyproject.toml:19-22`；CI 日志 `Collecting pyyaml>=6 (from fd-recruitment-mcp==0.1.0)` → `pyyaml-6.0.4` 在 3.11/3.12 都装上（tasks.md 1.4 当时标注「本机不建」的那一环，由 run 48921504519 补齐） |
| 1.3 review 自查 | **PASS（只读核对）** | `git show --stat 7d1d4d4` → 4 文件（sources.py / pyproject / test_sources.py / test_career_compat_entry.py）；本 change 自身只涉前三处，白名单内 |
| 1.4 strict + 单文件测试复跑 | **PARTIAL** | `openspec validate --strict` rc=0；`pytest tests/test_sources.py -q` → `26 passed in 1.70s`（**本地**）；tasks.md 把全量交 CI 的那半，交付树无 run → 不成立 |

## 六、Findings

- **F1（阻塞，同 review M1）**：交付树的 `tests/test_sources.py`（`git diff b93d830..HEAD` = +17/−3）无任何 CI run。生产字节有绿，测试 delta 只有本机绿。
- **F2（should fix，同 review S1）**：`tests/test_sources.py:60 import tomllib`，而 `pyproject.toml` 写 `requires-python = ">=3.10"`；`tomllib` 3.11 才进标准库。本机无 3.10 解释器，用 3.9.6 演示同类错：`/usr/bin/python3 -c "import tomllib"` → `ModuleNotFoundError: No module named 'tomllib'`。CI matrix 只有 3.11/3.12，掩盖了 3.10。运行时代码不 import tomllib，故不单独打回。
- **F3（记录）**：仓内真实 `sources.yaml` 与 `DEFAULT_SOURCES` 内容完全相同（`identical_to_defaults: true`），单看「7 条」无法分辨读文件/回落；S2 的判点必须带 marker 夹具（J3 已如此）。
- **F4（记录）**：MCP transport 面本轮未跑——`fastmcp` 不在本机解释器：
  `/opt/homebrew/bin/python3 -c "from fd_recruitment_mcp.server import serve_cli; serve_cli(['--transport','http','--port','8811'])"` → `ModuleNotFoundError: No module named 'fastmcp'`（`server.py:338`）。判点改用 `server.list_recruitment_sources()`（注册为 MCP 工具的函数本体）+ CLI。装 `.[mcp]` 属环境变更，不在验证岗范围。
- **F5（不适用）**：仓库无 Web UI（`grep -rn "text/html\|render_template\|StaticFiles" fd_recruitment_mcp/*.py` → 空），http transport 也只有 `/health` + JSON 端点 ⇒ ego-browser「复用登录态跑核心流程」对 MCP/CLI 工具面不适用，无截图/录屏。

## 七、解除条件（要什么才能判通过）

1. 给 `2d6035f`（或包含它的快照）取到一次公开 CI run：开 `integrate/recruitment-boss → main` 的 PR 触发 `test`，或 steward 在合并快照上 `--ci-snapshot`；贴 run id + `test (3.11)` / `test (3.12)` 结论。
2. 重跑本卡；届时 CI 与 acceptance 两格同时成立，才写通过行。

## 八、复跑命令

```bash
cd /Users/chengsishi/finddata/fd-recruitment-mcp
/opt/homebrew/bin/python3 openspec/changes/recruitment-fail-closed/notes/acceptance-probe-20261212.py   # 5/5 判点，EXIT=0
openspec validate recruitment-fail-closed --strict                                                      # rc=0
gh run list --commit 2d6035fbe9142949bf7db56438c52af52ba0bfcd                                          # 空
gh api repos/FindDataTechnology/fd-recruitment-mcp/commits/2d6035f…/check-runs --jq .total_count        # 0
node /Users/chengsishi/finddata/paas-tide/scripts/tide-regate.mjs bl-recruitment-fail-closed--verify --role verifier --db /Users/chengsishi/.facet/tide.db
```

## 九、环境注记

- 解释器：`/opt/homebrew/bin/python3` = 3.14.3（pydantic 2.14.4、PyYAML 6.0.3）；`/usr/bin/python3` = 3.9.6；`.venv` 为空壳（无 pip/pydantic/pyyaml）。
- 本仓 `scripts/` 不存在，`tide-regate.mjs` 实际在 `/Users/chengsishi/finddata/paas-tide/scripts/`；本次以绝对路径、cwd=本仓跑，`process.cwd()` 决定 notes 落点，落在本 change 的 `notes/`。
- 未改功能代码、未勾 `tasks.md`、未 commit、未合并。
