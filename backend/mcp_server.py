"""
AI Finance MCP Server - 为 Agent 提供直接调用记账工具的 MCP 接口
运行：python mcp_server.py
端口：config.MCP_PORT
鉴权：Authorization: Bearer <username>:<password>

工具清单和聊天助手是同一份(handlers/ledger_tools.py、handlers/invest_tools.py),
这里只负责鉴权和把它们挂到 MCP 上。App 里需要用户确认的 propose 类工具
(记账、登记资产、新建目标)在 MCP 里直接执行。
"""
import functools
import inspect
import logging
import os
import sys
from contextvars import ContextVar

sys.path.insert(0, os.path.dirname(__file__))
from fastmcp import FastMCP
from flask import Flask

import config
import db as db_module
from db import get_db
from tool_registry import acting_as, all_tools, result_text
import tools  # noqa: F401  注册全部工具

logger = logging.getLogger(__name__)

mcp = FastMCP("ai-finance", instructions="AI Finance 记账工具集。")
_ctx_app = Flask("ai-finance-mcp")
db_module.init_app(_ctx_app)       # 每次调用结束关掉这次用的数据库连接
_request_user: ContextVar[int] = ContextVar("mcp_user")   # 鉴权中间件按请求设置


def _expose(t):
    """把注册表里的工具挂到 MCP:每次调用在独立的 app context 里跑——这样一次调用
    内的 get_db() 拿到的是同一个连接,execute 和 commit 落在同一个事务上。"""
    @functools.wraps(t.fn)
    def run(**kwargs):
        with _ctx_app.app_context(), acting_as(_request_user.get()):
            return result_text(t.fn(**kwargs))
    # 参数沿用原函数的(MCP 据此生成参数说明),返回值改成 str:我们返回的是文字。
    # 不改的话 FastMCP 看到 -> dict 会要求结构化输出,调用直接报错。
    run.__signature__ = inspect.signature(t.fn).replace(return_annotation=str)
    run.__annotations__ = {**t.fn.__annotations__, "return": str}
    mcp.tool(name=t.name, description=t.description)(run)


for _t in all_tools():
    _expose(_t)


if __name__ == "__main__":
    import uvicorn
    from werkzeug.security import check_password_hash
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    class UserAuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            auth = request.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            token = auth[len("Bearer "):]
            if ":" not in token:
                return JSONResponse({"error": "Invalid credentials format, expected username:password"}, status_code=401)
            username, password = token.split(":", 1)
            db = get_db()
            row = db.execute("SELECT id, password FROM users WHERE username=?", (username,)).fetchone()
            if not row or not check_password_hash(row["password"], password):
                return JSONResponse({"error": "Invalid username or password"}, status_code=401)
            token_var = _request_user.set(row["id"])
            try:
                return await call_next(request)
            finally:
                _request_user.reset(token_var)

    port = config.MCP_PORT
    app = mcp.http_app(path="/mcp")
    app.add_middleware(UserAuthMiddleware)
    logger.info("AI Finance MCP Server 启动，端口 %d，用户凭据鉴权已启用", port)
    uvicorn.run(app, host="0.0.0.0", port=port)
