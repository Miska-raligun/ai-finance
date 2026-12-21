"""analyze_spend 工具:总额要把所有分类都算上,排行只列前几名,已删的不算。"""
from __future__ import annotations

from datetime import datetime

import pytest

MONTH = datetime.now().strftime("%Y-%m")


def _prev(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


@pytest.fixture
def seeded(app, auth_client):
    """本月 7 个支出分类(排行只列 5 个),外加:
    * 一条已软删的大额记录 —— 不该算进任何总额
    * 很多条历史上的大额"房租",以及本月才出现的"旅行" ——
      旧实现按历史累计取前 10 个分类,分类一多,本月的冷门分类会被漏掉
    """
    from db import get_db
    with auth_client.session_transaction() as s:
        uid = s["user_id"]
    with app.app_context():
        db = get_db()
        add = lambda tbl, cat, amt, date, deleted=None: db.execute(  # noqa: E731
            f"INSERT INTO {tbl} (user_id, category, amount, note, date, deleted_at) "
            "VALUES (?, ?, ?, '', ?, ?)", (uid, cat, amt, date, deleted))
        for cat, amt in [("餐饮", 1200), ("购物", 800), ("交通", 300), ("娱乐", 200),
                         ("医疗", 150), ("通讯", 100), ("旅行", 50)]:
            add("records", cat, amt, f"{MONTH}-05")
        add("records", "其它", 9999, f"{MONTH}-06", "2026-01-01T00:00:00")   # 已删
        # 历史上有 10 个比"旅行"大得多的分类(都不在本月)
        for i in range(10):
            add("records", f"历史{i}", 5000, "2020-01-01")
        add("records", "餐饮", 1000, f"{_prev(MONTH)}-10")                   # 上月
        add("income", "工资", 8000, f"{MONTH}-01")
        add("income", "加班", 5000, f"{MONTH}-02", "2026-01-01T00:00:00")     # 已删
        db.commit()
    return uid


def _run(app, uid, month=None):
    from handlers.ledger_tools import analyze_spend
    from tool_registry import acting_as
    with app.app_context(), acting_as(uid):
        return analyze_spend(month or "")


def test_total_includes_every_category_not_just_top5(app, seeded):
    out = _run(app, seeded)
    # 7 个分类合计 2800;前 5 名只有 2650
    assert out["spend_total"] == 2800.0
    assert out["spend_count"] == 7
    ranking = out["spend_ranking"]
    assert len(ranking["top"]) == 5
    assert ranking["others_count"] == 2 and ranking["others_total"] == 150.0
    assert ranking["top"][0] == {"category": "餐饮", "amount": 1200.0, "share_pct": 42.86}


def test_deleted_records_are_excluded(app, seeded):
    out = _run(app, seeded)
    cats = [r["category"] for r in out["spend_ranking"]["top"]]
    assert "其它" not in cats
    assert out["income_total"] == 8000.0          # 已删的 5000 加班费不算
    assert out["balance"] == 5200.0


def test_month_over_month_uses_full_total(app, seeded):
    prev = _run(app, seeded)["previous_month"]
    assert prev["spend_total"] == 1000.0
    assert prev["spend_change_pct"] == 180.0      # 2800 vs 1000


def test_all_time_kept_separate(app, seeded):
    """历史累计单独放在 all_time 里,别和本月混在一起。"""
    out = _run(app, seeded)
    assert out["all_time"]["spend_total"] == 2800.0 + 1000.0 + 10 * 5000
    assert out["spend_total"] == 2800.0


def test_explicit_month_and_empty_month(app, seeded):
    out = _run(app, seeded, "2019-06")
    assert out["month"] == "2019-06"
    assert out["spend_total"] == 0.0 and out["spend_ranking"]["top"] == []
