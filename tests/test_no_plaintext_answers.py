"""§6.4 答案与简历隐私：云端只存哈希、请求答案不落日志、执行器内存用后即弃。

grep 型单测：扫源文件确认无明文答案字段落库 / 无答案写日志路径。
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PKG = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp"
BRIDGE = Path(os.environ.get(
    "FD_BRIDGE", "/Users/chengsishi/finddata/fd-recruitment-bridge"))


def _src(name: str) -> str:
    return (PKG / name).read_text(encoding="utf-8")


def test_cloud_schema_stores_only_hashes():
    """云端表只允许 answers_hash/resume_ref_hash，无明文答案/简历列。"""
    schema = _src("store.py")
    assert "answers_hash TEXT NOT NULL" in schema
    assert "resume_ref_hash TEXT NOT NULL" in schema
    # 明文列名不得出现在建表语句里（answers / resume_ref 值列）
    for leak in ("answers TEXT", "resume_ref TEXT", "resume TEXT"):
        assert leak not in schema, f"plaintext column leaked into schema: {leak}"


def test_store_inserts_only_hashes():
    """store.py 的 INSERT 不得携带明文答案值（answers 只以 hash 出现）。"""
    import re
    src = _src("store.py")
    assert "answers_hash" in src
    # 不存在独立的 answers 列（\banswers\b 后不接 _hash）
    assert not re.findall(r"\banswers\b", src), "store.py 出现明文 answers 标识"


def test_server_never_logs_answers():
    """server.py / intents.py 不引入 logging，也不回传答案原文。"""
    for name in ("server.py", "intents.py"):
        src = _src(name)
        assert "import logging" not in src, f"{name} 引入了 logging"
        assert "logger." not in src, f"{name} 有 logging 调用"
    # preview 只回传字段名（answers_fields），不回答案原文
    assert '"answers_fields"' in _src("intents.py")
    assert '"answers": answers' not in _src("intents.py")


def test_bridge_logging_masks_answers():
    """bridge 日志脱敏键覆盖答案字段（§6.4：请求里的答案不写日志）。"""
    logging_mod = BRIDGE / "fd_recruitment_bridge" / "logging.py"
    if not logging_mod.exists():
        import pytest
        pytest.skip("bridge 仓不在本机工作区")
    src = logging_mod.read_text(encoding="utf-8")
    assert "SENSITIVE_KEYS" in src
    for key in ("answer", "answers"):
        assert f'"{key}"' in src, f"SENSITIVE_KEYS 未覆盖 {key}"
    # 答案值不得整段进入日志：脱敏过滤器处理 JSON 键值对
    assert "PIIMaskingFilter" in src


def test_executor_memory_discards_answers():
    """执行器只从意图 payload 读答案，不落盘、不缓存跨轮次（内存用后即弃）。"""
    runtime = (BRIDGE / "fd_recruitment_bridge" / "runtime.py")
    if not runtime.exists():
        import pytest
        pytest.skip("bridge 仓不在本机工作区")
    src = runtime.read_text(encoding="utf-8")
    # 答案仅从内存 payload 读取，无写文件 / 持久化调用
    assert '.get("answers")' in src
    assert "open(" not in src.replace("capture_output", "")  # 无文件写入答案
    # run 循环每轮覆盖 intent，last_used 只记来源与时间，不存答案
    assert "answers" not in src.split("def run")[1].split("last_used")[0]