"""助手工具的注册表:每个工具只定义一次,聊天助手和 MCP 服务都用它。

工具就是一个带类型标注和文档的普通函数,用 @tool 注册:

    @tool(effect="read", channels=("ledger",))
    def query_goals(show_all: bool = True) -> dict:
        \"\"\"查询理财目标。

        参数:
          show_all: 是否返回备注等全部字段
        \"\"\"
        uid = current_user_id()
        ...

* 第一段文档是工具说明;「参数:」下面每行 `名字: 说明` 是参数说明
* 参数类型来自类型标注(str / int / float / bool / Literal[...]),
  没有默认值的参数是必填
* 当前用户不走参数,从 current_user_id() 取——聊天助手和 MCP 各自在调用前用
  acting_as(user_id) 设好
* effect:
    read     只读
    write    会改数据;聊天助手要先跟用户确认再调
    propose  在 App 里不直接执行,变成让用户确认的卡片(card 指明卡片种类);
             MCP 里照常执行
* channels:聊天助手的哪些对话能用(ledger 记账 / invest 投资);MCP 总是全部可用
"""
from __future__ import annotations

import inspect
import json
import re
import typing
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable, Literal

_current_user: ContextVar[int | None] = ContextVar("tool_user", default=None)

EFFECTS = ("read", "write", "propose")
CHANNELS = ("ledger", "invest")


def current_user_id() -> int:
    uid = _current_user.get()
    if uid is None:
        raise RuntimeError("工具调用缺少当前用户(调用方应先 acting_as)")
    return uid


@contextmanager
def acting_as(user_id: int):
    token = _current_user.set(user_id)
    try:
        yield
    finally:
        _current_user.reset(token)


_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}


def _parse_doc(doc: str | None) -> tuple[str, dict[str, str]]:
    doc = inspect.cleandoc(doc or "")
    head, _, tail = doc.partition("参数:")
    params = {}
    for line in tail.splitlines():
        m = re.match(r"^\s*(\w+)\s*:\s*(.+)$", line)
        if m:
            params[m.group(1)] = m.group(2).strip()
    return head.strip(), params


def _param_schema(annotation) -> dict:
    if typing.get_origin(annotation) is Literal:
        vals = list(typing.get_args(annotation))
        return {"type": _JSON_TYPES[type(vals[0])], "enum": vals}
    return {"type": _JSON_TYPES.get(annotation, "string")}


def _coerce(value, annotation):
    """模型偶尔把数字写成字符串("100")、布尔写成 "true"——按标注转一下。"""
    if typing.get_origin(annotation) is Literal:
        annotation = type(typing.get_args(annotation)[0])
    if value is None:
        return None
    if annotation is bool:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "是", "y")
        return bool(value)
    if annotation in (int, float):
        if isinstance(value, str):
            value = value.replace(",", "").replace("¥", "").replace("元", "").strip()
        return annotation(float(value)) if annotation is int else float(value)
    if annotation is str:
        return value if isinstance(value, str) else str(value)
    return value


@dataclass
class Tool:
    name: str
    fn: Callable[..., Any]
    effect: str
    channels: frozenset[str]
    card: str | None
    description: str
    parameters: dict
    _hints: dict

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": self.parameters}}

    def clean_args(self, args: dict) -> dict:
        """丢掉不认识的参数、补类型;缺必填参数抛 ValueError(说清楚缺哪个)。"""
        out = {}
        for k, v in (args or {}).items():
            if k in self._hints:
                try:
                    out[k] = _coerce(v, self._hints[k])
                except (TypeError, ValueError):
                    raise ValueError(f"参数 {k} 的值 {v!r} 格式不对") from None
        missing = [k for k in self.parameters.get("required", []) if out.get(k) in (None, "")]
        if missing:
            raise ValueError(f"缺少参数：{', '.join(missing)}")
        return out

    def call(self, args: dict):
        return self.fn(**self.clean_args(args))


_REGISTRY: dict[str, Tool] = {}


def tool(name: str | None = None, *, effect: str = "read",
         channels: tuple[str, ...] = CHANNELS, card: str | None = None):
    assert effect in EFFECTS, effect
    assert all(c in CHANNELS for c in channels), channels
    assert (effect == "propose") == bool(card), "propose 工具必须指定 card,其它不能指定"

    def deco(fn):
        hints = typing.get_type_hints(fn, include_extras=False)
        hints.pop("return", None)
        desc, docs = _parse_doc(fn.__doc__)
        props, required = {}, []
        for pname, p in inspect.signature(fn).parameters.items():
            js = _param_schema(hints.get(pname, str))
            if pname in docs:
                js["description"] = docs[pname]
            props[pname] = js
            if p.default is inspect.Parameter.empty:
                required.append(pname)
        tname = name or fn.__name__
        assert tname not in _REGISTRY, f"工具重名:{tname}"
        _REGISTRY[tname] = Tool(
            name=tname, fn=fn, effect=effect, channels=frozenset(channels), card=card,
            description=desc,
            parameters={"type": "object", "properties": props, "required": required},
            _hints=hints,
        )
        return fn
    return deco


def get(name: str) -> Tool | None:
    return _REGISTRY.get(name)


def all_tools() -> list[Tool]:
    return list(_REGISTRY.values())


def for_channel(channel: str) -> list[Tool]:
    return [t for t in _REGISTRY.values() if channel in t.channels]


def result_text(result) -> str:
    """工具结果交还给模型时的文本:结构化结果转 JSON,字符串原样。"""
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, default=str)
