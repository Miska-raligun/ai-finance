"""通用的多轮工具调用循环(和厂商无关,和 Anon 的业务也无关)。

一轮:模型(带工具)→ 要调工具就执行、把结果交还 → 再来一轮;直到模型直接回答,
或者轮数用完(最后一轮不给工具,逼它用已有结果作答)。

正文边生成边通过 on_text 交出去;on_status 报进度("正在查询…");
cancelled() 返回 True 时尽快停下。各家 provider 的差异由 services.llm.stream_completion
和 llm_providers 抹平,这里只认 OpenAI 格式的消息。
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from tool_registry import Tool

logger = logging.getLogger(__name__)

STATUS_BY_EFFECT = {"read": "正在查询…", "write": "正在执行…", "propose": "正在整理…"}


class AgentError(RuntimeError):
    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


@dataclass
class AgentResult:
    text: str
    rounds: int
    tool_calls: list[dict] = field(default_factory=list)   # [{name, args, ok}]
    cancelled: bool = False


def _noop(*_a, **_k):
    return None


def run_agent(messages: list[dict], tools: list[Tool], *,
              execute: Callable[[Tool, dict], object],
              llm: dict | None = None,
              max_rounds: int = 5,
              endpoint: str = "agent",
              on_text: Callable[[str], None] = _noop,
              on_status: Callable[[str], None] = _noop,
              cancelled: Callable[[], bool] = lambda: False,
              final_nudge: str = "请根据已有结果直接回答。") -> AgentResult:
    """execute(tool, args) 负责真正执行一个工具并返回结果(dict / str);
    它抛出的异常会变成 {"error": ...} 交还模型,而不是让整轮失败。

    messages 会被就地追加(助手消息、工具结果),调用方可以拿来看过程。
    """
    from services.llm import stream_completion
    from tool_registry import result_text

    by_name = {t.name: t for t in tools}
    schemas = [t.schema() for t in tools]
    text_parts: list[str] = []
    log: list[dict] = []
    separator_due = False
    last_thinking = 0.0

    for round_no in range(max_rounds + 1):
        last_round = round_no == max_rounds
        if last_round:
            messages.append({"role": "system", "content": final_nudge})

        message = None
        for ev in stream_completion(messages, llm, tools=None if last_round else schemas,
                                    endpoint=endpoint):
            if cancelled():    # 取消后到达的内容一律不要
                return AgentResult("".join(text_parts), round_no + 1, log, cancelled=True)
            kind = ev[0]
            if kind == "text":
                if separator_due:
                    text_parts.append("\n\n")
                    on_text("\n\n")
                    separator_due = False
                text_parts.append(ev[1])
                on_text(ev[1])
            elif kind == "thinking":
                now = time.monotonic()
                if not text_parts and now - last_thinking > 2:
                    last_thinking = now
                    on_status("思考中…")
            elif kind == "message":
                message = ev[1]
            elif kind == "error":
                if text_parts:     # 已经写了一部分:保留,注明中断
                    note = f"\n\n⚠️ 生成中断：{ev[1]}"
                    text_parts.append(note)
                    on_text(note)
                    return AgentResult("".join(text_parts), round_no + 1, log)
                raise AgentError(ev[1], code=ev[2] if len(ev) > 2 else None)
        if cancelled():
            return AgentResult("".join(text_parts), round_no + 1, log, cancelled=True)

        calls = (message or {}).get("tool_calls") or []
        if not calls or last_round:
            return AgentResult("".join(text_parts), round_no + 1, log)

        messages.append(message)
        if text_parts:
            separator_due = True
        for call in calls:
            fn = call.get("function") or {}
            name = fn.get("name", "")
            try:
                args = json.loads(fn.get("arguments") or "{}") or {}
            except ValueError:
                args = None
            tool = by_name.get(name)
            if tool is None:
                result = {"error": f"没有叫 {name} 的工具"}
            elif not isinstance(args, dict):
                result = {"error": "参数不是合法的 JSON 对象"}
            else:
                on_status(STATUS_BY_EFFECT.get(tool.effect, "正在处理…"))
                try:
                    result = execute(tool, args)
                except Exception as e:  # noqa: BLE001  工具出错交还模型,让它换个办法或告诉用户
                    logger.warning("工具 %s 执行失败: %s", name, e)
                    result = {"error": str(e) or e.__class__.__name__}
            ok = not (isinstance(result, dict) and "error" in result)
            log.append({"name": name, "args": args, "ok": ok})
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "name": name,
                             "content": result_text(result)})
            if cancelled():
                return AgentResult("".join(text_parts), round_no + 1, log, cancelled=True)

    return AgentResult("".join(text_parts), max_rounds + 1, log)  # 不会走到这里
