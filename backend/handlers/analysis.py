"""财务分析报告(聊天里「本月分析」调的工具)。"""
from __future__ import annotations

from typing import Any

from constants import PARAM_MONTH
from db import get_db

from ._common import cur_month, prev_month_of

TOP_N = 5


def _by_category(db, table: str, user_id: int, month: str) -> list[dict]:
    """每个分类的本月合计、本月笔数和历史累计。**不限条数**:排行只取前几名,
    但本月总额必须把所有分类都算进去。已软删的记录不算。"""
    rows = db.execute(
        f"""
        SELECT category,
               SUM(amount) AS overall_total,
               SUM(CASE WHEN strftime('%Y-%m', date) = ? THEN amount ELSE 0 END) AS monthly_total,
               SUM(CASE WHEN strftime('%Y-%m', date) = ? THEN 1 ELSE 0 END) AS monthly_count
        FROM {table} WHERE user_id = ? AND deleted_at IS NULL
        GROUP BY category
        """,
        (month, month, user_id),
    ).fetchall()
    return [dict(r) for r in rows]


def _month_total(db, table: str, user_id: int, month: str) -> float:
    return float(db.execute(
        f"SELECT COALESCE(SUM(amount), 0) FROM {table} "
        "WHERE strftime('%Y-%m', date) = ? AND user_id = ? AND deleted_at IS NULL",
        (month, user_id),
    ).fetchone()[0])


def _ranking(rows: list[dict], key: str, total: float, line: str) -> str:
    """前 TOP_N 名 + 其余合计。total 是全部分类的总额,用来算占比和"其余"。"""
    items = sorted(((r["category"], r[key]) for r in rows if r[key] > 0),
                   key=lambda x: x[1], reverse=True)
    if not items:
        return ""
    out = ""
    for cat, amt in items[:TOP_N]:
        pct = f"，占 {amt / total * 100:.1f}%" if total > 0 else ""
        out += line.format(cat=cat, amt=amt) + pct + "\n"
    rest = items[TOP_N:]
    if rest:
        rest_sum = sum(a for _, a in rest)
        out += f"  …其余 {len(rest)} 个分类合计 ¥{rest_sum:.2f}\n"
    return out


def analyze_spend(user_id: int, params: dict[str, Any]) -> str:
    """财务分析报告。

    总额单独算、写在最前面,排行明确标成"前 N 名"——以前只给了前 5 个分类,
    模型就把这 5 个加起来当成本月总支出,分类一多就算少了。
    """
    db = get_db()
    month = params.get(PARAM_MONTH) or cur_month()
    prev_month = prev_month_of(month)

    spend_rows = _by_category(db, "records", user_id, month)
    income_rows = _by_category(db, "income", user_id, month)

    spend_total = sum(r["monthly_total"] for r in spend_rows)
    spend_count = sum(r["monthly_count"] for r in spend_rows)
    spend_cats = sum(1 for r in spend_rows if r["monthly_total"] > 0)
    income_total = sum(r["monthly_total"] for r in income_rows)
    overall_spend = sum(r["overall_total"] for r in spend_rows)
    overall_income = sum(r["overall_total"] for r in income_rows)

    reply = f"📊「{month}」财务分析报告：\n"

    # ── 总额:以这里为准 ──
    reply += f"\n🧾 **本月总支出 ¥{spend_total:.2f}**（{spend_count} 笔，{spend_cats} 个分类）\n"
    reply += f"🧾 **本月总收入 ¥{income_total:.2f}**\n"
    reply += f"🧾 本月结余 ¥{income_total - spend_total:.2f}\n"
    reply += f"（下面的排行只列前 {TOP_N} 名，本月总额以上面的数字为准，不要用排行相加。）\n"

    # ── 支出 ──
    reply += f"\n💸 本月支出排行（前 {TOP_N}）：\n"
    reply += (_ranking(spend_rows, "monthly_total", spend_total,
                       "👉 分类「{cat}」共支出 ¥{amt:.2f}") or "暂无支出记录。\n")
    reply += f"\n📌 历史累计支出排行（前 {TOP_N}，累计总支出 ¥{overall_spend:.2f}）：\n"
    reply += (_ranking(spend_rows, "overall_total", overall_spend,
                       "📌 分类「{cat}」累计支出 ¥{amt:.2f}") or "暂无历史支出数据。\n")

    # ── 收入 ──
    reply += f"\n💰 本月收入来源排行（前 {TOP_N}）：\n"
    reply += (_ranking(income_rows, "monthly_total", income_total,
                       "✅ 来源「{cat}」共收入 ¥{amt:.2f}") or "暂无收入记录。\n")
    reply += f"\n📈 历史累计收入排行（前 {TOP_N}，累计总收入 ¥{overall_income:.2f}）：\n"
    reply += (_ranking(income_rows, "overall_total", overall_income,
                       "📈 来源「{cat}」累计收入 ¥{amt:.2f}") or "暂无历史收入数据。\n")

    # ── 环比上月 ──
    prev_spend = _month_total(db, "records", user_id, prev_month)
    prev_income = _month_total(db, "income", user_id, prev_month)

    def _arrow(cur: float, prev: float) -> str:
        if prev == 0:
            return "（上月无数据）"
        pct = (cur - prev) / prev * 100
        arrow = "↑" if pct > 0 else "↓"
        return f"{arrow} {abs(pct):.1f}%（上月 ¥{prev:.2f}）"

    reply += f"\n📊 **环比上月（{prev_month}）**\n"
    reply += f"  支出：¥{spend_total:.2f} {_arrow(spend_total, prev_spend)}\n"
    reply += f"  收入：¥{income_total:.2f} {_arrow(income_total, prev_income)}\n"

    reply += "\n📌 建议：保持合理收支平衡，做好财务规划 👍"
    return reply
