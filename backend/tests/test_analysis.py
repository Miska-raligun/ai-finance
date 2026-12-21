"""「本月分析」工具的输出:总额要把所有分类都算上,而不是只算排行里的前几名。"""
from __future__ import annotations

import re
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
    import handlers
    with app.app_context():
        return handlers.analyze_spend(uid, {"月份": month} if month else {})


def test_total_includes_every_category_not_just_top5(app, seeded):
    out = _run(app, seeded)
    # 7 个分类合计 2800;前 5 名只有 2650
    assert "本月总支出 ¥2800.00" in out
    assert "（7 笔，7 个分类）" in out
    assert "其余 2 个分类合计 ¥150.00" in out
    # 排行确实只列 5 个
    month_block = out.split("💸 本月支出排行")[1].split("📌")[0]
    assert len(re.findall(r"👉", month_block)) == 5


def test_deleted_records_are_excluded(app, seeded):
    out = _run(app, seeded)
    assert "9999" not in out and "其它" not in out
    assert "本月总收入 ¥8000.00" in out          # 已删的 5000 加班费不算
    assert "本月结余 ¥5200.00" in out


def test_month_over_month_uses_full_total(app, seeded):
    out = _run(app, seeded)
    # 本月 2800 vs 上月 1000:↑180%
    assert "支出：¥2800.00 ↑ 180.0%（上月 ¥1000.00）" in out


def test_explicit_month_and_empty_month(app, seeded):
    out = _run(app, seeded, "2019-06")
    assert "本月总支出 ¥0.00" in out
    assert "暂无支出记录" in out


def test_summary_prompt_forbids_summing_the_ranking():
    from services.llm import _summary_messages
    prompt = _summary_messages("分析一下我本月的财务状况", "…", {})[1]["content"]
    assert "严禁把排行里的分类金额相加当作总额" in prompt
