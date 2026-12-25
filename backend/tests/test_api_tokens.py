"""接入令牌:签发、只存哈希、校验、过期、吊销、权限、按用户隔离、删用户时一起删。"""
from __future__ import annotations

import pytest


def _uid(client) -> int:
    with client.session_transaction() as s:
        return s["user_id"]


def _create(client, **over):
    body = {"name": "kagura", "scope": "read", "expires_days": 90, "password": "pwd", **over}
    return client.post("/api/tokens", json=body)


def test_create_shows_token_once_and_stores_only_hash(auth_client, app):
    r = _create(auth_client, scope="write")
    assert r.status_code == 201
    body = r.get_json()
    raw = body["token"]
    assert raw.startswith("aif_") and len(raw) > 40
    assert body["item"]["scope"] == "write" and body["item"]["prefix"] == raw[:10]
    assert body["mcp_url"] == ""                    # 没配 MCP_PUBLIC_URL:页面提示去配

    from db import get_db
    from services.api_tokens import hash_token
    with app.app_context():
        row = get_db().execute("SELECT * FROM api_tokens").fetchone()
    assert row["token_hash"] == hash_token(raw)
    assert raw not in [str(v) for v in dict(row).values()]       # 明文不落库

    listed = auth_client.get("/api/tokens").get_json()
    assert [t["name"] for t in listed["items"]] == ["kagura"]
    assert "token" not in listed["items"][0] and "token_hash" not in listed["items"][0]


def test_create_requires_correct_password(auth_client):
    r = _create(auth_client, password="wrong")
    assert r.status_code == 403
    assert auth_client.get("/api/tokens").get_json()["items"] == []


@pytest.mark.parametrize("over", [{"name": ""}, {"name": "x" * 41}, {"scope": "admin"},
                                  {"expires_days": 7}, {"expires_days": "abc"}])
def test_create_validates_input(auth_client, over):
    assert _create(auth_client, **over).status_code == 400


def test_verify_expiry_revoke_and_last_used(auth_client, app, monkeypatch):
    from services import api_tokens
    raw = _create(auth_client, scope="read").get_json()["token"]
    uid = _uid(auth_client)
    with app.app_context():
        info = api_tokens.verify(raw)
        assert info["user_id"] == uid and info["scope"] == "read" and info["username"] == "tester"
        assert api_tokens.list_for(uid)[0]["last_used_at"]
        assert api_tokens.verify(raw + "x") is None
        assert api_tokens.verify("tester:pwd") is None               # 旧的 用户名:密码 不认

        # 过期
        real_now = api_tokens._now
        monkeypatch.setattr(api_tokens, "_now",
                            lambda: real_now() + api_tokens.timedelta(days=91))
        assert api_tokens.verify(raw) is None
        assert api_tokens.list_for(uid)[0]["expired"] is True
        monkeypatch.setattr(api_tokens, "_now", real_now)

    tid = auth_client.get("/api/tokens").get_json()["items"][0]["id"]
    assert auth_client.delete(f"/api/tokens/{tid}").status_code == 200
    with app.app_context():
        assert api_tokens.verify(raw) is None
    assert auth_client.get("/api/tokens").get_json()["items"] == []
    assert auth_client.delete(f"/api/tokens/{tid}").status_code == 404


def test_never_expiring_token(auth_client, app):
    from services import api_tokens
    raw = _create(auth_client, expires_days=0).get_json()["token"]
    with app.app_context():
        assert api_tokens.verify(raw)["expires_at"] is None


def test_tokens_are_private_to_their_owner(auth_client, app):
    tid = _create(auth_client).get_json()["item"]["id"]
    from werkzeug.security import generate_password_hash
    from db import get_db
    with app.app_context():
        get_db().execute("INSERT INTO users (username, password) VALUES ('other', ?)",
                         (generate_password_hash("x"),))
        get_db().commit()
        other = get_db().execute("SELECT id FROM users WHERE username='other'").fetchone()[0]
    with auth_client.session_transaction() as s:
        s["user_id"] = other
    assert auth_client.get("/api/tokens").get_json()["items"] == []
    assert auth_client.delete(f"/api/tokens/{tid}").status_code == 404


def test_active_token_limit(auth_client, app, monkeypatch):
    from services import api_tokens
    monkeypatch.setattr(api_tokens, "MAX_ACTIVE_PER_USER", 2)
    assert _create(auth_client).status_code == 201
    assert _create(auth_client).status_code == 201
    r = _create(auth_client)
    assert r.status_code == 400 and "最多 2 个" in r.get_json()["error"]


def test_purging_user_removes_tokens(auth_client, app):
    _create(auth_client)
    from db import get_db, purge_user_data
    with app.app_context():
        purge_user_data([_uid(auth_client)])
        assert get_db().execute("SELECT COUNT(*) FROM api_tokens").fetchone()[0] == 0


def test_requires_login(client):
    assert client.get("/api/tokens").status_code == 401


def test_mcp_url_comes_from_public_url(auth_client, monkeypatch):
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://example.com/")
    assert auth_client.get("/api/tokens").get_json()["mcp_url"] == "https://example.com/mcp"
