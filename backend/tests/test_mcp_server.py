"""MCP 服务端到端:真的起一个 HTTP 服务,用 MCP 客户端带令牌连上去。
(没装 fastmcp 的环境跳过;CI 会装。)"""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time

import pytest

fastmcp = pytest.importorskip("fastmcp")
httpx = pytest.importorskip("httpx")


@pytest.fixture
def mcp_url(app):
    """在随机端口上起 MCP 服务(用的是这个测试的临时数据库)。"""
    import uvicorn
    import auth
    import mcp_server

    auth._login_attempts.clear()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(mcp_server.create_app(), host="127.0.0.1",
                                           port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "MCP 服务没起来"
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    th.join(5)
    auth._login_attempts.clear()


def _token(client, scope):
    r = client.post("/api/tokens", json={"name": scope, "scope": scope, "expires_days": 30,
                                         "password": "pwd"})
    assert r.status_code == 201
    return r.get_json()["token"]


def _client(url, token):
    from fastmcp.client.transports import StreamableHttpTransport
    return fastmcp.Client(StreamableHttpTransport(url, headers={"Authorization": f"Bearer {token}"}))


def _text(result) -> str:
    return result.content[0].text


def _post(url, auth=None):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if auth is not None:
        headers["Authorization"] = auth
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "1"}}}
    return httpx.post(url, json=body, headers=headers, timeout=10)


def test_requests_without_valid_token_are_rejected(mcp_url, auth_client):
    r = _post(mcp_url)
    assert r.status_code == 401 and "Bearer" in r.headers.get("www-authenticate", "")

    r = _post(mcp_url, "Bearer tester:pwd")          # 旧的 用户名:密码
    assert r.status_code == 401 and "接入令牌" in r.json()["error_description"]

    r = _post(mcp_url, "Bearer aif_not-a-real-token")
    assert r.status_code == 401


def test_read_token_sees_and_runs_only_read_tools(mcp_url, auth_client):
    token = _token(auth_client, "read")

    async def go():
        async with _client(mcp_url, token) as c:
            names = {t.name for t in await c.list_tools()}
            spend = await c.call_tool("analyze_spend", {})
            with pytest.raises(Exception):
                await c.call_tool("add_record", {"category": "餐饮", "amount": 1})
            return names, _text(spend)

    names, spend = asyncio.run(go())
    assert "analyze_spend" in names and "query_records" in names
    assert not names & {"add_record", "delete_record", "set_budget", "sell_asset"}
    assert json.loads(spend)["spend_total"] == 0


def test_write_token_can_write_as_its_owner(mcp_url, auth_client, app):
    from tool_registry import all_tools
    token = _token(auth_client, "write")

    async def go():
        async with _client(mcp_url, token) as c:
            names = {t.name for t in await c.list_tools()}
            added = await c.call_tool("add_record",
                                      {"category": "餐饮", "amount": 25, "note": "麦当劳"})
            found = await c.call_tool("search_transactions", {"keyword": "麦当劳"})
            return names, _text(added), json.loads(_text(found))

    names, added, found = asyncio.run(go())
    assert names == {t.name for t in all_tools()}
    assert "麦当劳" in added
    from db import get_db
    with auth_client.session_transaction() as s:
        uid = s["user_id"]
    with app.app_context():
        row = get_db().execute("SELECT user_id, amount FROM records WHERE id = ?",
                               (found["records"][0]["id"],)).fetchone()
    assert (row["user_id"], row["amount"]) == (uid, 25.0)

    listed = auth_client.get("/api/tokens").get_json()["items"]
    assert listed[0]["last_used_at"] and listed[0]["last_used_ip"] == "127.0.0.1"


def test_revoking_cuts_off_an_open_session(mcp_url, auth_client):
    token = _token(auth_client, "read")
    tid = auth_client.get("/api/tokens").get_json()["items"][0]["id"]

    async def go():
        async with _client(mcp_url, token) as c:
            await c.call_tool("list_categories", {})
            assert auth_client.delete(f"/api/tokens/{tid}").status_code == 200
            with pytest.raises(Exception):
                await c.call_tool("list_categories", {})

    asyncio.run(go())


def test_repeated_failures_are_throttled(mcp_url, auth_client):
    good = _token(auth_client, "read")
    assert _post(mcp_url, f"Bearer {good}").status_code == 200
    for _ in range(10):
        assert _post(mcp_url, "Bearer aif_wrong").status_code == 401
    assert _post(mcp_url, "Bearer aif_wrong").status_code == 429
    # 按 IP 限制:这段时间里合法令牌也要等(和网页登录共用同一套次数限制)
    assert _post(mcp_url, f"Bearer {good}").status_code == 429
