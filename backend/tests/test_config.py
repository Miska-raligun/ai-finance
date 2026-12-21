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


def test_init_env_creates_file_once_with_random_secret(tmp_path):
    env = tmp_path / ".env"
    assert config.init_env(env) is True
    text = env.read_text(encoding="utf-8")
    secret = next(l for l in text.splitlines() if l.startswith("SECRET_KEY="))[11:]
    assert len(secret) == 64
    assert "\nDEEPSEEK_API_KEY=\n" in text
    assert "# WAF_RATE_LIMIT=60" in text and "# SESSION_COOKIE_SECURE=0" in text
    assert oct(env.stat().st_mode & 0o777) == "0o600"
    # 已存在就不动
    env.write_text("SECRET_KEY=keep\n", encoding="utf-8")
    assert config.init_env(env) is False
    assert env.read_text(encoding="utf-8") == "SECRET_KEY=keep\n"


def test_env_template_lists_every_setting():
    text = config.env_template()
    for name in config.names():
        assert f"{name}=" in text, name


def test_backup_keeps_newest_and_skips_missing_db(tmp_path, monkeypatch):
    import sqlite3
    import time
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "backup_db", config.BACKEND_DIR / "tools" / "backup_db.py")
    backup_db = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup_db)

    monkeypatch.setenv("DB_FILE", str(tmp_path / "missing.db"))
    assert backup_db.backup() is None

    db = tmp_path / "r.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t (x)")
    c.execute("INSERT INTO t VALUES (42)")
    c.commit()
    c.close()
    monkeypatch.setenv("DB_FILE", str(db))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "bk"))
    monkeypatch.setenv("BACKUP_KEEP", "2")
    paths = []
    for i in range(3):
        paths.append(backup_db.backup(tag=str(i)))
        time.sleep(0.01)
    left = sorted(p.name for p in (tmp_path / "bk").iterdir())
    assert left == sorted(p.name for p in paths[1:])
    assert sqlite3.connect(paths[-1]).execute("SELECT x FROM t").fetchone() == (42,)
