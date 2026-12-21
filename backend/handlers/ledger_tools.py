"""记账相关的助手工具(聊天助手和 MCP 共用,见 tool_registry.py)。

查询类工具返回结构化数据(dict),由模型组织语言;写入类返回一句结果说明。
"""
from __future__ import annotations

from typing import Literal

from cache import invalidate_user
from constants import (
    CATEGORY_EXPENSE, CATEGORY_INCOME,
    PARAM_AMOUNT, PARAM_CATEGORY, PARAM_DATE, PARAM_NOTE,
)
from db import get_db, soft_delete
from tool_registry import current_user_id, tool

from ._common import cur_month, prev_month_of, today_str
from .income import add_income as _add_income
from .records import add_record as _add_record

_ROUND = 2


def _r(x) -> float:
    return round(float(x or 0), _ROUND)


def _range_filter(month: str, start_date: str, end_date: str) -> tuple[str, list]:
    sql, args = "", []
    if month:
        sql += " AND strftime('%Y-%m', date) = ?"; args.append(month)
    if start_date:
        sql += " AND date >= ?"; args.append(start_date)
    if end_date:
        sql += " AND date <= ?"; args.append(end_date)
    return sql, args


# ── 记一笔(App 里变成确认卡片)────────────────────────────────────

@tool(effect="propose", channels=("ledger",), card="expense")
def add_record(category: str, amount: float, note: str = "", date: str = "") -> str:
    """记一笔支出。在 App 里会先变成卡片让用户确认,确认后才入账。
    一句话里有几笔就调几次。

    参数:
      category: 支出分类;优先用用户已有的分类名,没有合适的再起新名字
      amount: 金额(元),正数
      note: 备注,比如商家、买了什么
      date: 日期 YYYY-MM-DD;用户说"昨天""上周五"要换算成具体日期;不填为今天
    """
    return _add_record(current_user_id(), {
        PARAM_CATEGORY: category, PARAM_AMOUNT: amount, PARAM_NOTE: note,
        PARAM_DATE: date or today_str()})


@tool(effect="propose", channels=("ledger",), card="income")
def add_income(category: str, amount: float, note: str = "", date: str = "") -> str:
    """记一笔收入。在 App 里会先变成卡片让用户确认,确认后才入账。

    参数:
      category: 收入来源分类,如 工资、奖金、理财收益
      amount: 金额(元),正数
      note: 备注
      date: 日期 YYYY-MM-DD,不填为今天
    """
    return _add_income(current_user_id(), {
        PARAM_CATEGORY: category, PARAM_AMOUNT: amount, PARAM_NOTE: note,
        PARAM_DATE: date or today_str()})


# ── 查询 ────────────────────────────────────────────────────────

@tool(effect="read", channels=("ledger",))
def query_records(category: str = "", month: str = "", start_date: str = "",
                  end_date: str = "", keyword: str = "", limit: int = 20) -> dict:
    """查询支出明细(含记录 ID,删除前先用它找到要删的那条)。条件都可选。

    参数:
      category: 支出分类
      month: 月份 YYYY-MM
      start_date: 开始日期 YYYY-MM-DD
      end_date: 结束日期 YYYY-MM-DD
      keyword: 在备注和分类里模糊匹配,如 麦当劳、滴滴
      limit: 最多返回条数,默认 20,最多 50
    """
    uid = current_user_id()
    q = "SELECT id, date, category, amount, note FROM records WHERE user_id = ? AND deleted_at IS NULL"
    args: list = [uid]
    if category:
        q += " AND category = ?"; args.append(category)
    rng, rargs = _range_filter(month, start_date, end_date)
    q += rng; args += rargs
    if keyword:
        q += " AND (note LIKE ? OR category LIKE ?)"; args += [f"%{keyword}%"] * 2
    count, total = get_db().execute(
        q.replace("SELECT id, date, category, amount, note", "SELECT COUNT(*), SUM(amount)"),
        args).fetchone()
    rows = get_db().execute(q + " ORDER BY date DESC, id DESC LIMIT ?",
                            args + [max(1, min(int(limit), 50))]).fetchall()
    return {"matched_count": count, "matched_total": _r(total),
            "records": [dict(r) for r in rows],
            "note": "matched_count / matched_total 是全部匹配记录的笔数和总额;records 只列最近的一部分"}


@tool(effect="read", channels=("ledger",))
def search_transactions(keyword: str, limit: int = 20) -> dict:
    """在支出和收入里按关键词搜(备注或分类模糊匹配),适合"那顿火锅多少钱"这类回忆。

    参数:
      keyword: 关键词
      limit: 最多返回条数,默认 20,最多 50
    """
    uid = current_user_id()
    kw = f"%{keyword.strip()}%"
    rows = get_db().execute(
        "SELECT id, date, category, amount, note, 'expense' AS kind FROM records "
        "WHERE user_id = ? AND deleted_at IS NULL AND (note LIKE ? OR category LIKE ?) "
        "UNION ALL "
        "SELECT id, date, category, amount, note, 'income' AS kind FROM income "
        "WHERE user_id = ? AND deleted_at IS NULL AND (note LIKE ? OR category LIKE ?) "
        "ORDER BY date DESC LIMIT ?",
        (uid, kw, kw, uid, kw, kw, max(1, min(int(limit), 50))),
    ).fetchall()
    rows = [dict(r) for r in rows]
    return {"count": len(rows),
            "expense_total": _r(sum(r["amount"] for r in rows if r["kind"] == "expense")),
            "income_total": _r(sum(r["amount"] for r in rows if r["kind"] == "income")),
            "records": rows}


@tool(effect="read")
def query_ledger_sql(sql: str, max_rows: int = 50) -> dict:
    """用只读 SQL 灵活查询账本:按月/分类/关键词聚合、跨表统计都可以,一次出结果。
    其它工具答不了的统计问题用它。

    只能 SELECT,且只能查以下视图(已按当前用户过滤、剔除已删除行):
      my_records(id, date, category, amount, note, anomaly_flag)   -- 支出
      my_income(id, date, category, amount, note)                  -- 收入
      my_budgets(id, category, amount, month)                      -- 月预算,month 形如 '2026-07'
      my_categories(id, name, type)                                -- type: '支出'/'收入'
      my_assets(id, name, type, symbol, holdings, cost_basis, current_value, currency, notes, created_at, updated_at)
      my_goals(id, name, target_amount, current_progress, deadline, priority, note)
      my_asset_transactions(id, asset_id, kind, quantity, price, fee, date, note)
      my_recurring_rules(id, kind, category, amount, day_of_month, note, active, last_run_date)
      my_asset_value_history(id, asset_id, value, recorded_at)
    date 都是 'YYYY-MM-DD' 文本,可用 strftime('%Y-%m', date) 按月聚合。
    例:近半年每月餐饮支出
      SELECT strftime('%Y-%m', date) AS 月, SUM(amount) FROM my_records
      WHERE category='餐饮' AND date >= date('now','-6 months') GROUP BY 月 ORDER BY 月

    参数:
      sql: 只读 SELECT 语句
      max_rows: 最多返回行数,默认 50,最多 200
    """
    from services.sql_sandbox import SandboxError, run_readonly_query
    try:
        columns, rows, truncated = run_readonly_query(
            current_user_id(), sql, max_rows=max(1, min(int(max_rows), 200)))
    except SandboxError as e:
        return {"error": str(e)}
    return {"columns": columns, "rows": [list(r) for r in rows], "truncated": truncated}


@tool(effect="read", channels=())
def category_sum(category: str = "", month: str = "", start_date: str = "",
                 end_date: str = "") -> dict:
    """统计支出总额,可按分类、月份、日期范围筛选,都可选。

    参数:
      category: 支出分类
      month: 月份 YYYY-MM
      start_date: 开始日期 YYYY-MM-DD
      end_date: 结束日期 YYYY-MM-DD
    """
    q = "SELECT COUNT(*), SUM(amount) FROM records WHERE user_id = ? AND deleted_at IS NULL"
    args: list = [current_user_id()]
    if category:
        q += " AND category = ?"; args.append(category)
    rng, rargs = _range_filter(month, start_date, end_date)
    count, total = get_db().execute(q + rng, args + rargs).fetchone()
    return {"category": category or "全部", "month": month, "start_date": start_date,
            "end_date": end_date, "count": count, "total": _r(total)}


@tool(effect="read", channels=())
def query_income(source: str = "", month: str = "", show_all: bool = False) -> dict:
    """查询收入。

    参数:
      source: 收入来源分类
      month: 月份 YYYY-MM
      show_all: 为 true 时返回最近 20 条明细(含 ID)
    """
    q = "FROM income WHERE user_id = ? AND deleted_at IS NULL"
    args: list = [current_user_id()]
    if source:
        q += " AND category = ?"; args.append(source)
    if month:
        q += " AND strftime('%Y-%m', date) = ?"; args.append(month)
    count, total = get_db().execute(f"SELECT COUNT(*), SUM(amount) {q}", args).fetchone()
    out: dict = {"source": source or "全部", "month": month, "count": count, "total": _r(total)}
    if show_all:
        out["records"] = [dict(r) for r in get_db().execute(
            f"SELECT id, date, category, amount, note {q} ORDER BY date DESC LIMIT 20", args)]
    return out


@tool(effect="read", channels=("ledger",))
def list_categories() -> dict:
    """列出用户已有的支出分类和收入分类。"""
    rows = get_db().execute(
        "SELECT name, type FROM categories WHERE user_id = ? ORDER BY type, name",
        (current_user_id(),)).fetchall()
    return {"expense": [r["name"] for r in rows if r["type"] == CATEGORY_EXPENSE],
            "income": [r["name"] for r in rows if r["type"] == CATEGORY_INCOME]}


# ── 分析 / 预算 ──────────────────────────────────────────────────

TOP_N = 5


def _by_category(table: str, uid: int, month: str) -> list[dict]:
    """每个分类的本月合计、本月笔数、历史累计;不限条数(总额要把所有分类算上)。"""
    return [dict(r) for r in get_db().execute(
        f"""SELECT category,
                   SUM(amount) AS overall_total,
                   SUM(CASE WHEN strftime('%Y-%m', date) = ? THEN amount ELSE 0 END) AS month_total,
                   SUM(CASE WHEN strftime('%Y-%m', date) = ? THEN 1 ELSE 0 END) AS month_count
            FROM {table} WHERE user_id = ? AND deleted_at IS NULL GROUP BY category""",
        (month, month, uid)).fetchall()]


def _month_total(table: str, uid: int, month: str) -> float:
    return float(get_db().execute(
        f"SELECT COALESCE(SUM(amount), 0) FROM {table} "
        "WHERE strftime('%Y-%m', date) = ? AND user_id = ? AND deleted_at IS NULL",
        (month, uid)).fetchone()[0])


def _ranking(rows: list[dict], key: str, total: float) -> dict:
    items = sorted(((r["category"], r[key]) for r in rows if r[key] > 0),
                   key=lambda x: x[1], reverse=True)
    top = [{"category": c, "amount": _r(a), "share_pct": _r(a / total * 100) if total else 0.0}
           for c, a in items[:TOP_N]]
    rest = items[TOP_N:]
    return {"top": top, "others_count": len(rest), "others_total": _r(sum(a for _, a in rest))}


@tool(effect="read")
def analyze_spend(month: str = "") -> dict:
    """某个月的收支全貌:总支出、总收入、结余、分类排行(前 5 + 其余合计)、
    历史累计排行、和上月对比。做"本月分析"、写消费点评时先调它。

    参数:
      month: 月份 YYYY-MM,不填为本月
    """
    uid = current_user_id()
    month = month or cur_month()
    prev = prev_month_of(month)
    spend_rows = _by_category("records", uid, month)
    income_rows = _by_category("income", uid, month)
    spend_total = sum(r["month_total"] for r in spend_rows)
    income_total = sum(r["month_total"] for r in income_rows)
    overall_spend = sum(r["overall_total"] for r in spend_rows)
    overall_income = sum(r["overall_total"] for r in income_rows)
    prev_spend = _month_total("records", uid, prev)
    prev_income = _month_total("income", uid, prev)

    def change(cur, before):
        return None if not before else _r((cur - before) / before * 100)

    return {
        "month": month,
        "spend_total": _r(spend_total),
        "spend_count": sum(r["month_count"] for r in spend_rows),
        "income_total": _r(income_total),
        "balance": _r(income_total - spend_total),
        "spend_ranking": _ranking(spend_rows, "month_total", spend_total),
        "income_ranking": _ranking(income_rows, "month_total", income_total),
        "all_time": {
            "spend_total": _r(overall_spend), "income_total": _r(overall_income),
            "spend_ranking": _ranking(spend_rows, "overall_total", overall_spend),
        },
        "previous_month": {"month": prev, "spend_total": _r(prev_spend),
                           "income_total": _r(prev_income),
                           "spend_change_pct": change(spend_total, prev_spend),
                           "income_change_pct": change(income_total, prev_income)},
        "note": "总额以 spend_total / income_total 为准;排行只列前 5,其余在 others_*。"
                "all_time 是全部历史,不要和本月混在一起说。",
    }


@tool(effect="read", channels=("ledger",))
def budget_remain(month: str = "", category: str = "") -> dict:
    """查预算执行情况:每个有预算的支出分类的预算、已花、剩余、使用率。

    参数:
      month: 月份 YYYY-MM,不填为本月
      category: 只看这一个分类,不填看全部
    """
    uid = current_user_id()
    month = month or cur_month()
    budgets = {r["category"]: float(r["amount"]) for r in get_db().execute(
        "SELECT b.category, b.amount FROM budgets b "
        "JOIN categories c ON b.category = c.name AND c.user_id = b.user_id "
        "WHERE b.month = ? AND b.user_id = ? AND c.type = ?",
        (month, uid, CATEGORY_EXPENSE)).fetchall()}
    spent = {r["category"]: float(r["total"]) for r in get_db().execute(
        "SELECT category, SUM(amount) AS total FROM records "
        "WHERE strftime('%Y-%m', date) = ? AND user_id = ? AND deleted_at IS NULL "
        "GROUP BY category", (month, uid)).fetchall()}
    if category:
        if category not in budgets:
            return {"month": month, "error": f"「{category}」在 {month} 没有设置预算"}
        budgets = {category: budgets[category]}
    items = [{"category": c, "budget": _r(b), "spent": _r(spent.get(c, 0)),
              "remaining": _r(b - spent.get(c, 0)),
              "used_pct": _r(spent.get(c, 0) / b * 100) if b else None}
             for c, b in budgets.items()]
    return {"month": month, "budgets": items,
            "budget_total": _r(sum(budgets.values())),
            "spent_in_budgeted_categories": _r(sum(spent.get(c, 0) for c in budgets)),
            "month_spend_total": _r(sum(spent.values()))}


@tool(effect="read", channels=("ledger",))
def budget_history(months: int = 3) -> dict:
    """给"推荐预算""存钱建议"用的数据:最近几个完整月每个支出分类的花费、月均,
    当前已设的预算,以及月均收入。只读,不会改预算;推荐好以后用户同意了
    再用 set_budget 逐项设置。

    参数:
      months: 往前看几个完整月,默认 3,最多 12
    """
    uid = current_user_id()
    months = max(1, min(int(months), 12))
    cur = cur_month()
    window, m = [], cur
    for _ in range(months):
        m = prev_month_of(m)
        window.append(m)
    window.reverse()
    rows = get_db().execute(
        f"SELECT category, strftime('%Y-%m', date) AS m, SUM(amount) AS total FROM records "
        f"WHERE user_id = ? AND deleted_at IS NULL AND strftime('%Y-%m', date) IN "
        f"({','.join('?' * len(window))}) GROUP BY category, m", [uid, *window]).fetchall()
    per_cat: dict[str, dict[str, float]] = {}
    for r in rows:
        per_cat.setdefault(r["category"], {})[r["m"]] = float(r["total"])
    current = {r["category"]: float(r["amount"]) for r in get_db().execute(
        "SELECT category, amount FROM budgets WHERE user_id = ? AND month = ?", (uid, cur))}
    income = float(get_db().execute(
        f"SELECT COALESCE(SUM(amount), 0) FROM income WHERE user_id = ? AND deleted_at IS NULL "
        f"AND strftime('%Y-%m', date) IN ({','.join('?' * len(window))})",
        [uid, *window]).fetchone()[0])
    cats = sorted(per_cat, key=lambda c: -sum(per_cat[c].values()))
    return {
        "months": window,
        "categories": [{"category": c,
                        "by_month": {m: _r(per_cat[c].get(m, 0)) for m in window},
                        "monthly_avg": _r(sum(per_cat[c].values()) / len(window)),
                        "current_budget": current.get(c)} for c in cats],
        "monthly_spend_avg": _r(sum(sum(v.values()) for v in per_cat.values()) / len(window)),
        "monthly_income_avg": _r(income / len(window)),
        "current_month": cur,
    }


@tool(effect="write", channels=("ledger",))
def set_budget(category: str, amount: float, month: str = "") -> str:
    """设置(或覆盖)某个支出分类某个月的预算。会改数据,先和用户确认。

    参数:
      category: 支出分类
      amount: 预算金额(元)
      month: 月份 YYYY-MM,不填为本月
    """
    uid = current_user_id()
    month = month or cur_month()
    db = get_db()
    row = db.execute("SELECT type FROM categories WHERE name = ? AND user_id = ?",
                     (category, uid)).fetchone()
    if row and row["type"] != CATEGORY_EXPENSE:
        return f"⚠️ 「{category}」是收入分类，不能设预算。"
    if not row:
        db.execute("INSERT INTO categories (user_id, name, type) VALUES (?, ?, ?)",
                   (uid, category, CATEGORY_EXPENSE))
    db.execute("INSERT OR REPLACE INTO budgets (user_id, category, amount, cycle, month) "
               "VALUES (?, ?, ?, '月', ?)", (uid, category, float(amount), month))
    db.commit()
    invalidate_user(uid)
    return f"✅ 已设置 {month}「{category}」预算 ¥{float(amount):.2f}"


@tool(effect="write", channels=("ledger",))
def delete_budget(category: str, month: str = "") -> str:
    """删除某个分类某个月的预算。会改数据,先和用户确认。

    参数:
      category: 支出分类
      month: 月份 YYYY-MM,不填为本月
    """
    uid = current_user_id()
    month = month or cur_month()
    res = get_db().execute("DELETE FROM budgets WHERE user_id = ? AND category = ? AND month = ?",
                           (uid, category, month))
    get_db().commit()
    invalidate_user(uid)
    if not res.rowcount:
        return f"⚠️ 没找到「{category}」{month} 的预算"
    return f"✅ 已删除「{category}」{month} 的预算"


@tool(effect="write", channels=("ledger",))
def add_category(name: str, type: Literal["支出", "收入"] = "支出") -> str:
    """新建一个分类。会改数据,先和用户确认。

    参数:
      name: 分类名
      type: 支出 或 收入
    """
    uid = current_user_id()
    row = get_db().execute("SELECT type FROM categories WHERE name = ? AND user_id = ?",
                           (name.strip(), uid)).fetchone()
    if row:
        return f"⚠️ 分类「{name}」已存在（{row['type']}）"
    get_db().execute("INSERT INTO categories (user_id, name, type) VALUES (?, ?, ?)",
                     (uid, name.strip(), type))
    get_db().commit()
    return f"✅ 已新建{type}分类「{name}」"


# ── 删除记录 ────────────────────────────────────────────────────

def _soft_delete_row(table: str, row_id: int, label: str) -> str:
    uid = current_user_id()
    row = get_db().execute(
        f"SELECT id, date, category, amount, note FROM {table} "
        "WHERE id = ? AND user_id = ? AND deleted_at IS NULL", (int(row_id), uid)).fetchone()
    if not row:
        return f"❌ 没找到 ID:{row_id} 的{label}记录"
    soft_delete(table, user_id=uid, row_id=int(row_id))
    invalidate_user(uid)
    return (f"✅ 已删除{label} ID:{row_id}：{row['date']}「{row['category']}」"
            f"¥{row['amount']}（{row['note'] or '无备注'}），可在账本页撤销")


@tool(effect="write", channels=("ledger",))
def delete_record(record_id: int) -> str:
    """删除一条支出(可在账本页撤销)。先用 query_records 找到 ID,并跟用户确认是哪一条。

    参数:
      record_id: 支出记录 ID
    """
    return _soft_delete_row("records", record_id, "支出")


@tool(effect="write", channels=("ledger",))
def delete_income(income_id: int) -> str:
    """删除一条收入(可在账本页撤销)。先用 search_transactions 或 query_ledger_sql 找到 ID,
    并跟用户确认是哪一条。

    参数:
      income_id: 收入记录 ID
    """
    return _soft_delete_row("income", income_id, "收入")


# ── 定期账单 ────────────────────────────────────────────────────

@tool(effect="read", channels=("ledger",))
def list_recurring_rules() -> dict:
    """列出定期账单规则(房租、工资、订阅等每月自动记的账)。"""
    rows = get_db().execute(
        "SELECT id, kind, category, amount, day_of_month, note, active, last_run_date "
        "FROM recurring_rules WHERE user_id = ? ORDER BY active DESC, day_of_month ASC",
        (current_user_id(),)).fetchall()
    return {"rules": [dict(r) for r in rows]}


@tool(effect="write", channels=("ledger",))
def add_recurring_rule(kind: Literal["expense", "income"], category: str, amount: float,
                       day_of_month: int, note: str = "") -> str:
    """新建定期账单规则:每月固定日子自动记一笔。会改数据,先和用户确认。

    参数:
      kind: expense 支出 / income 收入
      category: 分类
      amount: 金额(元)
      day_of_month: 每月几号,1-31;当月没有这天时记在月底
      note: 备注
    """
    if amount <= 0:
        return "⚠️ 金额必须大于 0"
    if not 1 <= day_of_month <= 31:
        return "⚠️ 日期必须在 1-31 之间"
    cur = get_db().execute(
        "INSERT INTO recurring_rules (user_id, kind, category, amount, day_of_month, note, "
        "active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 1, datetime('now'), datetime('now'))",
        (current_user_id(), kind, category, amount, day_of_month, note or None))
    get_db().commit()
    return f"✅ 已新建规则 ID:{cur.lastrowid}：每月 {day_of_month} 日{('收入' if kind == 'income' else '支出')}「{category}」¥{amount:.2f}"


@tool(effect="write", channels=("ledger",))
def delete_recurring_rule(rule_id: int) -> str:
    """删除一条定期账单规则(已经记下的历史账不受影响)。会改数据,先和用户确认。

    参数:
      rule_id: 规则 ID
    """
    res = get_db().execute("DELETE FROM recurring_rules WHERE id = ? AND user_id = ?",
                           (int(rule_id), current_user_id()))
    get_db().commit()
    return f"✅ 已删除规则 ID:{rule_id}" if res.rowcount else f"❌ 没找到 ID:{rule_id} 的规则"


@tool(effect="write", channels=())
def run_recurring_now() -> str:
    """立即把当月已到日、还没记过的定期账单记上。"""
    from services.recurring import run_due
    result = run_due()
    msg = f"📅 已展开 {result['executed']} 条规则（{result['as_of']}）"
    errors = result.get("errors") or []
    if errors:
        msg += f"\n⚠️ {len(errors)} 条失败：" + "; ".join(
            f"ID:{e['rule_id']} {e['reason']}" for e in errors[:3])
    return msg
