"""助手工具清单的入口:导入 handlers 就会把 ledger_tools / invest_tools 里的工具注册好。

工具怎么定义见 tool_registry.py;聊天助手用 tool_registry.for_channel(),
MCP 服务用 tool_registry.all_tools()。
"""
import handlers  # noqa: F401  注册全部工具
from tool_registry import all_tools, for_channel, get  # noqa: F401
