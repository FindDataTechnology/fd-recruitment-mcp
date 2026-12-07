"""§1.3 配对设备凭证 + §1.6 云端撤销的单测。

覆盖：pair token 32 字节、只存 sha256(token+pepper) 无明文、重复用码 pairing_code_used、
过期 pairing_code_expired / 错用户 pairing_code_invalid；revoke 之后未领取意图取消、
已领取(claimed/running)停止、复核 token 401（claim 端点的守卫即 find_device_by_token）。
"""
import asyncio
import base64
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from starlette.requests import Request

from fd_recruitment_mcp import server, store

PEPPER = "test-pepper"


def _conn(tmp_path):
    return store.connect(str(tmp_path / "pair.db"))


def _req(body=None, headers=None):
    hdrs = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    payload = json.dumps(body).encode() if body is not None else b""
    scope = {"type": "http", "method": "POST", "headers": hdrs}

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    return Request(scope, receive=receive)


def _call(handler, body=None, headers=None):
    resp = asyncio.run(handler(_req(body, headers)))
    return resp.status_code, json.loads(resp.body.decode())


def _intent(c, device_id="d1", state="awaiting_confirmation"):
    return store.insert_intent(c, {
        "id": f"i-{state}-{device_id}", "user_id": "u1", "device_id": device_id,
        "source": "boss", "job_id": "j1", "resume_ref_hash": f"r-{state}", "answers_hash": "a1",
        "payload_hash": "p1", "state": state, "preview": "{}", "error_code": None,
        "result": None, "lease_id": None, "lease_expires_at": None,
        "created_at": "2026-12-07T00:00:00Z"})


def test_pair_stores_peppered_hash_and_returns_token_once(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "pair.db"))
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_PEPPER", PEPPER)
    c = _conn(tmp_path)
    code = store.create_pairing_code(c, "u1")["code"]

    status, body = _call(server._pair_device_route, {"code": code, "user_id": "u1"})
    assert status == 200 and body["status"] == "ok"
    token = body["token"]
    assert len(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))) == 32  # 32 字节 base64url
    assert len(body["device_id"]) == 36  # UUID

    row = c.execute("SELECT token_hash FROM devices").fetchone()
    assert row[0] != token  # DB 无明文
    assert row[0] == hashlib.sha256((token + PEPPER).encode()).hexdigest()

    raw = open(str(tmp_path / "pair.db"), "rb").read()
    assert token.encode() not in raw  # DB 文件无明文

    # 重复用码 → pairing_code_used
    status2, body2 = _call(server._pair_device_route, {"code": code, "user_id": "u1"})
    assert status2 == 409 and body2["code"] == "pairing_code_used"


def test_pair_rejects_invalid_expired_wrong_user(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "pair.db"))
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_PEPPER", PEPPER)
    c = _conn(tmp_path)

    # 未知码 → invalid
    status, body = _call(server._pair_device_route, {"code": "00000000", "user_id": "u1"})
    assert status == 404 and body["code"] == "pairing_code_invalid"

    # 错用户 → invalid
    code = store.create_pairing_code(c, "u1")["code"]
    status, body = _call(server._pair_device_route, {"code": code, "user_id": "u2"})
    assert status == 404 and body["code"] == "pairing_code_invalid"

    # 过期 → expired
    c.execute("UPDATE pairing_codes SET expires_at='2000-01-01T00:00:00+00:00' WHERE code=?",
              (code,))
    c.commit()
    status, body = _call(server._pair_device_route, {"code": code, "user_id": "u1"})
    assert status == 410 and body["code"] == "pairing_code_expired"


def test_revoke_cancels_unclaimed_and_stops_claimed(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "pair.db"))
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_PEPPER", PEPPER)
    c = _conn(tmp_path)
    dev = store.pair_device(c, store.create_pairing_code(c, "u1")["code"], "u1", PEPPER)
    assert dev["status"] == "ok"

    # 设备 A：未领取三种 + 已领取 claimed
    for st in ("draft", "awaiting_confirmation", "queued", "claimed"):
        _intent(c, dev["device_id"], st)
    c.commit()
    # 设备 B：已领取 running（同设备只允许一个 active，用第二设备代表 running）
    dev_b = store.pair_device(c, store.create_pairing_code(c, "u1")["code"], "u1", PEPPER)
    _intent(c, dev_b["device_id"], "running")
    c.commit()

    for devx in (dev, dev_b):
        status, body = _call(server._revoke_device_route,
                             headers={"Authorization": f"Bearer {devx['token']}"})
        assert status == 200 and body["device_id"] == devx["device_id"]

    rows = c.execute(
        "SELECT id, state, error_code FROM application_intent").fetchall()
    assert len(rows) == 5
    for iid, state, err in rows:
        assert state == "cancelled", iid
        if "claimed" in iid or "running" in iid:
            assert err == "device_revoked", iid
        else:
            assert err is None, iid


def test_revoked_token_rejected_for_claim_equivalent(tmp_path, monkeypatch):
    """已撤销设备的 token 不再可用：find_device_by_token 返回 None，claim 端点的守卫即此。"""
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "pair.db"))
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_PEPPER", PEPPER)
    c = _conn(tmp_path)
    dev = store.pair_device(c, store.create_pairing_code(c, "u1")["code"], "u1", PEPPER)
    assert store.find_device_by_token(c, dev["token"], PEPPER) is not None

    status, body = _call(server._revoke_device_route, headers={"Authorization": f"Bearer {dev['token']}"})
    assert status == 200
    assert store.find_device_by_token(c, dev["token"], PEPPER) is None  # 后续 claim 401

    # 同一 token 再撤销 → 401（设备已撤）
    status, body = _call(server._revoke_device_route, headers={"Authorization": f"Bearer {dev['token']}"})
    assert status == 401 and body["code"] == "device_revoked"


def test_revoke_route_unknown_token_returns_401(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_RECRUITMENT_DB", str(tmp_path / "pair.db"))
    monkeypatch.setenv("FD_RECRUITMENT_DEVICE_PEPPER", PEPPER)
    status, body = _call(server._revoke_device_route,
                         headers={"Authorization": "Bearer bogus-token"})
    assert status == 401 and body["code"] == "device_revoked"