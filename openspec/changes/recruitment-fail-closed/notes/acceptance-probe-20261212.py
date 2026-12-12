#!/usr/bin/env python3
"""真实判点探针 — recruitment-fail-closed（验证岗，2026-12-12）。

每个判点都是一个**子进程**跑生产入口（不用 pytest、不 monkeypatch）：
  J1  Scenario 1（fail-closed）：仓内真实树 + 真实 1947B sources.yaml +
      PyYAML 不可用（PYTHONPATH 上的 yaml.py 导入即 ImportError）
      → server.list_recruitment_sources() 必须抛 RuntimeError("PyYAML is required …")
  J1b 同一场景，操作面入口：`python -m fd_recruitment_mcp.cli sources` → 非 0 退出 + 同一 RuntimeError
  J2  Scenario 1 负向对照：改前树（git b1cd3d2 = 7d1d4d4^，fail-open 版本）+ 同样的
      PyYAML 缺失 → 返回 7 条内置 DEFAULT_SOURCES（证明判点能分辨改前/改后）
  J3  Scenario 2（YAML 驱动）：包的临时副本，其 sources.yaml 第一条 legal_basis
      改成 VERIFIER-MARKER-… → load_sources() 必须返回该 marker，且 marker 不在 DEFAULT_SOURCES 里
  J4  Scenario 3（缺 legal_basis）：包的临时副本删掉第一条的 legal_basis →
      load_sources() 抛 ValueError；server 面（_wrap）把它映射为 rejected/invalid_payload

跑法：
  /opt/homebrew/bin/python3 openspec/changes/recruitment-fail-closed/notes/acceptance-probe-20261212.py
退出码 0 = 全部判点 PASS；1 = 有判点 FAIL。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
PY = sys.executable
PREFIX_SHA = "b1cd3d2"  # 7d1d4d4^：fail-closed 之前的 fail-open 树
MARKER = "VERIFIER-MARKER-20261212-读自文件"

results: list[dict] = []


def run(argv: list[str], cwd: Path, extra_path: list[Path], env_extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(str(p) for p in extra_path)
    env["FD_RECRUITMENT_DB"] = str(Path(tempfile.gettempdir()) / "verifier-probe.db")
    env.pop("PYTHONWARNINGS", None)
    if env_extra:
        env.update(env_extra)
    p = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True, timeout=120)
    return {"cmd": " ".join(argv), "cwd": str(cwd), "rc": p.returncode,
            "stdout": p.stdout.strip(), "stderr_tail": p.stderr.strip()[-600:]}


def judge(jid: str, scenario: str, res: dict, ok: bool, expect: str, note: str = "") -> None:
    row = {"id": jid, "scenario": scenario, "ok": bool(ok), "expect": expect,
           "rc": res["rc"], "cmd": res["cmd"], "stdout": res["stdout"],
           "stderr_tail": res["stderr_tail"], "note": note}
    results.append(row)
    print(f"[{'PASS' if ok else 'FAIL'}] {jid} ({scenario}) rc={res['rc']} — {expect}")
    if res["stdout"]:
        print("   stdout: " + res["stdout"].replace("\n", " | ")[:400])
    if res["stderr_tail"] and not ok:
        print("   stderr: " + res["stderr_tail"].replace("\n", " | ")[:400])


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shim_dir(root: Path) -> Path:
    """一个导入即 ImportError 的 yaml 模块：真实进程缺依赖，不是 monkeypatch。"""
    d = root / "shim"
    d.mkdir(parents=True, exist_ok=True)
    (d / "yaml.py").write_text(
        "raise ImportError(\"No module named 'yaml' (verifier probe: PyYAML absent)\")\n",
        encoding="utf-8")
    return d


def copy_pkg(root: Path, name: str) -> Path:
    dst = root / name
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO / "fd_recruitment_mcp", dst / "fd_recruitment_mcp",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dst


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="failclosed-verify-"))
    print(f"# repo={REPO}")
    print(f"# python={PY} ({sys.version.split()[0]})")
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    real_yaml = REPO / "fd_recruitment_mcp" / "sources.yaml"
    print(f"# HEAD={head}")
    print(f"# sources.yaml={real_yaml.stat().st_size}B sha256={sha256(real_yaml)[:16]}…")
    try:
        import yaml  # noqa: F401
        print(f"# host PyYAML importable: yes ({yaml.__version__})")
    except ImportError:
        print("# host PyYAML importable: no")

    shim = shim_dir(tmp)

    # ── J1: Scenario 1, MCP 工具函数（server.list_recruitment_sources）
    code_server = (
        "import json,sys\n"
        "from fd_recruitment_mcp import server\n"
        "try:\n"
        "    out = server.list_recruitment_sources()\n"
        "except BaseException as e:\n"
        "    print(json.dumps({'raised':type(e).__name__,'message':str(e),"
        "'cause':type(e.__cause__).__name__ if e.__cause__ else None}, ensure_ascii=False)); sys.exit(17)\n"
        "print(json.dumps({'returned':out.get('status'),'sources':len(out.get('sources') or [])}, ensure_ascii=False))\n"
    )
    r1 = run([PY, "-c", code_server], REPO, [REPO, shim])
    payload1 = {}
    try:
        payload1 = json.loads(r1["stdout"].splitlines()[-1]) if r1["stdout"] else {}
    except Exception:
        payload1 = {}
    ok1 = (r1["rc"] == 17 and payload1.get("raised") == "RuntimeError"
           and "PyYAML is required" in str(payload1.get("message"))
           and "sources" not in payload1)
    judge("J1", "S1 注册表在场/缺 PyYAML", r1, ok1,
          "RuntimeError 含 'PyYAML is required'，不回退 DEFAULT_SOURCES",
          f"raised={payload1.get('raised')} cause={payload1.get('cause')}")

    # ── J1b: 同一场景，CLI 进程
    r1b = run([PY, "-m", "fd_recruitment_mcp.cli", "sources"], REPO, [REPO, shim])
    ok1b = (r1b["rc"] != 0 and "RuntimeError: PyYAML is required" in r1b["stderr_tail"]
            and '"sources"' not in r1b["stdout"])
    judge("J1b", "S1 注册表在场/缺 PyYAML（CLI 面）", r1b, ok1b,
          "非 0 退出 + 同一 RuntimeError，stdout 无 sources 列表")

    # ── J2: 负向对照，改前树（fail-open）
    pre = tmp / "pre"
    pre.mkdir()
    archive = subprocess.run(["git", "-C", str(REPO), "archive", PREFIX_SHA],
                             capture_output=True)
    subprocess.run(["tar", "-x", "-C", str(pre)], input=archive.stdout, check=True)
    r2 = run([PY, "-c", code_server], pre, [pre, shim])
    payload2 = {}
    try:
        payload2 = json.loads(r2["stdout"].splitlines()[-1]) if r2["stdout"] else {}
    except Exception:
        payload2 = {}
    ok2 = (r2["rc"] == 0 and payload2.get("returned") == "ok" and payload2.get("sources") == 7)
    judge("J2", "S1 负向对照（改前 fail-open 树）", r2, ok2,
          "同样缺 PyYAML → 静默返回 7 条 DEFAULT_SOURCES（判点有分辨力）",
          f"pre-fix tree = git {PREFIX_SHA}")

    # ── J3: Scenario 2, YAML 内容生效
    tree3 = copy_pkg(tmp, "tree-s2")
    y3 = tree3 / "fd_recruitment_mcp" / "sources.yaml"
    text3 = y3.read_text(encoding="utf-8")
    assert 'legal_basis: "用户自行提供文本；不接入平台"' in text3
    y3.write_text(text3.replace('legal_basis: "用户自行提供文本；不接入平台"',
                                f'legal_basis: "{MARKER}"', 1), encoding="utf-8")
    code_yaml = (
        "import json\n"
        "from fd_recruitment_mcp import sources as S\n"
        "rows = S.load_sources()\n"
        "print(json.dumps({'n':len(rows),'first_legal_basis':rows[0].legal_basis,"
        "'marker_in_defaults':any(e['legal_basis']==rows[0].legal_basis for e in S.DEFAULT_SOURCES)}, ensure_ascii=False))\n"
    )
    r3 = run([PY, "-c", code_yaml], tmp, [tree3])
    payload3 = {}
    try:
        payload3 = json.loads(r3["stdout"].splitlines()[-1]) if r3["stdout"] else {}
    except Exception:
        payload3 = {}
    ok3 = (r3["rc"] == 0 and payload3.get("n") == 7
           and payload3.get("first_legal_basis") == MARKER
           and payload3.get("marker_in_defaults") is False)
    judge("J3", "S2 PyYAML 可用/按文件内容加载", r3, ok3,
          f"legal_basis 取文件原文 '{MARKER}'，且不在 DEFAULT_SOURCES")

    # ── J4: Scenario 3, 缺 legal_basis
    tree4 = copy_pkg(tmp, "tree-s3")
    y4 = tree4 / "fd_recruitment_mcp" / "sources.yaml"
    text4 = y4.read_text(encoding="utf-8")
    y4.write_text(text4.replace('  legal_basis: "用户自行提供文本；不接入平台"\n', "", 1),
                  encoding="utf-8")
    code_missing = (
        "import json,sys\n"
        "from fd_recruitment_mcp import sources as S, server\n"
        "try:\n"
        "    S.load_sources()\n"
        "except BaseException as e:\n"
        "    env = server.list_recruitment_sources()\n"
        "    print(json.dumps({'raised':type(e).__name__,'message':str(e),"
        "'server_face':env}, ensure_ascii=False)); sys.exit(17)\n"
        "print(json.dumps({'raised':None}, ensure_ascii=False))\n"
    )
    r4 = run([PY, "-c", code_missing], tmp, [tree4])
    payload4 = {}
    try:
        payload4 = json.loads(r4["stdout"].splitlines()[-1]) if r4["stdout"] else {}
    except Exception:
        payload4 = {}
    env4 = payload4.get("server_face") or {}
    ok4 = (r4["rc"] == 17 and payload4.get("raised") == "ValueError"
           and "missing legal_basis" in str(payload4.get("message"))
           and env4.get("status") == "rejected" and env4.get("code") == "invalid_payload")
    judge("J4", "S3 条目缺 legal_basis 仍被拒绝", r4, ok4,
          "load_sources 抛 ValueError；server 面映射 rejected/invalid_payload",
          f"server_detail={env4.get('detail')}")

    # ── 背景事实：仓内真实 sources.yaml 的内容是否可区分于内置矩阵
    code_same = (
        "import json\n"
        "from fd_recruitment_mcp import sources as S\n"
        "rows = [r.model_dump() for r in S.load_sources()]\n"
        "norm = lambda e: (e['source'],e['mode'],e['operator'],e['status'],e['auth'],"
        "e['legal_basis'],tuple(e.get('fields') or []),e.get('reason'))\n"
        "print(json.dumps({'identical_to_defaults':[norm(e) for e in rows]==[norm(e) for e in S.DEFAULT_SOURCES],"
        "'n':len(rows)}, ensure_ascii=False))\n"
    )
    r0 = run([PY, "-c", code_same], REPO, [REPO])
    print(f"# real sources.yaml vs DEFAULT_SOURCES: {r0['stdout']}")

    shutil.rmtree(tmp, ignore_errors=True)
    failed = [r["id"] for r in results if not r["ok"]]
    print("\n## summary: " + ("; ".join(f"{r['id']}={'PASS' if r['ok'] else 'FAIL'}" for r in results)))
    print(f"## {len(results) - len(failed)}/{len(results)} judges PASS"
          + (f" — FAIL: {', '.join(failed)}" if failed else ""))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
