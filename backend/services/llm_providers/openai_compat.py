"""OpenAI 兼容 provider：DeepSeek / SiliconFlow / Qwen / Kimi / 智谱 / Ollama /
OpenAI 本身 等所有走 /chat/completions 协议的服务。

内部消息格式本来就是 OpenAI 的,这里主要做两件事:
  * 发出去之前把消息整理成标准字段(内部可能带着别家 provider 用的附加字段,
    比较严格的服务碰到不认识的字段会直接 400)
  * 流式:正文、推理、工具调用的增量都拼好,最后交出完整的助手消息
"""
from __future__ import annotations

import json
import logging

import requests

from . import register

logger = logging.getLogger(__name__)


def _clean_messages(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        role = m.get("role")
        if role == "tool":
            out.append({"role": "tool", "tool_call_id": m.get("tool_call_id", ""),
                        "content": m.get("content") or ""})
        elif role == "assistant":
            msg: dict = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                msg["tool_calls"] = [
                    {"id": tc["id"], "type": "function",
                     "function": {"name": tc["function"]["name"],
                                  "arguments": tc["function"].get("arguments") or "{}"}}
                    for tc in m["tool_calls"]
                ]
            # 推理模型(如 DeepSeek 思考模式)在同一轮工具调用里要求把推理内容带回去
            if m.get("reasoning_content"):
                msg["reasoning_content"] = m["reasoning_content"]
            out.append(msg)
        else:
            out.append({"role": role, "content": m.get("content") or ""})
    return out


class _OpenAICompat:
    name = "openai"

    @staticmethod
    def _payload(messages, model, tools, tool_choice, temperature, stream):
        payload: dict = {"model": model, "temperature": temperature,
                         "messages": _clean_messages(messages)}
        if tools:
            payload["tools"] = tools
            if tool_choice:
                payload["tool_choice"] = tool_choice
        if stream:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
        return payload

    def call(self, *, messages, api_key, url, model, tools=None,
             tool_choice=None, temperature=0.3, timeout=10):
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        try:
            res = requests.post(url, headers=headers, timeout=timeout,
                                json=self._payload(messages, model, tools, tool_choice,
                                                   temperature, stream=False))
        except requests.exceptions.Timeout:
            return {"error": {"message": f"请求超时（{timeout}s）"}}
        except Exception as e:  # noqa: BLE001
            return {"error": {"message": str(e) or "调用异常"}}

        try:
            data = res.json()
        except ValueError:
            return {"error": {"message": f"HTTP {res.status_code} 非 JSON 响应"}}

        if "error" in data:
            return data
        if res.status_code >= 400:
            return {"error": {"message": f"HTTP {res.status_code}"}}
        return data

    def call_stream(self, *, messages, api_key, url, model, tools=None,
                    tool_choice=None, temperature=0.3, timeout=60):
        """流式。产出:
            {"delta": str}         正文增量
            {"reasoning": str}     推理内容增量(推理模型)
            {"usage": {...}}
            {"error": str}
            {"message": {...}}     结束时的完整助手消息(content / tool_calls / reasoning_content)
        timeout 是"两次收到数据之间最多等多久",不是总时长。"""
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                   "Accept": "text/event-stream"}
        try:
            resp = requests.post(url, headers=headers, timeout=timeout, stream=True,
                                 json=self._payload(messages, model, tools, tool_choice,
                                                    temperature, stream=True))
        except requests.exceptions.Timeout:
            yield {"error": f"请求超时（{timeout}s）"}
            return
        except Exception as e:  # noqa: BLE001
            yield {"error": str(e) or "调用异常"}
            return

        if resp.status_code >= 400:
            yield {"error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
            return

        # SSE 规定一律 UTF-8,但很多服务只回 `Content-Type: text/event-stream` 不带
        # charset;requests 碰到 text/* 没写 charset 时按 ISO-8859-1 解码,中文就成了
        # "ä½ å¥½" 这种乱码。显式指定。
        resp.encoding = "utf-8"
        content: list[str] = []
        reasoning: list[str] = []
        calls: dict[int, dict] = {}      # index → {id, name, arguments}
        try:
            for raw in resp.iter_lines(decode_unicode=True):
                if not raw or not raw.startswith("data:"):
                    continue
                chunk = raw[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    obj = json.loads(chunk)
                except ValueError:
                    continue
                if obj.get("error"):
                    err = obj["error"]
                    yield {"error": err.get("message") if isinstance(err, dict) else str(err)}
                    return
                for choice in obj.get("choices") or []:
                    d = choice.get("delta") or {}
                    if d.get("content"):
                        content.append(d["content"])
                        yield {"delta": d["content"]}
                    if d.get("reasoning_content"):
                        reasoning.append(d["reasoning_content"])
                        yield {"reasoning": d["reasoning_content"]}
                    for tc in d.get("tool_calls") or []:
                        slot = calls.setdefault(tc.get("index", len(calls)),
                                                {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                if obj.get("usage"):
                    yield {"usage": obj["usage"]}
        except requests.exceptions.RequestException as e:
            yield {"error": f"连接中断：{e}"}
            return

        message: dict = {"role": "assistant", "content": "".join(content) or None}
        if calls:
            message["tool_calls"] = [
                {"id": c["id"] or f"call_{i}", "type": "function",
                 "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                for i, c in sorted(calls.items())
            ]
        if reasoning:
            message["reasoning_content"] = "".join(reasoning)
        yield {"message": message}


register(_OpenAICompat())
