"""接入令牌:给 MCP 等外部系统用的凭据,按用户签发,可设只读、有效期,随时吊销。

* 令牌形如 aif_<43 位随机字符>,256 位随机数,只在创建时显示一次。
* 库里只存 SHA-256:库泄露了也拿不到可用的令牌。令牌本身足够随机,不需要加盐慢哈希。
* 校验走 verify():查哈希 → 没吊销、没过期 → 返回令牌所属用户和权限。
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from db import get_db

PREFIX = "aif_"
SCOPES = ("read", "write")
EXPIRY_DAYS = (30, 90, 365, 0)          # 0 = 不过期
MAX_ACTIVE_PER_USER = 20
NAME_MAX = 40
_TOUCH_EVERY = timedelta(minutes=1)     # last_used 最多一分钟写一次,别每个请求都写库


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _parse(s: str | None) -> datetime | None:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if s else None


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _public(row) -> dict:
    expires = _parse(row["expires_at"])
    return {
        "id": row["id"], "name": row["name"], "prefix": row["prefix"], "scope": row["scope"],
        "created_at": row["created_at"], "expires_at": row["expires_at"],
        "last_used_at": row["last_used_at"], "last_used_ip": row["last_used_ip"],
        "expired": bool(expires and expires <= _now()),
    }


def _active_count(user_id: int) -> int:
    return get_db().execute(
        "SELECT COUNT(*) FROM api_tokens WHERE user_id = ? AND revoked_at IS NULL "
        "AND (expires_at IS NULL OR expires_at > ?)", (user_id, _iso(_now()))).fetchone()[0]


def create(user_id: int, name: str, scope: str, expires_days: int) -> tuple[dict, str]:
    """签发一个令牌。返回 (令牌信息, 明文令牌);明文只此一次。参数不对抛 ValueError。"""
    name = (name or "").strip()
    if not name or len(name) > NAME_MAX:
        raise ValueError(f"名称不能为空,最多 {NAME_MAX} 个字")
    if scope not in SCOPES:
        raise ValueError("权限只能是 read(只读)或 write(读写)")
    if expires_days not in EXPIRY_DAYS:
        raise ValueError("有效期只能选 30 / 90 / 365 天或不过期")
    if _active_count(user_id) >= MAX_ACTIVE_PER_USER:
        raise ValueError(f"每个账号最多 {MAX_ACTIVE_PER_USER} 个有效令牌,先吊销不用的")

    raw = PREFIX + secrets.token_urlsafe(32)
    now = _now()
    expires = now + timedelta(days=expires_days) if expires_days else None
    db = get_db()
    cur = db.execute(
        "INSERT INTO api_tokens (user_id, name, token_hash, prefix, scope, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, name, hash_token(raw), raw[:len(PREFIX) + 6], scope, _iso(now), _iso(expires)))
    db.commit()
    row = db.execute("SELECT * FROM api_tokens WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _public(row), raw


def list_for(user_id: int) -> list[dict]:
    """用户的令牌(不含已吊销的),新的在前。"""
    rows = get_db().execute(
        "SELECT * FROM api_tokens WHERE user_id = ? AND revoked_at IS NULL ORDER BY id DESC",
        (user_id,)).fetchall()
    return [_public(r) for r in rows]


def revoke(user_id: int, token_id: int) -> bool:
    db = get_db()
    cur = db.execute("UPDATE api_tokens SET revoked_at = ? "
                     "WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                     (_iso(_now()), token_id, user_id))
    db.commit()
    return cur.rowcount > 0


def verify(raw: str) -> dict | None:
    """有效令牌返回 {token_id, user_id, username, scope, name, expires_at};否则 None。"""
    if not raw or not raw.startswith(PREFIX):
        return None
    db = get_db()
    row = db.execute(
        "SELECT t.*, u.username FROM api_tokens t JOIN users u ON u.id = t.user_id "
        "WHERE t.token_hash = ?", (hash_token(raw),)).fetchone()
    now = _now()
    if not row or row["revoked_at"]:
        return None
    expires = _parse(row["expires_at"])
    if expires and expires <= now:
        return None
    last = _parse(row["last_used_at"])
    if not last or now - last >= _TOUCH_EVERY:
        db.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (_iso(now), row["id"]))
        db.commit()
    return {"token_id": row["id"], "user_id": row["user_id"], "username": row["username"],
            "scope": row["scope"], "name": row["name"], "expires_at": row["expires_at"]}


def record_ip(token_id: int, ip: str) -> None:
    """记下最近一次使用的来源 IP(在令牌列表里给用户看,发现异常可以吊销)。"""
    db = get_db()
    db.execute("UPDATE api_tokens SET last_used_ip = ? WHERE id = ? AND "
               "(last_used_ip IS NULL OR last_used_ip != ?)", (ip[:64], token_id, ip[:64]))
    db.commit()
