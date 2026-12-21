"""助手工具注册表:每个工具只定义一次,聊天助手和 MCP 共用。"""
from __future__ import annotations

import pytest

import tools  # noqa: F401  注册全部工具
from tool_registry import CHANNELS, acting_as, all_tools, current_user_id, for_channel, get


def test_every_tool_is_documented_and_schema_is_valid():
    for t in all_tools():
        assert t.description, t.name
        props = t.parameters["properties"]
        for p in t.parameters["required"]:
            assert p in props, (t.name, p)
        for name, schema in props.items():
            assert schema["type"] in ("string", "integer", "number", "boolean"), (t.name, name)
            assert schema.get("description"), f"{t.name}.{name} 缺参数说明"


def test_effects_are_consistent():
    proposes = {t.name: t.card for t in all_tools() if t.effect == "propose"}
    assert proposes == {"add_record": "expense", "add_income": "income",
                        "add_asset": "asset", "add_goal": "goal"}
    # 删除类一律是 write(聊天助手要先确认)
    for t in all_tools():
        if t.name.startswith("delete_"):
            assert t.effect == "write", t.name


def test_channels():
    ledger = {t.name for t in for_channel("ledger")}
    invest = {t.name for t in for_channel("invest")}
    assert {"add_record", "analyze_spend", "budget_history", "set_budget"} <= ledger
    assert {"portfolio_summary", "sell_asset", "query_assets"} <= invest
    assert "add_record" not in invest           # 投资顾问里没有记账卡片
    # 只给 MCP 的老接口(功能被 query_ledger_sql 覆盖),聊天助手不用
    for name in ("category_sum", "query_income", "run_recurring_now"):
        assert get(name).channels == frozenset()
    # 一次对话给模型的工具别太多
    assert all(len(for_channel(c)) <= 25 for c in CHANNELS)


def test_clean_args_coerces_and_validates():
    t = get("add_record")
    assert t.clean_args({"category": "餐饮", "amount": "1,200元", "unknown": 1}) == \
        {"category": "餐饮", "amount": 1200.0}
    with pytest.raises(ValueError, match="amount"):
        t.clean_args({"category": "餐饮"})
    assert get("query_goals").clean_args({}) == {}


def test_current_user_requires_context():
    with pytest.raises(RuntimeError):
        current_user_id()
    with acting_as(7):
        assert current_user_id() == 7
        with acting_as(8):
            assert current_user_id() == 8
        assert current_user_id() == 7


def test_set_budget_respects_month(app):
    """旧版 set_budget 忽略「月份」参数,永远设成当月。"""
    from db import get_db
    from handlers.ledger_tools import set_budget
    with app.app_context(), acting_as(1):
        set_budget("餐饮", 800, "2030-05")
        row = get_db().execute("SELECT month, amount FROM budgets WHERE user_id = 1").fetchone()
    assert (row["month"], row["amount"]) == ("2030-05", 800)


def test_budget_history_is_read_only(app):
    """推荐预算的数据工具只读——以前的 suggest_budgets 会直接覆盖用户的预算。"""
    from db import get_db
    from handlers.ledger_tools import budget_history
    with app.app_context(), acting_as(1):
        get_db().execute("INSERT INTO records (user_id, category, amount, date) "
                         "VALUES (1, '餐饮', 300, date('now', 'start of month', '-1 month'))")
        get_db().commit()
        out = budget_history(3)
        assert out["categories"][0]["category"] == "餐饮"
        assert out["categories"][0]["monthly_avg"] == 100.0
        assert get_db().execute("SELECT COUNT(*) FROM budgets").fetchone()[0] == 0


def test_skill_doc_lists_current_tools():
    """skills/ai-finance.md 的工具参考是生成的;改了工具忘了重新生成,这里会红。
    修法:cd backend && python tools.py --write-docs"""
    import tools
    doc = tools.SKILL_DOC.read_text(encoding="utf-8")
    assert tools.render_doc(doc) == doc
