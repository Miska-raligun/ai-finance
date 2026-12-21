"""投资的写入接口(handlers.invest_*)和助手工具(handlers.invest_tools)。"""


def _seed_fund_type(app):
    from db import get_db
    from datetime import datetime
    db = get_db()
    db.execute(
        "INSERT OR IGNORE INTO asset_types (user_id, name, shape, quote_source, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (1, "基金", "security_auto", "fund", datetime.utcnow().isoformat(timespec="seconds")),
    )
    db.commit()


def test_invest_add_asset_and_summary(app):
    from handlers import invest_add_asset
    from handlers.invest_tools import portfolio_summary
    from tool_registry import acting_as
    with app.app_context():
        _seed_fund_type(app)
        msg = invest_add_asset(1, {
            "名称": "科技ETF", "类型": "基金",
            "数量": 500, "成本": 1000, "现值": 1200,
        })
        assert msg.startswith("✅")

        with acting_as(1):
            summary = portfolio_summary()
        assert summary["has_assets"] and summary["total_value"] == 1200
        assert summary["total_pnl"] == 200
        assert [h["name"] for h in summary["holdings"]] == ["科技ETF"]


def test_portfolio_ignores_deleted_assets(app):
    """以前组合统计没排除已删除的资产。"""
    from db import get_db
    from handlers import invest_add_asset
    from handlers.invest_tools import portfolio_summary, query_assets
    from tool_registry import acting_as
    with app.app_context():
        _seed_fund_type(app)
        invest_add_asset(1, {"名称": "A", "类型": "基金", "现值": 100})
        invest_add_asset(1, {"名称": "B", "类型": "基金", "现值": 900})
        get_db().execute("UPDATE assets SET deleted_at = '2026-01-01' WHERE name = 'B'")
        get_db().commit()
        with acting_as(1):
            assert portfolio_summary()["total_value"] == 100
            assert query_assets()["count"] == 1


def test_invest_update_value_unknown(app):
    from handlers.invest_tools import update_asset_value
    from tool_registry import acting_as
    with app.app_context(), acting_as(1):
        assert "没找到" in update_asset_value("不存在", 10)


def test_invest_add_goal_requires_target(app):
    from handlers import invest_add_goal
    with app.app_context():
        msg = invest_add_goal(1, {"名称": "留学基金"})
        assert msg.startswith("⚠️")


def test_invest_add_asset_rejects_bad_type(app):
    from handlers import invest_add_asset
    with app.app_context():
        msg = invest_add_asset(1, {"名称": "X", "类型": "bogus"})
        assert msg.startswith("⚠️")
