"""业务操作。

* add_record / add_income / invest_add_asset / invest_add_goal:中文键参数的内部写入接口,
  账本页、定期账单、旅行手记、确认卡片入账都调它们
* ledger_tools / invest_tools:聊天助手和 MCP 共用的工具(导入时自动注册到 tool_registry)
"""
from __future__ import annotations

from .records import add_record  # noqa: F401
from .income import add_income  # noqa: F401
from .investment import invest_add_asset, invest_add_goal  # noqa: F401
from . import ledger_tools, invest_tools  # noqa: F401  注册工具

__all__ = ["add_record", "add_income", "invest_add_asset", "invest_add_goal"]
