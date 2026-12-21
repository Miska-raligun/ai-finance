#!/usr/bin/env python3
"""
AI Finance MCP 客户端(给不支持 MCP 的 Agent 用)
-------------------------------------------------
工具清单直接从服务器取,服务器加了工具这里不用改。

命令行:
    python finance_client.py list                                  # 列出全部工具和参数
    python finance_client.py add_record category=餐饮 amount=25 note=麦当劳
    python finance_client.py query_records month=2026-03 limit=10
    python finance_client.py delete_record record_id=42
    python finance_client.py add_record --json '{"category": "餐饮", "amount": 25}'

Python:
    from finance_client import call_tool, list_tools
    print(call_tool("add_record", {"category": "餐饮", "amount": 25.0}))

环境变量:
    FINANCE_MCP_URL   MCP 地址(默认 http://localhost:5001/mcp)
    FINANCE_USERNAME  Web 账号用户名
    FINANCE_PASSWORD  Web 账号密码
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

MCP_URL = os.getenv("FINANCE_MCP_URL", "http://localhost:5001/mcp")
_USERNAME = os.getenv("FINANCE_USERNAME", "")
_PASSWORD = os.getenv("FINANCE_PASSWORD", "")


def _auth_header() -> dict:
    if not _USERNAME or not _PASSWORD:
        raise RuntimeError("请设置环境变量 FINANCE_USERNAME 和 FINANCE_PASSWORD(与 Web 登录账号相同)")
    return {"Authorization": f"Bearer {_USERNAME}:{_PASSWORD}"}


def _transport():
    """服务器用的是 MCP 的 Streamable HTTP 传输。新旧版 mcp 包的入口名字不一样,两种都支持。"""
    import mcp.client.streamable_http as sh
    if hasattr(sh, "streamable_http_client"):
        return sh.streamable_http_client(
            MCP_URL, http_client=sh.create_mcp_http_client(headers=_auth_header()))
    return sh.streamablehttp_client(MCP_URL, headers=_auth_header())


async def _session_call(fn):
    from mcp import ClientSession

    async with _transport() as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            return await fn(session)


def call_tool(tool_name: str, args: dict | None = None) -> str:
    """调用一个工具,返回文字结果。"""
    async def go(session):
        result = await session.call_tool(tool_name, args or {})
        return result.content[0].text if result.content else ""
    return asyncio.run(_session_call(go))


def list_tools() -> list[dict]:
    """服务器上的全部工具:[{name, description, parameters}]"""
    async def go(session):
        tools = (await session.list_tools()).tools
        # 新版 mcp 包叫 input_schema,旧版叫 inputSchema
        return [{"name": t.name, "description": t.description or "",
                 "parameters": getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}}
                for t in tools]
    return asyncio.run(_session_call(go))


def _parse_value(raw: str):
    """命令行里的值:能当 JSON 解析的(数字、true、列表)就解析,否则当字符串。"""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "list":
        for t in list_tools():
            props = t["parameters"].get("properties", {})
            required = set(t["parameters"].get("required", []))
            params = ", ".join(f"{k}{'' if k in required else '?'}" for k in props)
            print(f"{t['name']}({params})\n    {t['description'].splitlines()[0] if t['description'] else ''}")
        return 0

    name, rest = argv[0], argv[1:]
    if rest[:1] == ["--json"]:
        args = json.loads(rest[1])
    else:
        args = {}
        for item in rest:
            key, sep, value = item.partition("=")
            if not sep:
                print(f"参数要写成 key=value:{item}", file=sys.stderr)
                return 2
            args[key.lstrip("-")] = _parse_value(value)
    print(call_tool(name, args))
    return 0


try:
    _Group = BaseExceptionGroup
except NameError:          # Python 3.10 及以下没有
    _Group = ()


def _root_cause(e: BaseException) -> BaseException:
    while isinstance(e, _Group) and e.exceptions:
        e = e.exceptions[0]
    return e


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:  # noqa: BLE001
        cause = _root_cause(e)
        print(f"调用失败:{type(cause).__name__}: {cause}\n"
              f"请检查 FINANCE_MCP_URL({MCP_URL})和用户名、密码。", file=sys.stderr)
        sys.exit(1)
