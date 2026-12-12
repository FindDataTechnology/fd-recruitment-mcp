# 验证记录：recruitment-fail-closed

verdict: pass

- 角色：tide-verifier（验证岗）
- 卡片：`bl-recruitment-fail-closed--verify`（legacy change 的 verify 行，无 tasks.yaml）
- 波次：`backlog-1797046913531-1pskrq`
- 基线：`e757b0820dc79a0c8260b022beae35d77a1ece1e`
- 分支：`integrate/recruitment-boss`
- 验证时 HEAD：`b59b8bbd06701467c44a29de65542ee5a970c6b5`（= `origin/integrate/recruitment-boss`，比基线只多 13 个 `openspec/changes/**/notes/` 文件，notes 零权重）
- 判事对象：`openspec/changes/recruitment-fail-closed/{proposal,design,tasks,specs}` + 工作树
- 一句话：**CI 绿成立（run 48926513224：`test (3.11)`/`test (3.12)` 各 308 passed；被检树三份关键 blob 与 HEAD 逐字节相同）+ 3/3 Scenario 打到真实判点（5/5 判点，全是子进程真入口）⇒ 完成判据同时成立。**

> 历史：本文件上一版（基线 `b93d830`、交付树 `2d6035f`）判 `block`，唯一实质阻塞是「交付树无 CI run」。
> 本卡以 `e757b08` 为基线重开，该 commit 有 PR #9 的真实 CI run；交付树与它产品代码逐字节一致，阻塞解除。上一版结论作废，不是覆盖事实。

## 一、完成判据对照

| 判据 | 结论 | 依据 |
|---|---|---|
| CI 绿（公开仓真实 run，不是本地测试） | **成立** | run `48926513224`（`event=pull_request`、`headBranch=integrate/recruitment-boss`、`headSha=e757b08`、`conclusion=success`）；`test (3.11)`/`test (3.12)` 双绿，各 `308 passed, 2 skipped`；被检合并树 `c0ac7fc` 的 `sources.py`/`test_sources.py`/`pyproject.toml` blob 与 HEAD 完全相同 |
| acceptance 打到真实判点 | **成立** | 5/5 判点：3 个 Scenario + CLI 面 + 改前树负向对照；全部子进程跑生产入口，见 §三；另有生产探针 `probe.py` 在缺 PyYAML 时 `exit=1` 的真日志行 |
| 结论 | **完成** | `openspec validate --strict` rc=0；本文件含 `verdict: pass` |

## 二、CI 证据（命令 + 真实输出）

```
$ gh repo view --json name,visibility,url
{"name":"fd-recruitment-mcp","url":"https://github.com/FindDataTechnology/fd-recruitment-mcp","visibility":"PUBLIC"}

$ gh run list --commit e757b0820dc79a0c8260b022beae35d77a1ece1e --json databaseId,name,status,conclusion,headSha,event,url
[{"conclusion":"success","databaseId":48926513224,"event":"pull_request",
  "headSha":"e757b0820dc79a0c8260b022beae35d77a1ece1e","name":"test","status":"completed",
  "url":"https://github.com/FindDataTechnology/fd-recruitment-mcp/actions/runs/48926513224"}]

$ gh api repos/FindDataTechnology/fd-recruitment-mcp/commits/e757b08…/check-runs --jq .total_count
2

$ gh run view 48926513224 --json headSha,conclusion,event,jobs,headBranch
headBranch=integrate/recruitment-boss  headSha=e757b08…  conclusion=success  event=pull_request
  test (3.11)  job 150478216538  success
  test (3.12)  job 150478216858  success

$ gh run view --job 150478216538 --log | grep "passed"
test (3.11)  Run pytest tests/ -q  2026-12-12T03:41:53.8853510Z 308 passed, 2 skipped in 7.82s
$ gh run view --job 150478216858 --log | grep "passed"
test (3.12)  Run pytest tests/ -q  2026-12-12T03:41:52.7957221Z 308 passed, 2 skipped in 9.97s

# 依赖声明在干净环境真的装上（tasks 1.4 当时标注「本机不建」的那一环）
$ gh run view --job 150478216538 --log | grep -i pyyaml
Collecting pyyaml>=6 (from fd-recruitment-mcp==0.1.0)
  Downloading pyyaml-6.0.4-…whl
Successfully installed … pyyaml-6.0.4 …
```

CI 到底检的是哪棵树（不是「提交在祖先链」的 fallback）：

```
$ gh run view --job 150478216538 --log | grep "HEAD is now at"
HEAD is now at c0ac7fc Merge e757b0820dc79a0c8260b022beae35d77a1ece1e into 575f100b2236b2118b0186f032b67572150ab478

$ gh api repos/…/commits/c0ac7fc --jq '{sha,parents:[.parents[].sha]}'
{"sha":"c0ac7fcc62419561b8691abed6e9667f4405af38",
 "parents":["575f100b2236b2118b0186f032b67572150ab478","e757b0820dc79a0c8260b022beae35d77a1ece1e"]}

$ # 被检树 blob vs 当前 HEAD blob
tests/test_sources.py          tested=92a4e93b1642a3f631d188a54ac2984cdff0dd8b  HEAD=92a4e93b…  # 相同
fd_recruitment_mcp/sources.py  tested=816048a3cb4d8cafb9eb8cd700a9268193634bb9  HEAD=816048a3…  # 相同
pyproject.toml                 tested=934b4846116179e5b4ba0509ddb0793135bccc49  HEAD=934b4846…  # 相同

$ git diff --stat e757b08…HEAD -- fd_recruitment_mcp tests pyproject.toml Dockerfile .github
（空）
$ git diff --stat e757b08…HEAD
13 files changed, 823 insertions(+), 14 deletions(-)   # 全部在 openspec/changes/**/notes/
```

⇒ 交付内容（生产代码 + 测试 + 依赖声明）与 CI 绿的被检树**逐字节相同**；HEAD 多出的只有 notes（零权重）。
`gh run list --commit b59b8bb…` 为空是因为它只有 notes 且无 open PR（`gh pr list --state open` → `[]`），不构成未覆盖的代码。

## 三、acceptance 证据（逐 Scenario，命令 + 真实输出）

### 3.1 判点脚本（可复跑）

```
$ /opt/homebrew/bin/python3 openspec/changes/recruitment-fail-closed/notes/acceptance-probe-20261212.py
# repo=/Users/chengsishi/finddata/fd-recruitment-mcp
# python=/opt/homebrew/opt/python@3.14/bin/python3.14 (3.14.3)
# HEAD=b59b8bbd06701467c44a29de65542ee5a970c6b5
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

缺 PyYAML 的造法：`PYTHONPATH` 前置一个 `yaml.py`，内容只有 `raise ImportError(...)` —— 真实进程 `import yaml` 失败，
不是 pytest 里替换 `sys.modules`。每个判点都是子进程跑生产入口，不用 pytest、不 monkeypatch。

### 3.2 独立复证（本轮 verifier 自己另跑一遍，不复用上面脚本）

S1 主判点（真实 1947B `sources.yaml` + 自建 shim）：

```
$ T=$(mktemp -d); mkdir -p "$T/shim"; printf 'raise ImportError("No module named yaml (independent verifier shim)")\n' > "$T/shim/yaml.py"
$ PYTHONPATH="$PWD:$T/shim" /opt/homebrew/bin/python3 -c "
from fd_recruitment_mcp import sources as S
print('yaml_path=',S.SOURCES_YAML,'bytes=',S.SOURCES_YAML.stat().st_size)
try: print('NO_RAISE rows=',len(S.load_sources()))
except BaseException as e: print('RAISED',type(e).__name__,'|',e)"
yaml_path= /Users/chengsishi/finddata/fd-recruitment-mcp/fd_recruitment_mcp/sources.yaml bytes= 1947
RAISED RuntimeError | PyYAML is required for source registry (fail-closed): pip install pyyaml

$ PYTHONPATH="$PWD:$T/shim" /opt/homebrew/bin/python3 -m fd_recruitment_mcp.cli sources
  File ".../fd_recruitment_mcp/sources.py", line 73, in load_sources
    raise RuntimeError("PyYAML is required for source registry (fail-closed): pip install pyyaml") from exc
RuntimeError: PyYAML is required for source registry (fail-closed): pip install pyyaml
RC=1
```

S1 负向对照（改前树 `b1cd3d2` = `7d1d4d4^`，同 shim，cwd 在归档树内保证导入的是旧包）：

```
$ git archive b1cd3d2 | tar -x -C "$T"; ( cd "$T" && PYTHONPATH="$T:$T/shim" python3 -c "
import fd_recruitment_mcp; from fd_recruitment_mcp import sources as S
print('module from:',S.__file__); print('NO_RAISE rows=',len(S.load_sources()))" )
archived sources.py sha256 = a022ad47d79d2b2f…   current = f7d9854316d641f0…
module from: /private/var/…/tmp.OV41mfXnnU/fd_recruitment_mcp/sources.py
NO_RAISE rows= 7 | fail-open confirmed on pre-fix tree
RC=0
```

（注：第一次跑时 cwd 在仓内，`-c` 把 cwd 放 sys.path 首位，导到了当前包 → 已改为 cwd=归档树重跑，上面的输出才是旧树。）

S2（真实 PyYAML + 临时 YAML 的 marker）：

```
$ /opt/homebrew/bin/python3 -c "from pathlib import Path; from fd_recruitment_mcp import sources as S; rows=S.load_sources(Path('$T/s2.yaml')) …"
n= 1 legal_basis= INDEP-VERIFY-MARKER-S2
marker_in_DEFAULT_SOURCES= False
RC=0
```

S3（临时 YAML 缺 `legal_basis`）：

```
$ /opt/homebrew/bin/python3 -c "from pathlib import Path; from fd_recruitment_mcp import sources as S; …"
RAISED ValueError | source entry missing legal_basis: boss/manual_paste
RC=0
```

### 3.3 生产闭环：既有探针读到 fail-closed（真日志行）

```
$ /opt/homebrew/bin/python3 -m fd_recruitment_mcp.probe
boss manual_paste available: exit=0
linkedin user_export available: exit=0
linkedin official 401 degraded/auth_required: exit=0
boss has an available legal mode (unsupported official_api alone): exit=0
RC=0

$ PYTHONPATH="$PWD:$T/shim" /opt/homebrew/bin/python3 -m fd_recruitment_mcp.probe
boss manual_paste available: exit=0
linkedin user_export available: exit=0
linkedin official 401 degraded/auth_required: exit=0
unexpected: PyYAML is required for source registry (fail-closed): pip install pyyaml: exit=1
RC=1
```

⇒ 缺依赖不再静默：生产探针（`probe.py:56-61` 的 `no_legal_mode` → `_probe` 捕获）直接报 `unexpected … exit=1`。

### 3.4 逐 Scenario 判定

| # | Scenario（`specs/recruitment-source-registry/spec.md`） | 判点 | 真实输出 | 判定 |
|---|---|---|---|---|
| S1 | 注册表在场但 PyYAML 缺失 → `RuntimeError`，message 含 `PyYAML is required`，不回退 `DEFAULT_SOURCES` | J1 `server.list_recruitment_sources()`、J1b CLI、J2 改前树对照；另 §3.2 独立复证 | `RuntimeError: PyYAML is required for source registry (fail-closed): pip install pyyaml`（cause=ImportError）；CLI rc=1 同句；改前树同环境返回 7 条 | **PASS** |
| S2 | PyYAML 可用 → 按文件内容加载，`legal_basis` 取文件原文 | J3 临时包副本 + marker；§3.2 独立 marker | `{"n":7,"first_legal_basis":"VERIFIER-MARKER-20261212-读自文件","marker_in_defaults":false}`；独立 `INDEP-VERIFY-MARKER-S2` 同样命中 | **PASS** |
| S3 | 条目缺 `legal_basis` → `ValueError`，不回退 | J4 临时包副本删 `legal_basis`；§3.2 独立临时 YAML | `ValueError: source entry missing legal_basis: boss/manual_paste`；server 面 `rejected/invalid_payload` | **PASS** |

`openspec validate "recruitment-fail-closed" --strict` → `Change 'recruitment-fail-closed' is valid`，rc=0。
（`openspec context --json` → `root.path=/Users/chengsishi/finddata/fd-recruitment-mcp`，未跨根。）

## 四、核心流程（CLI 真进程；ego-browser 不适用）

```
$ export FD_RECRUITMENT_DB="$T/flow.db"
$ python3 -m fd_recruitment_mcp.cli preview --source boss --capture-mode manual_paste --text-file "$T/boss.txt"
{"status":"ok","draft_id":"ed309e694fcf79cd","job":{…},"missing":[…],"raw_hash":"…","expires_at":"…"}   RC=0
$ python3 -m fd_recruitment_mcp.cli import --draft-id ed309e694fcf79cd
{"status":"ok","job_id":"518d653d35ae927b833779eee7e475443c7f7b6b07afd55b0f15e0a7cfc72543", …}          RC=0
$ python3 -m fd_recruitment_mcp.cli events
{"status":"ok","events":[]}                                                                              RC=0
```

CLI 自述「与 MCP 面同一层」（`cli.py:1`），`sources`/`preview`/`import` 都直接调 `server.*` 同一函数。

ego-browser 不适用（有证据，不是省略）：仓库无任何 Web UI ——
`find . -name "*.html" -not -path "./.git/*"` → 空；`grep -rInE "text/html|StaticFiles|render_template|<\!DOCTYPE|React|vue" --include=*.py --include=*.html --include=*.toml .` → 空。
本仓是 MCP 工具面 + CLI，无登录态可复用、无页面可截图，故无录屏/截图产物。

## 五、逐 task 判定（`tasks.md`）

| task | 判定 | 证据 |
|---|---|---|
| 1.1 `load_sources` fail-closed | **PASS** | §3.2 S1 独立复证（`sources.py:73-75`）+ §3.1 J1/J1b/J2；生产字节 == CI 被检树（blob `816048a3…`） |
| 1.2 显式声明 `pyyaml>=6` | **PASS** | `pyproject.toml:19-22`；CI 日志 `Collecting pyyaml>=6 (from fd-recruitment-mcp==0.1.0)` → `pyyaml-6.0.4` 在 3.11/3.12 均装上（补上 tasks 1.4 当时「本机不建」的那一环） |
| 1.3 review 自查 | **PASS（只读核对）** | `git show --stat 7d1d4d4` → 4 文件（sources.py / pyproject / test_sources.py / test_career_compat_entry.py，末者属并行 career wave，已披露）；`git diff --check` rc=0 |
| 1.4 strict + 测试复跑 | **PASS** | `openspec validate --strict` rc=0；本地 `pytest tests/test_sources.py -q` → `26 passed in 1.65s`；全量由 CI `308 passed, 2 skipped` ×2 承担 |

## 六、Findings（不阻塞，随 change 归档）

- **F1（carry-over，should fix）**：`tests/test_sources.py:60 import tomllib`，`pyproject.toml:11` 写 `requires-python = ">=3.10"`；`tomllib` 3.11 才进标准库，CI matrix 只有 3.11/3.12 掩盖了 3.10。运行时不受影响（`sources.py` 不 import tomllib），故不判红。
- **F2（记录）**：MCP transport 面本机未跑 —— `python3 -c "import fastmcp"` → `ModuleNotFoundError: No module named 'fastmcp'`；CI 环境装的是 `fastmcp-4.2.9` 并跑全量 308 passed，但本轮未单独断言 `/health` 与 transport 端点。
- **F3（记录）**：仓内真实 `sources.yaml` 与 `DEFAULT_SOURCES` 内容完全相同（`identical_to_defaults: true`），单看「7 条」分辨不出读文件/回落；S2 的区分力只能靠 marker 夹具（J3 已如此做）。
- **F4（记录）**：HEAD `b59b8bb` 本身无 CI run（notes-only，`check-runs.total_count=0`）；判 CI 用的是基线 `e757b08` 的 run，且三份关键 blob 与被检合并树逐字节相同 —— 不是「提交在祖先链」的替代。

## 七、复跑命令

```bash
cd /Users/chengsishi/finddata/fd-recruitment-mcp
openspec context --json                                                            # root.path = 本仓
openspec validate recruitment-fail-closed --strict                                  # rc=0
gh run list --commit e757b0820dc79a0c8260b022beae35d77a1ece1e --json databaseId,conclusion,headSha
gh run view 48926513224 --json conclusion,jobs,headSha                             # success; 3.11/3.12 双绿
gh run view --job 150478216538 --log | grep "passed"                               # 308 passed, 2 skipped
/opt/homebrew/bin/python3 openspec/changes/recruitment-fail-closed/notes/acceptance-probe-20261212.py   # 5/5, EXIT=0
/opt/homebrew/bin/python3 -m fd_recruitment_mcp.probe                              # rc=0
node /Users/chengsishi/finddata/paas-tide/scripts/tide-regate.mjs bl-recruitment-fail-closed--verify --role verifier --db /Users/chengsishi/.facet/tide.db
```

## 八、环境注记

- 解释器：`/opt/homebrew/bin/python3` = 3.14.3（PyYAML 6.0.3、pydantic 2.14.4）；`/usr/bin/python3` = 3.9.6。
- 本仓无 `scripts/`，`tide-regate.mjs` 实际在 `/Users/chengsishi/finddata/paas-tide/scripts/`；本轮以绝对路径、cwd=本仓跑，notes 落点由 cwd 决定。
- 未改功能代码、未勾 `tasks.md`、未 commit、未合并；本轮只写 `notes/`。
