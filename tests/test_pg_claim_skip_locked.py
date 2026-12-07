"""§2.6 队列领取：PG SKIP LOCKED 语句静态断言 + SQLite 等价并发验证。"""
import concurrent.futures
import hashlib
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import intents, server, store


def _intent(i, device_id="d1"):
    return {
        "id": f"i{i}", "user_id": "u1", "device_id": device_id, "source": "boss",
        "job_id": f"j{i}", "resume_ref_hash": "rh", "answers_hash": "ah",
        "payload_hash": "ph", "state": "awaiting_confirmation", "preview": "{}",
        "error_code": None, "result": None, "lease_id": None,
        "lease_expires_at": None, "confirmation_jti": f"jti{i}",
        "created_at": datetime(2026, 12, 7, tzinfo=timezone.utc).isoformat(),
    }


def _queued(db_path, n=10, device_id="d1"):
    c = store.connect(str(db_path))
    for i in range(n):
        it = _intent(i, device_id)
        store.insert_intent(c, it)
        assert store.transition_intent(c, it["id"], "u1", "awaiting_confirmation", "queued")
    c.close()


def _ctx(device_id="d1"):
    return {"user_id": "u1", "device_id": device_id}


def test_pg_sql_uses_skip_locked_and_device_guard():
    sql = store.PG_CLAIM_SQL
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert "LIMIT 1" in sql
    assert "state = 'queued'" in sql
    assert "IN ('claimed', 'running')" in sql
    assert "b.device_id = %s" in sql
    assert "lease_id" in store.PG_CLAIM_UPDATE_SQL


def test_ten_concurrent_claims_only_one_wins(tmp_path):
    """同设备 10 并发领 10 条 queued，只成功 1 条（对应规格验收）。"""
    db = tmp_path / "race.db"
    _queued(db)

    def claim(_):
        c = store.connect(str(db))
        try:
            return intents.claim_next(c, ctx=_ctx())["status"]
        finally:
            c.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(claim, range(10)))
    assert results.count("ok") == 1
    assert results.count("empty") == 9
    c = store.connect(str(db))
    rows = c.execute("SELECT state FROM application_intent").fetchall()
    assert [r[0] for r in rows].count("claimed") == 1
    c.close()


def test_distinct_devices_each_claim_one(tmp_path):
    db = tmp_path / "devices.db"
    _queued(db, n=4, device_id=None)

    def claim(i):
        c = store.connect(str(db))
        try:
            return intents.claim_next(c, ctx=_ctx(f"d{i}"))
        finally:
            c.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        got = list(pool.map(claim, range(4)))
    assert [r["status"] for r in got] == ["ok"] * 4
    assert len({r["intent_id"] for r in got}) == 4


def test_claim_envelope_lease_and_token(tmp_path):
    db = tmp_path / "envelope.db"
    _queued(db, n=1)
    got = intents.claim_next(store.connect(str(db)), ctx=_ctx())
    assert got["state"] == "claimed" and got["lease_id"]
    assert got["lease_expires_in_sec"] == intents.LEASE_TTL_SEC == 60
    assert got["heartbeat_interval_sec"] == intents.HEARTBEAT_INTERVAL_SEC == 15
    parsed = datetime.fromisoformat(got["lease_expires_at"])
    assert 59 <= (parsed - datetime.now(timezone.utc)).total_seconds() <= 61
    assert got["confirmation_token"].startswith("v1.")
    assert server.verify_device_token  # 鉴权与领取同面


def test_device_busy_blocks_second_claim(tmp_path):
    db = tmp_path / "busy.db"
    _queued(db, n=2)
    c = store.connect(str(db))
    assert intents.claim_next(c, ctx=_ctx())["status"] == "ok"
    assert intents.claim_next(c, ctx=_ctx())["status"] == "empty"


def test_bearer_token_hashed_not_plaintext(monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_TOKEN_PEPPER", "pep")
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_ID", "dev-1")
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_TOKEN_HASH", hashlib.sha256(
        b"secret-tokenpep").hexdigest())
    assert server.verify_device_token("secret-token", "dev-1")["device_id"] == "dev-1"
    assert server.verify_device_token("wrong-token") is None
    assert server.verify_device_token("secret-token", "dev-2") is None
    monkeypatch.delenv("FD_RECRUITMENT_DEVICE_TOKEN_HASH")
    assert server.verify_device_token("secret-token") is None  # 未配哈希则 fail closed


def test_bridge_claim_route_registered():
    src = Path(__file__).resolve().parents[1] / "fd_recruitment_mcp" / "server.py"
    text = src.read_text()
    assert 'Route("/v1/bridge/intents/claim"' in text
    assert '"device_revoked"' in text and '"write_disabled"' in text
