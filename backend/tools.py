"""助手工具清单的入口:导入 handlers 就会把 ledger_tools / invest_tools 里的工具注册好。

工具怎么定义见 tool_registry.py;聊天助手用 tool_registry.for_channel(),
MCP 服务用 tool_registry.all_tools()。

skills/ai-finance.md 里的工具参考由这里生成,改了工具之后跑一下:
    python tools.py --write-docs
(测试会检查文档有没有跟上)
"""
from __future__ import annotations

import sys
from pathlib import Path

import handlers  # noqa: F401  注册全部工具
from tool_registry import all_tools, for_channel, get  # noqa: F401

SKILL_DOC = Path(__file__).resolve().parent.parent / "skills" / "ai-finance.md"
_BEGIN = "<!-- tools:begin (python backend/tools.py --write-docs 生成,别手改) -->"
_END = "<!-- tools:end -->"
_TYPES = {"string": "str", "number": "float", "integer": "int", "boolean": "bool"}


def markdown() -> str:
    """MCP 工具参考(Markdown)。"""
    out = []
    for t in sorted(all_tools(), key=lambda t: t.name):
        out.append(f"**`{t.name}`**{' (写操作)' if t.effect != 'read' else ''} — "
                   + t.description.replace("\n", " "))
        required = set(t.parameters.get("required", []))
        for pname, p in t.parameters["properties"].items():
            typ = _TYPES.get(p.get("type"), p.get("type", "str"))
            if "enum" in p:
                typ += " ∈ " + " / ".join(map(str, p["enum"]))
            need = "必填" if pname in required else "可选"
            out.append(f"- `{pname}` ({typ}, {need})" + (f": {p['description']}"
                                                          if p.get("description") else ""))
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_doc(doc: str) -> str:
    """把文档里两个标记之间的部分换成最新的工具参考。"""
    head, _, rest = doc.partition(_BEGIN)
    _, _, tail = rest.partition(_END)
    if not rest:
        raise ValueError(f"{SKILL_DOC} 里没有 {_BEGIN} 标记")
    return f"{head}{_BEGIN}\n{markdown()}{_END}{tail}"


if __name__ == "__main__":
    if sys.argv[1:] == ["--write-docs"]:
        SKILL_DOC.write_text(render_doc(SKILL_DOC.read_text(encoding="utf-8")), encoding="utf-8")
        print(f"已更新 {SKILL_DOC}")
    else:
        print(markdown())
