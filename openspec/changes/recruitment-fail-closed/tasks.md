# 任务：recruitment-fail-closed

- [x] 1.1 `load_sources` 在 PyYAML 缺失时 fail-closed：改为 `raise RuntimeError(...)`，不再 `raw = DEFAULT_SOURCES` 静默回退 — **verify**: `python3 -m pytest tests/test_sources.py -q`
  - 改动：`fd_recruitment_mcp/sources.py:60-86`——`import yaml` 单独 try/except `ImportError`，
    `safe_load` 移出 try；抛出点 `fd_recruitment_mcp/sources.py:73-75`，文案
    `PyYAML is required for source registry (fail-closed): pip install pyyaml`。
    空文件 / 文件不存在仍走 `DEFAULT_SOURCES`（`sources.py:77-78`），本轮不动（design.md 决策 4）。
  - 单测两态：
    - `tests/test_sources.py:18 ::test_load_sources_reads_yaml_registry`——临时 YAML 的
      `legal_basis: "TMP-MARKER-读自 YAML"` 内置矩阵里不存在，拿到它只能是 YAML 解析成功。
    - `tests/test_sources.py:37 ::test_load_sources_fails_closed_when_pyyaml_missing`——
      `monkeypatch.setitem(sys.modules, "yaml", None)` 令 `import yaml` 抛 `ImportError`，
      断言 `RuntimeError` 且 message 匹配 `PyYAML is required`。用例自带非空 YAML 夹具
      （`tmp_path/"sources.yaml"`），判事对象就是「文件在场 + 依赖缺失」这个分支本身，
      不依赖仓内 `sources.yaml` 当前内容（默认路径解析由 `::test_list_recruitment_sources_seven_modes` 覆盖）。
  - 红（未改代码前）：`/opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q` →
    **1 failed, 24 passed**，失败点 `DID NOT RAISE RuntimeError`（旧代码返回了 DEFAULT_SOURCES 7 条）。
  - 绿（改后）：同命令 → **25 passed in 1.72s**；补 1.2 后复跑 → **26 passed in 1.73s**。
- [x] 1.2 显式声明运行期依赖 `pyyaml>=6`（fail-closed 的前提，否则干净镜像每次调用必崩）— **verify**: pyproject 静态守卫测试
  - 事实：`pyproject.toml` 原 `dependencies = ["pydantic>=2.0"]`；扫本机全部已装发行版的
    `Requires-Dist`，只有 `pytest` 以 `extra == "dev"` 带 pyyaml，`.[mcp]` 链路无包带它；
    `Dockerfile:11` 是 `pip install ".[mcp]"`，`.github/workflows/test.yml:19` 是 `.[mcp,dev]`。
    ⇒ 不声明则「缺 PyYAML」不是环境事故而是常态，fail-closed 会变成必然崩溃。
  - 改动：`pyproject.toml:17-22` 增 `"pyyaml>=6"`。
  - 守卫：`tests/test_sources.py:58 ::test_pyproject_declares_pyyaml_dependency` 读真实
    `pyproject.toml` 的 `[project].dependencies` 并点名 `pyyaml`。
    反证（同一断言跑在基线 pyproject 上）：`git show HEAD:pyproject.toml` → deps `['pydantic>=2.0']`
    → `guard would PASS? False`。
  - 绿：`/opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q` → **26 passed in 1.73s**。
- [x] 1.3 review：diff 自查（只动两处代码 + 一个依赖声明，无越界）— **verify**: `git diff --check` + `git status --short`
  - 本 change 改动（`git diff --numstat`）：`fd_recruitment_mcp/sources.py` +11/−5、
    `tests/test_sources.py` +37/−1、`pyproject.toml` +3/−0。
  - 基线遗留脏文件（**不是本 change**）：`tests/test_career_compat_entry.py` 在我开工前即为 `M`
    （别的会话 career wave 在途），我未触碰、也不会 `git add`；另有无关键 `.facet*` 未跟踪文件。
  - 事实补充（复跑复核）：`7d1d4d4` 实际含该文件 `+35`（career wave 1.1「面议→null」用例 +
    验证注释），是 tide 白名单把它带进了本 change 的提交，非本 change 逻辑；本 change 自身 diff 只涉
    `sources.py` / `tests/test_sources.py` / `pyproject.toml` 三处。
  - `git diff --check` → rc=0。
- [x] 1.4 verify：strict 校验 + 单文件测试复跑 — **verify**: `openspec validate recruitment-fail-closed --strict` + pytest
  - `openspec validate "recruitment-fail-closed" --strict` → `Change 'recruitment-fail-closed' is valid`，rc=0。
  - `/opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q` → **26 passed in 1.73s**。
  - 未验到的一环（如实标注）：干净安装/镜像里 `pip install .[mcp]` 是否真装上 pyyaml —— 本机不建（8GB，
    且规则禁 build），判事的是 CI `pip install -e '.[mcp,dev]'` 与镜像构建；本机证据只到
    「依赖已声明 + 静态守卫测试绿」。
  - 本机未跑全量 pytest（规则禁止）；全量交 CI。

## 验证记录（2026-12-12）

```
$ /opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q     # 改代码前（只加了新测试）
..F......................
1 failed, 24 passed in 1.79s
E   Failed: DID NOT RAISE RuntimeError        # tests/test_sources.py:40

$ /opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q     # 改 sources.py 后
25 passed in 1.72s

$ /opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q     # 补 pyyaml 声明 + 守卫测试后
26 passed in 1.73s

$ openspec validate recruitment-fail-closed --strict
Change 'recruitment-fail-closed' is valid   (rc=0)
```

## 复跑记录（2026-12-12 · wave backlog-1797043974016-sn07fa · HEAD b93d830）

实施已在 `7d1d4d4`（`git merge-base --is-ancestor 7d1d4d4 HEAD` → 真）落地，本轮无代码 delta；
只把 fail-closed 用例改成自带夹具（去掉对仓内 `sources.yaml` 内容的隐式依赖），并留复跑证据。

```
$ /opt/homebrew/bin/python3 -m pytest tests/test_sources.py -q          # 树内（绿）
26 passed in 1.70s

# 红：隔离临时树（git archive 7d1d4d4^ + 当前 test_sources.py，不动工作树）
$ python3 -m pytest tests/test_sources.py -q
E   Failed: DID NOT RAISE RuntimeError            # tests/test_sources.py:54（临时树行号）
E   AssertionError: ['pydantic>=2.0']             # pyproject 未声明 pyyaml
2 failed, 24 passed in 1.69s
# 单条复证：::test_load_sources_fails_closed_when_pyyaml_missing → 1 failed in 0.09s

$ /opt/homebrew/bin/openspec validate recruitment-fail-closed --strict
Change 'recruitment-fail-closed' is valid   (rc=0)
```

未验到的一环同 1.4：干净安装/镜像是否真装 pyyaml 本机不建，判事的是 CI `pip install -e '.[mcp,dev]'`。

