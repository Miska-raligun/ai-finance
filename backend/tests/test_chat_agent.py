"""Anon 聊天助手端到端:提交 → 后台作业(多轮工具)→ 轮询 → 聊天记录 / 待确认卡片。

模型用按脚本回答的假 provider 代替,工具、数据库、作业、路由都是真的。
"""
from __future__ import annotations

import io
import json
import threading
import time

import pytest

from tests.test_llm_stream import Scripted


def _uid(client) -> int:
    with client.session_transaction() as s:
        return s["user_id"]


@pytest.fixture
def model(monkeypatch):
    """装上假模型。用法:fake = model(script)。"""
    def install(script):
        fake = Scripted(script)
        monkeypatch.setattr("services.llm_providers.resolve", lambda name: fake)
        return fake
    return install


def _wait(client, job_id, timeout=5.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/chat/jobs/{job_id}")
        assert r.status_code == 200
        body = r.get_json()
        if body["status"] in ("done", "failed", "cancelled"):
            return body
        time.sleep(0.03)
    raise AssertionError("回复没在时限内结束")


def _ask(client, message, channel="ledger") -> dict:
    r = client.post("/api/chat/async", json={"message": message, "channel": channel})
    assert r.status_code == 202, r.get_json()
    return _wait(client, r.get_json()["job_id"])


def _history(client, channel="ledger"):
    return [(m["role"], m["content"]) for m in
            client.get(f"/api/chat/history?channel={channel}").get_json()]


def _n_tool_results(messages) -> int:
    return sum(1 for m in messages if m["role"] == "tool")


def _seed_category(app, uid, name, type_="支出"):
    from db import get_db
    with app.app_context():
        get_db().execute("INSERT INTO categories (user_id, name, type) VALUES (?, ?, ?)",
                         (uid, name, type_))
        get_db().commit()


# ---------- 记账 ----------

def test_multi_line_message_becomes_one_card_per_expense(auth_client, model):
    """以前只读最后一行;现在整条消息给模型,一句话里几笔就几张卡。"""
    def script(messages, has_tools):
        if _n_tool_results(messages) == 0:
            assert messages[-1]["content"] == "午饭 20\n打车 15"
            return {"calls": [("add_record", {"category": "餐饮", "amount": 20, "note": "午饭"}),
                              ("add_record", {"category": "交通", "amount": "15元", "note": "打车"})]}
        return {"text": "两笔都准备好了，确认一下～"}
    model(script)

    body = _ask(auth_client, "午饭 20\n打车 15")
    assert body["status"] == "done"
    cards = body["result"]["pending_records"]
    assert [(c["category"], c["amount"], c["note"]) for c in cards] == \
        [("餐饮", 20.0, "午饭"), ("交通", 15.0, "打车")]
    assert body["result"]["reply"] == "两笔都准备好了，确认一下～"
    # 卡片只是提议:还没入账
    assert auth_client.get("/api/records").get_json()["total"] == 0
    assert _history(auth_client) == [("user", "午饭 20\n打车 15"),
                                     ("assistant", "两笔都准备好了，确认一下～")]


def test_search_then_delete_in_one_reply(auth_client, app, model):
    """多轮:先查到那条记录,再删,再回答——以前单轮工具做不到。"""
    from db import get_db
    uid = _uid(auth_client)
    with app.app_context():
        db = get_db()
        db.execute("INSERT INTO records (user_id, date, category, amount, note) "
                   "VALUES (?, date('now'), '餐饮', 38, '麦当劳')", (uid,))
        db.commit()
        rid = db.execute("SELECT id FROM records").fetchone()[0]

    def script(messages, has_tools):
        n = _n_tool_results(messages)
        if n == 0:
            return {"text": "我找找。", "calls": [("search_transactions", {"keyword": "麦当劳"})]}
        if n == 1:
            found = json.loads(messages[-1]["content"])
            assert found["records"][0]["id"] == rid
            return {"calls": [("delete_record", {"record_id": rid})]}
        return {"text": "删掉了。"}
    model(script)

    body = _ask(auth_client, "把今天麦当劳那笔删了")
    assert body["result"]["reply"] == "我找找。\n\n删掉了。"
    with app.app_context():
        assert get_db().execute("SELECT deleted_at FROM records WHERE id = ?",
                                (rid,)).fetchone()[0] is not None


def test_model_sees_history_context_and_ledger_tools(auth_client, app, model):
    _seed_category(app, _uid(auth_client), "奶茶")
    fake = model(lambda m, t: {"text": "上个月是 300。"})
    _ask(auth_client, "本月花了多少")
    _ask(auth_client, "那上个月呢")

    req = fake.requests[-1]
    system = req["messages"][0]["content"]
    assert "奶茶" in system and '"today"' in system       # 上下文:分类、日期
    turns = [(m["role"], m["content"]) for m in req["messages"][1:]]
    assert turns == [("user", "本月花了多少"), ("assistant", "上个月是 300。"),
                     ("user", "那上个月呢")]                   # 追问接得上
    names = {t["function"]["name"] for t in req["tools"]}
    assert {"add_record", "analyze_spend", "delete_record"} <= names
    assert "sell_asset" not in names and "category_sum" not in names   # 投资写操作 / 仅 MCP 的工具


def test_learned_category_overrides_model_guess(auth_client, app, model):
    from services.categorizer import remember
    uid = _uid(auth_client)
    with app.app_context():
        remember(uid, "瑞幸", "咖啡")
    model(lambda m, t: {"calls": [("add_record", {"category": "餐饮", "amount": 9.9,
                                                  "note": "瑞幸"})]}
          if _n_tool_results(m) == 0 else {"text": "好"})
    body = _ask(auth_client, "瑞幸 9.9")
    assert body["result"]["pending_records"][0]["category"] == "咖啡"


def test_bad_card_args_go_back_to_model(auth_client, model):
    def script(messages, has_tools):
        if _n_tool_results(messages) == 0:
            return {"calls": [("add_record", {"category": "餐饮", "amount": -5})]}
        err = json.loads(messages[-1]["content"])["error"]
        return {"text": f"金额不对：{err}"}
    model(script)
    body = _ask(auth_client, "午饭 -5")
    assert body["result"]["pending_records"] == []
    assert "金额必须大于 0" in body["result"]["reply"]


def test_cards_show_up_while_reply_is_still_running(auth_client, model):
    release = threading.Event()

    def script(messages, has_tools):
        if _n_tool_results(messages) == 0:
            return {"calls": [("add_record", {"category": "餐饮", "amount": 20})]}
        release.wait(5)
        return {"text": "好了"}
    model(script)
    job_id = auth_client.post("/api/chat/async", json={"message": "午饭20"}).get_json()["job_id"]
    deadline = time.time() + 5
    while time.time() < deadline:
        live = auth_client.get(f"/api/chat/jobs/{job_id}").get_json()
        if live.get("meta", {}).get("pending_records"):
            break
        time.sleep(0.02)
    else:
        raise AssertionError("卡片没提前出来")
    assert live["status"] == "running"
    release.set()
    assert _wait(auth_client, job_id)["status"] == "done"


def test_poll_returns_only_new_text(auth_client, model):
    release = threading.Event()

    class Slow:
        name = "openai"

        def call_stream(self, **kw):
            yield {"delta": "你好，"}
            release.wait(5)
            yield {"delta": "我是 Anon"}
            yield {"message": {"role": "assistant", "content": "你好，我是 Anon"}}

    import services.llm_providers as providers
    providers_resolve = providers.resolve
    providers.resolve = lambda name: Slow()
    try:
        job_id = auth_client.post("/api/chat/async", json={"message": "hi"}).get_json()["job_id"]
        deadline = time.time() + 5
        while time.time() < deadline:
            live = auth_client.get(f"/api/chat/jobs/{job_id}?since=0").get_json()
            if live.get("length"):
                break
            time.sleep(0.02)
        assert live["text"] == "你好，" and live["length"] == 3
        live = auth_client.get(f"/api/chat/jobs/{job_id}?since=3").get_json()
        assert live["text"] == ""
        release.set()
        assert _wait(auth_client, job_id)["result"]["reply"] == "你好，我是 Anon"
    finally:
        providers.resolve = providers_resolve


# ---------- 出错 / 额度 / 取消 ----------

def test_model_error_fails_job_and_is_saved_to_history(auth_client, monkeypatch):
    class Boom:
        name = "openai"

        def call_stream(self, **kw):
            yield {"error": "请求超时（300s）"}
    monkeypatch.setattr("services.llm_providers.resolve", lambda name: Boom())
    body = _ask(auth_client, "本月分析")
    assert body["status"] == "failed" and "请求超时" in body["error"]
    assert _history(auth_client)[-1] == ("assistant", "⚠️ 出错了：请求超时（300s）")


def test_quota_exceeded_is_a_friendly_reply(auth_client, monkeypatch):
    import services.llm as llm

    def over(*a, **k):
        raise llm.LLMQuotaExceeded("今日额度用完")
    monkeypatch.setattr(llm, "_reserve_quota_slot", over)
    body = _ask(auth_client, "hi")
    assert body["status"] == "done" and "额度已用完" in body["result"]["reply"]


def test_cancel_stops_and_keeps_partial_reply(auth_client, monkeypatch):
    started, release = threading.Event(), threading.Event()

    class Slow:
        name = "openai"

        def call_stream(self, **kw):
            yield {"delta": "写到一半"}
            started.set()
            release.wait(5)
            yield {"delta": "……"}
            yield {"message": {"role": "assistant", "content": "写到一半……"}}
    monkeypatch.setattr("services.llm_providers.resolve", lambda name: Slow())
    job_id = auth_client.post("/api/chat/async", json={"message": "hi"}).get_json()["job_id"]
    assert started.wait(5)
    assert auth_client.post(f"/api/chat/jobs/{job_id}/cancel").get_json() == {"success": True}
    release.set()
    assert _wait(auth_client, job_id)["status"] == "cancelled"
    deadline = time.time() + 5
    while time.time() < deadline and len(_history(auth_client)) < 2:
        time.sleep(0.02)
    assert _history(auth_client)[-1] == ("assistant", "写到一半")


# ---------- 投资顾问 ----------

def test_invest_channel_has_own_history_and_tools(auth_client, app, model):
    from db import get_db
    uid = _uid(auth_client)
    with app.app_context():
        get_db().execute("INSERT INTO asset_types (user_id, name, shape) VALUES (?, '基金', 'lump')",
                         (uid,))
        get_db().commit()

    def script(messages, has_tools):
        if _n_tool_results(messages) == 0:
            return {"calls": [("add_asset", {"name": "沪深300", "type": "股票"}),
                              ("add_asset", {"name": "沪深300", "type": "基金",
                                             "current_value": 1000})]}
        return {"text": "登记好了"}
    fake = model(script)
    body = _ask(auth_client, "我买了 1000 块沪深300", channel="invest")

    assert [a["type"] for a in body["result"]["pending_assets"]] == ["基金"]
    tool_msgs = [m for m in fake.requests[1]["messages"] if m["role"] == "tool"]
    assert "资产类型「股票」还没建" in json.loads(tool_msgs[0]["content"])["error"]
    names = {t["function"]["name"] for t in fake.requests[0]["tools"]}
    assert {"add_asset", "portfolio_summary", "query_ledger_sql"} <= names
    assert "add_record" not in names
    assert "基金" in fake.requests[0]["messages"][0]["content"]
    assert len(_history(auth_client, "invest")) == 2 and _history(auth_client, "ledger") == []

    auth_client.delete("/api/chat/history?channel=invest")
    assert _history(auth_client, "invest") == []


# ---------- 图片 ----------

def _png() -> bytes:
    return (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\x00\x01\x00\x00\x05"
            b"\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")


def _upload(client, channel="ledger", data=None, mime="image/png"):
    return client.post("/api/chat/image", data={
        "image": (io.BytesIO(data if data is not None else _png()), "x.png", mime),
        "channel": channel}, content_type="multipart/form-data")


def test_receipt_image_becomes_cards_with_receipt(auth_client, model, monkeypatch):
    monkeypatch.setattr("services.ocr.recognize_image",
                        lambda b64, mime, channel: ("星巴克 拿铁 32.00", None))

    def script(messages, has_tools):
        if _n_tool_results(messages) == 0:
            assert "星巴克 拿铁 32.00" in messages[-1]["content"]
            return {"calls": [("add_record", {"category": "餐饮", "amount": 32, "note": "星巴克"})]}
        return {"text": "识别到一笔 32 元"}
    model(script)

    r = _upload(auth_client)
    assert r.status_code == 202
    receipt_id = r.get_json()["receipt_id"]
    body = _wait(auth_client, r.get_json()["job_id"])
    assert body["result"]["pending_records"][0]["receipt_id"] == receipt_id
    assert _history(auth_client)[0][1].startswith("[上传了一张图片")


def test_ocr_failure_fails_job_but_keeps_receipt(auth_client, monkeypatch):
    monkeypatch.setattr("services.ocr.recognize_image",
                        lambda b64, mime, channel: (None, "无法连接图片识别服务"))
    r = _upload(auth_client)
    body = _wait(auth_client, r.get_json()["job_id"])
    assert body["status"] == "failed" and "无法连接图片识别服务" in body["error"]
    assert r.get_json()["receipt_id"]
    assert _history(auth_client)[-1][0] == "assistant"


@pytest.mark.parametrize("kwargs,status", [
    ({"data": b"garbage", "mime": "text/plain"}, 400),
    ({"channel": "nope"}, 400),
    ({"data": b"x" * (10 * 1024 * 1024 + 1)}, 400),
])
def test_image_upload_validation(auth_client, kwargs, status):
    assert _upload(auth_client, **kwargs).status_code == status


def test_image_upload_requires_file(auth_client):
    assert auth_client.post("/api/chat/image").status_code == 400


# ---------- 接口校验 / 确认入账 ----------

@pytest.mark.parametrize("payload", [{"message": "  "}, {"message": "hi", "channel": "x"},
                                     {"message": 5}])
def test_chat_async_validation(auth_client, payload):
    assert auth_client.post("/api/chat/async", json=payload).status_code == 400


def test_jobs_are_private_to_their_owner(auth_client, app, model):
    model(lambda m, t: {"text": "hi"})
    job_id = auth_client.post("/api/chat/async", json={"message": "hi"}).get_json()["job_id"]
    _wait(auth_client, job_id)
    from werkzeug.security import generate_password_hash
    from db import get_db
    with app.app_context():
        get_db().execute("INSERT INTO users (username, password) VALUES ('other', ?)",
                         (generate_password_hash("x"),))
        get_db().commit()
        other = get_db().execute("SELECT id FROM users WHERE username = 'other'").fetchone()[0]
    with auth_client.session_transaction() as s:
        s["user_id"] = other
    assert auth_client.get(f"/api/chat/jobs/{job_id}").status_code == 404


def test_commit_record_teaches_categorizer(auth_client, app):
    r = auth_client.post("/api/commit_record", json={
        "type": "expense", "category": "咖啡", "amount": 9.9, "date": "2025-03-01", "note": "瑞幸"})
    assert r.status_code == 200 and r.get_json()["success"]
    from services.categorizer import lookup_cache
    with app.app_context():
        assert lookup_cache(_uid(auth_client), "瑞幸") == "咖啡"
