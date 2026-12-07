"""确认 token：HMAC-SHA256、5 分钟 TTL、一次性 jti、绑定 payload。

云端签发（§2.3 confirm 端点）、本机执行器校验（fd-recruitment-bridge/confirmation.py）。
两端必须同密钥、同一 token 格式：v1.<payload_b64>.<sig_b64>。
设计真源 design.md D5。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

CONFIRMATION_TTL = 300  # 5 分钟
VERSION = 1


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _payload_hash(payload: dict) -> str:
    """payload 的规范化 SHA256（与执行器 payload_hash 一致）。"""
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _sign(secret: str, payload_bytes: bytes) -> bytes:
    return hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).digest()


def _verify_sign(secret: str, payload_bytes: bytes, sig: bytes) -> bool:
    return hmac.compare_digest(_sign(secret, payload_bytes), sig)


class ConfirmationError(Exception):
    """确认 token 校验失败。code 对齐 change 的错误码枚举。"""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def issue_token(secret: str,
                intent_id: str,
                user_id: str,
                device_id: str,
                source: str,
                job_id: str,
                resume_ref_hash: str,
                answers_hash: str,
                payload: dict,
                *,
                ttl: int = CONFIRMATION_TTL,
                now: float = time.time(),
                jti: str | None = None) -> str:
    """签发确认 token（紧凑 base64url）。"""
    exp = int(now + ttl)
    if jti is None:
        jti = hashlib.sha256(f"{intent_id}:{exp}:{now}".encode("utf-8")).hexdigest()[:16]
    pl = {
        "v": VERSION,
        "intent_id": intent_id,
        "user_id": user_id,
        "device_id": device_id,
        "source": source,
        "job_id": job_id,
        "resume_ref_hash": resume_ref_hash,
        "answers_hash": answers_hash,
        "payload_hash": _payload_hash(payload),
        "exp": exp,
        "jti": jti,
    }
    payload_bytes = json.dumps(pl, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sig = _sign(secret, payload_bytes)
    return f"v{VERSION}.{_b64url(payload_bytes)}.{_b64url(sig)}"


def verify_token(secret: str,
                 token: str,
                 payload: dict,
                 device_id: str,
                 used_store) -> dict:
    """校验确认 token，返回解码 payload；失败抛 ConfirmationError（code 如错误）。"""
    try:
        parts = token.split(".")
        if len(parts) != 3 or not parts[0].startswith("v"):
            raise ConfirmationError("confirmation_invalid")
        version = int(parts[0][1:])
        if version != VERSION:
            raise ConfirmationError("confirmation_invalid")
        payload_bytes = _b64url_decode(parts[1])
        sig = _b64url_decode(parts[2])
        pl = json.loads(payload_bytes)
    except (ValueError, json.JSONDecodeError):
        raise ConfirmationError("confirmation_invalid")

    if pl.get("v") != VERSION:
        raise ConfirmationError("confirmation_invalid")
    exp = pl.get("exp")
    if not isinstance(exp, int) or time.time() >= exp:
        raise ConfirmationError("confirmation_expired")
    if pl.get("device_id") != device_id:
        raise ConfirmationError("confirmation_invalid")
    if pl.get("payload_hash") != _payload_hash(payload):
        raise ConfirmationError("confirmation_invalid")
    if not _verify_sign(secret, payload_bytes, sig):
        raise ConfirmationError("confirmation_invalid")
    jti = pl.get("jti")
    if not jti or not used_store(jti):
        raise ConfirmationError("confirmation_reused")
    return pl


class InMemoryUsedStore:
    """内存一次性 jti 存储（单测/本地 dev；生产用 Postgres confirmation_used 或 Redis）。"""

    def __init__(self):
        self._used: set[str] = set()

    def __call__(self, jti: str) -> bool:
        if jti in self._used:
            return False
        self._used.add(jti)
        return True


def secret_from_env() -> str:
    """云端签名密钥；缺省仅本地 dev，生产必须经 FD_RECRUITMENT_CONFIRMATION_SECRET 注入。"""
    return os.environ.get("FD_RECRUITMENT_CONFIRMATION_SECRET", "dev-secret-change-me")