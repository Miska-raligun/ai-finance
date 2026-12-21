"""模型调用层:各家 provider 的消息转换、流式解析、stream_completion、多轮工具循环。"""
from __future__ import annotations

import io
import json

import pytest
import requests


# ---------- 各家 provider:多轮工具对话的消息转换 ----------

_CONVO = [
    {"role": "system", "content": "你是助手"},
    {"role": "user", "content": "午饭 20,打车 15"},
    {"role": "assistant", "content": "我来记一下", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "add_record", "arguments": '{"amount": 20}'},
         "gemini_thought_signature": "sig-1"},
        {"id": "c2", "type": "function", "function": {"name": "add_record", "arguments": '{"amount": 15}'}},
    ], "reasoning_content": "想了想"},
    {"role": "tool", "tool_call_id": "c1", "name": "add_record", "content": "ok1"},
    {"role": "tool", "tool_call_id": "c2", "name": "add_record", "content": "ok2"},
    {"role": "assistant", "content": "记好啦"},
]


def test_openai_clean_messages_keeps_standard_fields_only():
    from services.llm_providers.openai_compat import _clean_messages
    out = _clean_messages(_CONVO)
    tc = out[2]["tool_calls"][0]
    assert set(tc) == {"id", "type", "function"}                 # 别家的附加字段不外发
    assert out[2]["reasoning_content"] == "想了想"                 # 推理模型要求带回
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": "ok1"}


def test_anthropic_converts_tool_turns_and_merges_results():
    from services.llm_providers.anthropic import _split_system
    system, msgs = _split_system(_CONVO)
    assert system == "你是助手"
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    blocks = msgs[1]["content"]
    assert blocks[0] == {"type": "text", "text": "我来记一下"}
    assert blocks[1] == {"type": "tool_use", "id": "c1", "name": "add_record", "input": {"amount": 20}}
    # 同一轮两个工具结果在同一条 user 消息里
    assert [b["tool_use_id"] for b in msgs[2]["content"]] == ["c1", "c2"]


def test_gemini_converts_tool_turns_and_keeps_thought_signature():
    from services.llm_providers.gemini import _convert_messages
    system, contents = _convert_messages(_CONVO)
    assert system == "你是助手"
    assert [c["role"] for c in contents] == ["user", "model", "user", "model"]
    call = contents[1]["parts"][1]
    assert call["functionCall"] == {"name": "add_record", "args": {"amount": 20}}
    assert call["thoughtSignature"] == "sig-1"
    responses = contents[2]["parts"]
    assert [p["functionResponse"]["name"] for p in responses] == ["add_record", "add_record"]
    assert responses[0]["functionResponse"]["response"] == {"result": "ok1"}


def test_gemini_response_keeps_thought_signature_for_next_turn():
    from services.llm_providers.gemini import _to_openai_response
    data = {"candidates": [{"content": {"parts": [
        {"functionCall": {"name": "x", "args": {"a": 1}, "id": "fc1"}, "thoughtSignature": "s"}]}}]}
    tc = _to_openai_response(data)["choices"][0]["message"]["tool_calls"][0]
    assert tc["id"] == "fc1" and tc["gemini_thought_signature"] == "s"


# ---------- OpenAI 兼容流式 ----------

def _sse(lines: list[dict | str]):
    r = requests.models.Response()
    r.status_code = 200
    r.headers["Content-Type"] = "text/event-stream"          # 故意不带 charset
    body = "".join(f"data: {l if isinstance(l, str) else json.dumps(l, ensure_ascii=False)}\n\n"
                   for l in lines)
    r.raw = io.BytesIO(body.encode("utf-8"))
    return r


def _delta(**d):
    return {"choices": [{"delta": d}]}


def test_openai_stream_utf8_text_reasoning_and_tool_call_deltas(monkeypatch):
    from services.llm_providers.openai_compat import _OpenAICompat
    lines = [
        _delta(reasoning_content="想"),
        _delta(content="你好，"),
        _delta(content="我查一下"),
        _delta(tool_calls=[{"index": 0, "id": "call_a", "function": {"name": "query_", "arguments": '{"key'}}]),
        _delta(tool_calls=[{"index": 0, "function": {"name": "records", "arguments": 'word": "麦当劳"}'}}]),
        {"choices": [], "usage": {"total_tokens": 9}},
        "[DONE]",
    ]
    monkeypatch.setattr("requests.post", lambda *a, **kw: _sse(lines))
    evs = list(_OpenAICompat().call_stream(messages=[], api_key="k", url="http://x", model="m",
                                           tools=[{"type": "function"}]))
    assert [e["delta"] for e in evs if "delta" in e] == ["你好，", "我查一下"]   # 没有乱码
    assert {"usage": {"total_tokens": 9}} in evs
    msg = evs[-1]["message"]
    assert msg["content"] == "你好，我查一下" and msg["reasoning_content"] == "想"
    assert msg["tool_calls"] == [{"id": "call_a", "type": "function", "function": {
        "name": "query_records", "arguments": '{"keyword": "麦当劳"}'}}]


def test_openai_stream_http_error(monkeypatch):
    from services.llm_providers.openai_compat import _OpenAICompat
    r = requests.models.Response()
    r.status_code = 401
    r._content = b'{"error": "bad key"}'
    monkeypatch.setattr("requests.post", lambda *a, **kw: r)
    evs = list(_OpenAICompat().call_stream(messages=[], api_key="k", url="http://x", model="m"))
    assert evs == [{"error": 'HTTP 401: {"error": "bad key"}'}]


# ---------- stream_completion ----------

def test_stream_completion_streams_and_records_usage(app, monkeypatch):
    import services.llm as llm

    class _P:
        name = "openai"

        def call_stream(self, **kw):
            yield {"reasoning": "嗯"}
            yield {"delta": "好"}
            yield {"usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}}
            yield {"message": {"role": "assistant", "content": "好"}}

    monkeypatch.setattr("services.llm_providers.resolve", lambda name: _P())
    with app.app_context():
        evs = list(llm.stream_completion([], {"apikey": "k"}, endpoint="t.stream"))
        row = __import__("db").get_db().execute(
            "SELECT status, total_tokens FROM llm_usage WHERE endpoint = 't.stream'").fetchone()
    assert evs == [("thinking", None), ("text", "好"), ("message", {"role": "assistant", "content": "好"})]
    assert (row["status"], row["total_tokens"]) == ("success", 4)


def test_stream_completion_fallback_for_non_streaming_provider(app, monkeypatch):
    """Anthropic / Gemini 没有 call_stream:一次性调用,事件形状一样(含工具调用)。"""
    import services.llm as llm
    seen = {}

    class _P:
        name = "anthropic"

        def call(self, **kw):
            seen.update(kw)
            return {"choices": [{"message": {"content": "查一下", "tool_calls": [{"id": "t"}]}}]}

    monkeypatch.setattr("services.llm_providers.resolve", lambda name: _P())
    with app.app_context():
        evs = list(llm.stream_completion([], {"provider": "anthropic", "apikey": "k"},
                                         tools=[{"type": "function"}], endpoint="t"))
    assert seen["tool_choice"] == "auto" and seen["tools"]
    assert evs[0] == ("text", "查一下")
    assert evs[1] == ("message", {"content": "查一下", "tool_calls": [{"id": "t"}], "role": "assistant"})


def test_stream_completion_error_and_quota(app, monkeypatch):
    import services.llm as llm

    class _P:
        name = "openai"

        def call_stream(self, **kw):
            yield {"error": "请求超时（300s）"}

    monkeypatch.setattr("services.llm_providers.resolve", lambda name: _P())
    with app.app_context():
        assert list(llm.stream_completion([], {"apikey": "k"})) == [("error", "请求超时（300s）", None)]

    def over(*a, **k):
        raise llm.LLMQuotaExceeded("今日额度用完")
    monkeypatch.setattr(llm, "_reserve_quota_slot", over)
    with app.app_context():
        assert list(llm.stream_completion([], {"apikey": "k"}))[0][2] == "quota_exceeded"


# ---------- 多轮工具循环 ----------

class Scripted:
    """按脚本回答的假模型。script(messages, has_tools) → {"text": str, "calls": [(name, args)]}"""
    name = "openai"

    def __init__(self, script):
        self.script = script
        self.requests: list[dict] = []

    def call_stream(self, *, messages, tools=None, **kw):
        self.requests.append({"messages": json.loads(json.dumps(messages)), "tools": tools})
        turn = self.script(messages, bool(tools)) or {}
        msg = {"role": "assistant", "content": turn.get("text") or None}
        if turn.get("text"):
            yield {"delta": turn["text"]}
        if turn.get("calls"):
            msg["tool_calls"] = [{"id": f"c{i}", "type": "function",
                                  "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}}
                                 for i, (n, a) in enumerate(turn["calls"])]
        yield {"message": msg}


def _tools():
    from tool_registry import Tool
    def mk(name, effect="read"):
        return Tool(name=name, fn=lambda **k: k, effect=effect, channels=frozenset(), card=None,
                    description=name, parameters={"type": "object", "properties": {}, "required": []},
                    _hints={})
    return [mk("lookup"), mk("act", "write")]


def _run(app, monkeypatch, script, **kw):
    from services.agent import run_agent
    fake = Scripted(script)
    monkeypatch.setattr("services.llm_providers.resolve", lambda name: fake)
    texts, statuses = [], []
    executed = []

    def execute(tool, args):
        executed.append((tool.name, args))
        return {"ok": True, "echo": args}

    with app.app_context():
        res = run_agent([{"role": "user", "content": "hi"}], _tools(), execute=execute,
                        llm={"apikey": "k"}, on_text=texts.append, on_status=statuses.append, **kw)
    return res, fake, executed, texts, statuses


def _tool_results(fake, i):
    return [m for m in fake.requests[i]["messages"] if m["role"] == "tool"]


def test_agent_multi_round_then_answer(app, monkeypatch):
    def script(messages, has_tools):
        n = sum(1 for m in messages if m["role"] == "tool")
        if n == 0:
            return {"text": "我查一下", "calls": [("lookup", {"q": 1})]}
        if n == 1:
            return {"calls": [("act", {"id": 9})]}
        return {"text": "搞定"}
    res, fake, executed, texts, statuses = _run(app, monkeypatch, script)
    assert executed == [("lookup", {"q": 1}), ("act", {"id": 9})]
    assert res.text == "我查一下\n\n搞定" and "".join(texts) == res.text
    assert statuses == ["正在查询…", "正在执行…"]
    assert json.loads(_tool_results(fake, 1)[0]["content"]) == {"ok": True, "echo": {"q": 1}}
    assert res.rounds == 3


def test_agent_bad_calls_are_reported_back_to_model(app, monkeypatch):
    def script(messages, has_tools):
        if not any(m["role"] == "tool" for m in messages):
            return {"calls": [("nope", {}), ("lookup", "not-a-dict")]}
        return {"text": "好"}
    res, fake, executed, _, _ = _run(app, monkeypatch, script)
    errs = [json.loads(m["content"])["error"] for m in _tool_results(fake, 1)]
    assert "没有叫 nope 的工具" in errs[0] and "JSON" in errs[1]
    assert executed == [] and res.text == "好"


def test_agent_round_limit_forces_answer_without_tools(app, monkeypatch):
    def script(messages, has_tools):
        return {"calls": [("lookup", {})]} if has_tools else {"text": "就这些"}
    res, fake, executed, _, _ = _run(app, monkeypatch, script, max_rounds=2,
                                     final_nudge="别再调工具了")
    assert len(executed) == 2 and res.text == "就这些"
    assert fake.requests[-1]["tools"] is None
    assert fake.requests[-1]["messages"][-1] == {"role": "system", "content": "别再调工具了"}


def test_agent_error_before_any_text_raises(app, monkeypatch):
    from services.agent import AgentError

    class _Err:
        name = "openai"

        def call_stream(self, **kw):
            yield {"error": "upstream boom"}

    monkeypatch.setattr("services.llm_providers.resolve", lambda name: _Err())
    from services.agent import run_agent
    with app.app_context(), pytest.raises(AgentError, match="upstream boom"):
        run_agent([], [], execute=lambda t, a: None, llm={"apikey": "k"})
