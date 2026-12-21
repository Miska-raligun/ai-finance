"""config.py:默认值、按类型转换、运行中改环境变量立即生效、错误格式报清楚。"""
from __future__ import annotations

import pytest

import config


def test_defaults_and_types(monkeypatch):
    monkeypatch.delenv("AI_JOB_WORKERS", raising=False)
    assert config.AI_JOB_WORKERS == 4
    assert isinstance(config.WAF_WHITELIST, list)
    assert isinstance(config.RATE_LIMITS, dict)


def test_env_overrides_at_access_time(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_LONG", "42")
    assert config.LLM_TIMEOUT_LONG == 42
    monkeypatch.setenv("CSRF_ENABLED", "false")
    assert config.CSRF_ENABLED is False
    monkeypatch.setenv("DEPLOY_SERVICES", "a, b ,c")
    assert config.DEPLOY_SERVICES == ["a", "b", "c"]
    monkeypatch.setenv("RATE_LIMITS", '{"x.y": "1/minute"}')
    assert config.RATE_LIMITS == {"x.y": "1/minute"}


def test_bad_value_names_the_setting(monkeypatch):
    monkeypatch.setenv("AI_JOB_WORKERS", "four")
    with pytest.raises(ValueError, match="AI_JOB_WORKERS"):
        _ = config.AI_JOB_WORKERS


def test_unknown_setting():
    with pytest.raises(AttributeError):
        _ = config.NOT_A_SETTING


def test_describe_masks_secrets(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "super-secret-value")
    rows = {n: v for n, v, _ in config.describe()}
    assert rows["SECRET_KEY"] == "(已设置)"
    assert "super-secret-value" not in str(rows)


def test_no_module_reads_env_directly():
    """配置只在 config.py 里读:别的模块不许再 os.getenv。"""
    import pathlib
    import re
    root = pathlib.Path(config.__file__).parent
    offenders = []
    for p in root.rglob("*.py"):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(("tests/", "venv/")) or rel == "config.py":
            continue
        if re.search(r"os\.getenv|environ\.get\(|environ\[", p.read_text(encoding="utf-8")):
            offenders.append(rel)
    # 这两个是"写":minimax_mcp_server 把 key 交给第三方库;eval_chat 在读配置之前
    # 把数据库和日志指到临时目录
    assert sorted(offenders) == ["minimax_mcp_server.py", "tools/eval_chat.py"]
