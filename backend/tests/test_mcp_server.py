"""MCP 服务:工具都挂上了、能调、返回文字。(没装 fastmcp 的环境跳过;CI 会装。)"""
from __future__ import annotations

import asyncio
import json

import pytest

fastmcp = pytest.importorskip("fastmcp")


def _text(result) -> str:
    content = getattr(result, "content", result)
    return content[0].text


def test_every_tool_is_exposed_and_returns_text(app, auth_client):
    import mcp_server
    from tool_registry import all_tools
    with auth_client.session_transaction() as s:
        uid = s["user_id"]

    async def go():
        async with fastmcp.Client(mcp_server.mcp) as c:
            names = {t.name for t in await c.list_tools()}
            added = await c.call_tool("add_record", {"category": "餐饮", "amount": 25, "note": "麦当劳"})
            # 返回 dict 的工具:以前 FastMCP 按 -> dict 要结构化输出,直接报错
            spend = await c.call_tool("analyze_spend", {})
            found = await c.call_tool("search_transactions", {"keyword": "麦当劳"})
            return names, _text(added), _text(spend), _text(found)

    token = mcp_server._request_user.set(uid)
    try:
        names, added, spend, found = asyncio.run(go())
    finally:
        mcp_server._request_user.reset(token)

    assert names == {t.name for t in all_tools()}
    assert "麦当劳" in added
    assert json.loads(spend)["spend_total"] == 25.0
    rid = json.loads(found)["records"][0]["id"]

    from db import get_db
    with app.app_context():
        row = get_db().execute("SELECT user_id, amount FROM records WHERE id = ?", (rid,)).fetchone()
    assert (row["user_id"], row["amount"]) == (uid, 25.0)    # MCP 直接入账,记在调用者名下
