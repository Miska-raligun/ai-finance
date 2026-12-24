"""
AI Finance MCP Server:把记账 / 投资工具开放给外部 Agent(Claude Code、自建的 Agent 系统……)。

运行:   python mcp_server.py   监听 config.MCP_HOST:MCP_PORT,地址 /mcp(Streamable HTTP)
鉴权:   Authorization: Bearer <接入令牌>
        令牌在网页侧边栏「🔑 令牌」里创建:按用户签发,可设只读 / 读写和有效期,随时吊销,
        库里只存哈希。旧的「用户名:密码」方式已停用。
权限:   只读令牌看不到、也调不了写操作的工具(记账、删除、改预算、改持仓……)。
规范:   用 FastMCP 的 TokenVerifier(MCP 授权规范里的资源服务器角色),401 带
        WWW-Authenticate。以后要接只支持 OAuth 的客户端,换成 OAuth 授权服务即可,工具不用改。
防护:   同一 IP 认证失败过多会被暂时拒绝(和网页登录共用次数限制);
        每个令牌记录最近使用时间和来源 IP,网页上能看到。

工具清单和聊天助手是同一份(handlers/ledger_tools.py、handlers/invest_tools.py)。
App 里需要用户确认的 propose 类工具(记账、登记资产、新建目标)在 MCP 里直接执行。
"""
from __future__ import annotations

import functools
import inspect
import logging
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
import anyio
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken, TokenVerifier, require_scopes
from fastmcp.server.dependencies import get_access_token
from flask import Flask
from starlette.responses import JSONResponse

import config
import db as db_module
from auth import login_allowed, record_failure
from services import api_tokens
from tool_registry import acting_as, all_tools, result_text
import tools  # noqa: F401  注册全部工具

logger = logging.getLogger(__name__)

_ctx_app = Flask("ai-finance-mcp")
db_module.init_app(_ctx_app)       # 每次用完关掉这次用的数据库连接


def _with_db(fn, *args):
    with _ctx_app.app_context():
        return fn(*args)


# ── 令牌校验 ────────────────────────────────────────────────────────

class ApiTokenVerifier(TokenVerifier):
    """校验网页里签发的接入令牌。每个 MCP 请求都会校验一次,所以吊销立即生效。"""

    async def verify_token(self, token: str) -> AccessToken | None:
        info = await anyio.to_thread.run_sync(_with_db, api_tokens.verify, token)
        if not info:
            return None
        expires = info["expires_at"]
        return AccessToken(
            token=token,
            client_id=f"api-token-{info['token_id']}",
            scopes=["read", "write"] if info["scope"] == "write" else ["read"],
            expires_at=int(datetime.strptime(expires, "%Y-%m-%dT%H:%M:%SZ")
                           .replace(tzinfo=timezone.utc).timestamp()) if expires else None,
            subject=str(info["user_id"]),
            claims={"user_id": info["user_id"], "token_id": info["token_id"],
                    "username": info["username"], "token_name": info["name"]},
        )


mcp = FastMCP(
    "ai-finance",
    instructions="AI Finance 个人记账和投资工具。金额单位是人民币元;"
                 "写操作会直接改用户的账本,执行前先和用户确认。",
    auth=ApiTokenVerifier(required_scopes=["read"]),
)


# ── 工具 ────────────────────────────────────────────────────────────

def _expose(t):
    """把注册表里的工具挂到 MCP。每次调用在独立的 app context 里跑:一次调用内的
    get_db() 是同一个连接,execute 和 commit 落在同一个事务上。"""
    @functools.wraps(t.fn)
    def run(**kwargs):
        tok = get_access_token()
        if tok is None:                       # 正常走不到:没令牌的请求在 HTTP 层就被拒了
            raise ToolError("未认证")
        user_id = int(tok.claims["user_id"])
        logger.info("mcp tool=%s user=%s token=%s", t.name, user_id, tok.claims.get("token_id"))
        with _ctx_app.app_context(), acting_as(user_id):
            return result_text(t.fn(**kwargs))
    # 参数沿用原函数的(MCP 据此生成参数说明),返回值改成 str:我们返回的是文字。
    # 不改的话 FastMCP 看到 -> dict 会要求结构化输出,调用直接报错。
    run.__signature__ = inspect.signature(t.fn).replace(return_annotation=str)
    run.__annotations__ = {**t.fn.__annotations__, "return": str}
    read_only = t.effect == "read"
    mcp.tool(name=t.name, description=t.description,
             annotations={"readOnlyHint": read_only},
             auth=None if read_only else require_scopes("write"))(run)


for _t in all_tools():
    _expose(_t)


# ── HTTP 外层:认证失败限流、旧格式提示、记录来源 IP ─────────────────────

_LOCAL = ("127.0.0.1", "::1")


def _client_ip(scope) -> str:
    """直连时用对端地址;从本机反向代理(Nginx)转来时才信 X-Real-IP。"""
    peer = (scope.get("client") or ("", 0))[0]
    if peer in _LOCAL:
        for k, v in scope.get("headers") or []:
            if k == b"x-real-ip":
                return v.decode("latin-1").strip() or peer
    return peer


def _bearer(scope) -> str | None:
    for k, v in scope.get("headers") or []:
        if k == b"authorization":
            value = v.decode("latin-1")
            return value[7:].strip() if value.lower().startswith("bearer ") else ""
    return None


class _Guard:
    def __init__(self, app):
        self.app = app
        self._last_ip: dict[int, str] = {}

    def _deny(self, status: int, error: str, message: str) -> JSONResponse:
        headers = {"WWW-Authenticate": f'Bearer error="{error}"'} if status == 401 else None
        return JSONResponse({"error": error, "error_description": message},
                            status_code=status, headers=headers)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        ip = _client_ip(scope)
        token = _bearer(scope)
        if token is not None and not login_allowed(ip):
            return await self._deny(429, "too_many_failures",
                                    "认证失败次数过多,请 30 分钟后再试")(scope, receive, send)
        if token and ":" in token and not token.startswith(api_tokens.PREFIX):
            record_failure(ip)
            return await self._deny(
                401, "invalid_token",
                "「用户名:密码」的认证方式已停用。请登录网页,点侧边栏「🔑 令牌」创建接入令牌,"
                "用 Authorization: Bearer <令牌>。")(scope, receive, send)

        async def watch(message):
            if message["type"] == "http.response.start":
                if message["status"] == 401 and token:
                    record_failure(ip)          # 带了令牌却被拒,才算一次失败(不带是在探测)
                user = scope.get("user")
                tok = getattr(user, "access_token", None)
                tid = (getattr(tok, "claims", None) or {}).get("token_id")
                if tid and self._last_ip.get(tid) != ip:
                    self._last_ip[tid] = ip
                    await anyio.to_thread.run_sync(_with_db, api_tokens.record_ip, tid, ip)
            await send(message)

        await self.app(scope, receive, watch)


def create_app():
    return _Guard(mcp.http_app(path="/mcp"))


if __name__ == "__main__":
    import uvicorn

    logger.info("AI Finance MCP Server 启动:%s:%d/mcp,接入令牌鉴权",
                config.MCP_HOST, config.MCP_PORT)
    uvicorn.run(create_app(), host=config.MCP_HOST, port=config.MCP_PORT)
