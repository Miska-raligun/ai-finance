"""安全中间件:白名单、频率封禁、404 扫描封禁、AI 判定、配置开关。"""
from __future__ import annotations

import pytest
from flask import Flask


@pytest.fixture
def waf(monkeypatch):
    import llm_security_middleware as m
    for d in (m.ip_block_counts, m.ip_blacklist, m.ip_404_times, m.ip_req_times):
        d.clear()
    calls = []
    monkeypatch.setattr(m, "query_llm_for_decision", lambda info: calls.append(info) or "log")
    app = Flask(__name__)
    m.register_llm_security(app)

    @app.route("/api/records")
    def ok():
        return "ok"

    @app.route("/other")
    def other():
        return "other"

    return m, app.test_client(), calls


def _get(client, path, ip="1.1.1.1"):
    return client.get(path, headers={"X-Real-IP": ip})


def test_whitelisted_path_skips_ai_and_rate_limit(waf, monkeypatch):
    m, c, calls = waf
    monkeypatch.setenv("WAF_RATE_LIMIT", "2")
    for _ in range(5):
        assert _get(c, "/api/records").status_code == 200
    assert calls == []


def test_share_page_and_job_polling_are_whitelisted(waf):
    """分享页和后台任务轮询以前不在白名单里,访问稍多就被封 IP。"""
    m, _, _ = waf
    assert m.is_whitelisted("/api/public/trips/abc/photos/x")
    assert m.is_whitelisted("/api/ai-jobs/12")


def test_rate_limit_bans_ip_and_ban_covers_every_path(waf, monkeypatch):
    m, c, _ = waf
    monkeypatch.setenv("WAF_RATE_LIMIT", "3")
    codes = [_get(c, "/other").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert _get(c, "/api/records").status_code == 403        # 封禁对所有路径生效
    assert _get(c, "/api/records", ip="2.2.2.2").status_code == 200


def test_ai_block_bans_after_consecutive_blocks(waf, monkeypatch):
    m, c, _ = waf
    monkeypatch.setenv("WAF_BLOCK_LIMIT", "2")
    answers = iter(["block", "log", "block", "block"])
    monkeypatch.setattr(m, "query_llm_for_decision", lambda info: next(answers))
    assert _get(c, "/other").status_code == 403
    assert _get(c, "/other").status_code == 200              # 放行一次,计数清零
    assert _get(c, "/other").status_code == 403
    assert _get(c, "/other").status_code == 403              # 连续第 2 次 → 封
    assert "1.1.1.1" in m.ip_blacklist


def test_404_scan_bans(waf, monkeypatch):
    m, c, _ = waf
    monkeypatch.setenv("WAF_404_LIMIT", "3")
    codes = [_get(c, f"/nope{i}.php").status_code for i in range(3)]
    assert codes == [404, 404, 403]
    assert _get(c, "/api/records").status_code == 403


def test_no_waf_key_means_no_ai_call(monkeypatch):
    import llm_security_middleware as m
    monkeypatch.setenv("DEEPSEEK_API_KEY_WAF", "")
    called = []
    monkeypatch.setattr("services.llm._call_llm", lambda *a, **kw: called.append(1))
    assert m.query_llm_for_decision({"path": "/x"}) == "log"
    assert called == []


def test_ai_decision_parsing_and_failure_is_allow(monkeypatch):
    import llm_security_middleware as m
    monkeypatch.setenv("DEEPSEEK_API_KEY_WAF", "k")
    replies = iter([{"choices": [{"message": {"content": " Block\n"}}]},
                    {"error": {"message": "timeout"}},
                    {"choices": [{"message": {"content": "随便说点什么"}}]}])
    seen = {}

    def fake(messages, **kw):
        seen.update(kw)
        return next(replies)

    monkeypatch.setattr("services.llm._call_llm", fake)
    assert m.query_llm_for_decision({"path": "/x"}) == "block"
    assert seen["endpoint"] == "security.waf" and seen["llm"]["apikey"] == "k"
    assert m.query_llm_for_decision({"path": "/x"}) == "log"      # 调用失败 → 放行
    assert m.query_llm_for_decision({"path": "/x"}) == "log"      # 答非所问 → 放行


def test_waf_can_be_disabled(monkeypatch):
    import llm_security_middleware as m
    monkeypatch.setenv("WAF_ENABLED", "0")
    app = Flask(__name__)
    m.register_llm_security(app)
    assert not app.before_request_funcs.get(None)
