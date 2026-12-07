import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import store


def _conn(tmp_path):
    return store.connect(str(tmp_path / "pairing.db"))


def test_expired_code_rejected(tmp_path):
    """§1.2 过期码不可校验。"""
    c = _conn(tmp_path)
    code = store.create_pairing_code(c, "user1", 60)["code"]
    # 手动把 expires_at 拨到过去，模拟 10 分钟 TTL 到期
    c.execute("UPDATE pairing_codes SET expires_at=? WHERE code=?",
              ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), code))
    c.commit()
    assert store.validate_pairing_code(c, code, "user1") is None


def test_reused_code_rejected(tmp_path):
    """§1.2 一次性：消费后再次校验/消费必失败。"""
    c = _conn(tmp_path)
    code = store.create_pairing_code(c, "user1", 600)["code"]
    assert store.consume_pairing_code(c, code) is True
    assert store.validate_pairing_code(c, code, "user1") is None
    assert store.consume_pairing_code(c, code) is False


def test_wrong_user_rejected(tmp_path):
    """§1.2 码绑定 user_id，错用户校验失败。"""
    c = _conn(tmp_path)
    code = store.create_pairing_code(c, "user1", 600)["code"]
    assert store.validate_pairing_code(c, code, "user2") is None
    # 错用户也无法消费别的用户的码
    assert store.consume_pairing_code(c, code) is True
    assert store.validate_pairing_code(c, code, "user1") is None