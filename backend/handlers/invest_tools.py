"""投资相关的助手工具(聊天助手和 MCP 共用,见 tool_registry.py)。"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from cache import invalidate_user
from db import get_db
from tool_registry import current_user_id, tool

from .investment import invest_add_asset as _add_asset
from .investment import invest_add_goal as _add_goal

_ASSET_COLS = ("id, name, type, symbol, holdings, cost_basis, current_value, currency, notes")


def _r(x) -> float:
    return round(float(x or 0), 2)


def _assets(uid: int) -> list[dict]:
    return [dict(r) for r in get_db().execute(
        f"SELECT {_ASSET_COLS} FROM assets WHERE user_id = ? AND deleted_at IS NULL "
        "ORDER BY current_value DESC", (uid,)).fetchall()]


# ── 新增(App 里变成确认卡片)─────────────────────────────────────

@tool(effect="propose", card="asset")
def add_asset(name: str, type: str, current_value: float = 0, cost_basis: float = 0,
              holdings: float = 0, symbol: str = "", notes: str = "") -> str:
    """登记一项投资资产。在 App 里会先变成卡片让用户确认。
    type 必须是用户已经建好的资产类型名,不确定时先调 list_asset_types。

    参数:
      name: 资产名称,如 沪深300ETF、招行定存
      type: 用户已建的资产类型名
      current_value: 当前市值(元);股票/基金有代码和持仓时可不填,会自动取行情
      cost_basis: 持仓总成本(元)
      holdings: 持仓数量(份/股)
      symbol: 证券代码,如 sh510300;非证券留空
      notes: 备注
    """
    return _add_asset(current_user_id(), {
        "名称": name, "类型": type, "代码": symbol, "数量": holdings,
        "成本": cost_basis, "现值": current_value, "备注": notes})


@tool(effect="propose", card="goal")
def add_goal(name: str, target_amount: float, deadline: str = "",
             current_progress: float = 0, priority: int = 3, note: str = "") -> str:
    """新建理财目标(买房首付、教育金、旅行基金……)。在 App 里会先变成卡片让用户确认。

    参数:
      name: 目标名称
      target_amount: 目标金额(元)
      deadline: 截止日期 YYYY-MM-DD,可不填
      current_progress: 已经攒了多少(元)
      priority: 优先级 1(最高)-5(最低),默认 3
      note: 备注
    """
    return _add_goal(current_user_id(), {
        "名称": name, "目标金额": target_amount, "截止日期": deadline,
        "已完成": current_progress, "优先级": priority, "备注": note})


# ── 查询 ────────────────────────────────────────────────────────

@tool(effect="read")
def portfolio_summary() -> dict:
    """投资组合全貌:总市值、总成本、累计盈亏、类型分布、每笔持仓(含盈亏和权重)、
    风险等级。诊断持仓、给配置建议之前先调它。"""
    from services.portfolio import build_holding_details, compute_allocation, compute_return
    uid = current_user_id()
    assets = _assets(uid)
    if not assets:
        return {"has_assets": False, "note": "还没有录入资产"}
    alloc = compute_allocation(assets)
    ret = compute_return(assets)
    risk = get_db().execute("SELECT level FROM risk_profiles WHERE user_id = ?",
                            (uid,)).fetchone()
    return {
        "has_assets": True,
        "total_value": ret["total_value"],
        "total_cost": ret["total_cost"],
        "total_pnl": ret["pnl"],
        "return_pct": ret["return_pct"],
        "by_type": alloc["by_type"],
        "holdings": build_holding_details(assets),
        "risk_level": risk["level"] if risk else None,
    }


@tool(effect="read", channels=("invest",))
def query_assets(type: str = "", symbol: str = "", limit: int = 50) -> dict:
    """查询资产明细(含资产 ID),可按类型、代码筛选。改、卖、删资产前先用它拿 ID。

    参数:
      type: 资产类型名
      symbol: 证券代码,模糊匹配
      limit: 最多返回条数,默认 50
    """
    q = f"SELECT {_ASSET_COLS} FROM assets WHERE user_id = ? AND deleted_at IS NULL"
    args: list = [current_user_id()]
    if type:
        q += " AND type = ?"; args.append(type)
    if symbol:
        q += " AND symbol LIKE ?"; args.append(f"%{symbol}%")
    rows = [dict(r) for r in get_db().execute(
        q + " ORDER BY current_value DESC LIMIT ?", args + [max(1, int(limit))]).fetchall()]
    for r in rows:
        cost, value = float(r["cost_basis"] or 0), float(r["current_value"] or 0)
        r["pnl"] = _r(value - cost)
        r["pnl_pct"] = _r((value - cost) / cost * 100) if cost > 0 else None
    return {"count": len(rows), "assets": rows,
            "total_value": _r(sum(float(r["current_value"] or 0) for r in rows)),
            "total_cost": _r(sum(float(r["cost_basis"] or 0) for r in rows))}


@tool(effect="read")
def query_goals() -> dict:
    """查询理财目标(含进度和缺口)。"""
    rows = get_db().execute(
        "SELECT id, name, target_amount, current_progress, deadline, priority, "
        "COALESCE(note, '') AS note FROM financial_goals "
        "WHERE user_id = ? AND deleted_at IS NULL ORDER BY priority ASC, deadline ASC",
        (current_user_id(),)).fetchall()
    goals = []
    for r in rows:
        g = dict(r)
        target, done = float(g["target_amount"] or 0), float(g["current_progress"] or 0)
        g["progress_pct"] = _r(done / target * 100) if target > 0 else 0.0
        g["gap"] = _r(max(0.0, target - done))
        goals.append(g)
    return {"goals": goals}


@tool(effect="read", channels=("invest",))
def query_asset_transactions(asset_id: int = 0, limit: int = 20) -> dict:
    """查询资产交易流水(买入/卖出……)。

    参数:
      asset_id: 只看这项资产;0 表示所有资产
      limit: 最多返回条数,默认 20
    """
    q = ("SELECT t.id, t.asset_id, a.name AS asset_name, t.kind, t.quantity, t.price, "
         "t.fee, t.date, COALESCE(t.note, '') AS note FROM asset_transactions t "
         "JOIN assets a ON t.asset_id = a.id WHERE t.user_id = ?")
    args: list = [current_user_id()]
    if asset_id and int(asset_id) > 0:
        q += " AND t.asset_id = ?"; args.append(int(asset_id))
    rows = get_db().execute(q + " ORDER BY t.date DESC, t.id DESC LIMIT ?",
                            args + [max(1, int(limit))]).fetchall()
    return {"transactions": [dict(r) for r in rows]}


@tool(effect="read", channels=("invest",))
def list_asset_types() -> dict:
    """列出用户建好的资产类型(登记资产时 type 只能用这些)。"""
    rows = get_db().execute(
        "SELECT name, shape, quote_source FROM asset_types WHERE user_id = ? ORDER BY id",
        (current_user_id(),)).fetchall()
    return {"asset_types": [dict(r) for r in rows],
            "shapes": {"security_auto": "股票/基金,按代码自动取行情",
                       "security_manual": "证券,手动更新市值", "lump": "整笔资产(房、车、定存)",
                       "cash": "现金/活期"}}


@tool(effect="read", channels=("invest",))
def asset_value_history(asset_id: int, days: int = 30) -> dict:
    """某项资产最近 N 天的市值快照(每天最多一条)。

    参数:
      asset_id: 资产 ID
      days: 天数,1-365,默认 30
    """
    uid = current_user_id()
    days = max(1, min(int(days), 365))
    owns = get_db().execute("SELECT name FROM assets WHERE id = ? AND user_id = ?",
                            (int(asset_id), uid)).fetchone()
    if not owns:
        return {"error": f"没找到 ID:{asset_id} 的资产"}
    rows = get_db().execute(
        "SELECT value, recorded_at FROM asset_value_history WHERE asset_id = ? AND user_id = ? "
        "AND recorded_at >= date('now', ?) ORDER BY recorded_at ASC",
        (int(asset_id), uid, f"-{days} days")).fetchall()
    return {"asset": owns["name"], "days": days,
            "points": [{"date": r["recorded_at"][:10], "value": _r(r["value"])} for r in rows]}


@tool(effect="read", channels=("invest",))
def quote_symbol(symbol: str, asset_type: Literal["stock", "fund"] = "stock") -> dict:
    """按代码查一次最新行情(不保存)。

    参数:
      symbol: 证券代码,如 sh600519、510300
      asset_type: stock 股票 / fund 基金
    """
    from services.quotes import fetch_quote
    q = fetch_quote(symbol, asset_type)
    if q is None:
        return {"error": f"没取到 {symbol} 的行情(代码不对或数据源异常)"}
    return {"symbol": symbol, "name": q.name or symbol, "price": q.price}


@tool(effect="read", channels=("invest",))
def rebalance_suggest(force: bool = False) -> dict:
    """按当前持仓和风险等级给出各资产类型的目标占比和偏离(结果会缓存)。

    参数:
      force: 为 true 时忽略缓存重新生成
    """
    from services.portfolio import compute_allocation
    from services.rebalance import suggest_rebalance
    uid = current_user_id()
    assets = _assets(uid)
    if not assets:
        return {"error": "还没有资产,无法给再平衡建议"}
    db = get_db()
    risk = db.execute("SELECT level FROM risk_profiles WHERE user_id = ?", (uid,)).fetchone()
    types = [dict(r) for r in db.execute(
        "SELECT name, shape, quote_source FROM asset_types WHERE user_id = ?", (uid,))]
    return suggest_rebalance(db, uid, compute_allocation(assets),
                             risk["level"] if risk else None, types, force=bool(force))


# ── 修改(会改数据,聊天助手要先和用户确认)───────────────────────────

@tool(effect="write", channels=("invest",))
def update_asset_value(name: str, current_value: float) -> str:
    """更新某项资产的当前市值。

    参数:
      name: 资产名称
      current_value: 新市值(元)
    """
    uid = current_user_id()
    res = get_db().execute(
        "UPDATE assets SET current_value = ?, updated_at = ? WHERE user_id = ? AND name = ? "
        "AND deleted_at IS NULL",
        (float(current_value), datetime.now().isoformat(timespec="seconds"), uid, name.strip()))
    get_db().commit()
    invalidate_user(uid)
    if not res.rowcount:
        return f"⚠️ 没找到名为「{name}」的资产"
    return f"✅ 已把「{name}」市值更新为 ¥{float(current_value):.2f}"


@tool(effect="write", channels=("invest",))
def update_asset(asset_id: int, name: str = "", current_value: float = -1,
                 holdings: float = -1, cost_basis: float = -1, symbol: str = "",
                 notes: str = "") -> str:
    """按 ID 修改资产字段;没给的字段不变(数值字段传 -1 表示不变)。

    参数:
      asset_id: 资产 ID
      name: 新名称
      current_value: 新市值
      holdings: 新持仓数量
      cost_basis: 新总成本
      symbol: 新代码
      notes: 新备注
    """
    uid = current_user_id()
    if not get_db().execute("SELECT 1 FROM assets WHERE id = ? AND user_id = ?",
                            (int(asset_id), uid)).fetchone():
        return f"❌ 没找到 ID:{asset_id} 的资产"
    updates = {k: v for k, v in (("name", name), ("symbol", symbol), ("notes", notes)) if v}
    updates.update({k: float(v) for k, v in (("current_value", current_value),
                                             ("holdings", holdings),
                                             ("cost_basis", cost_basis)) if float(v) >= 0})
    if not updates:
        return "⚠️ 没有要改的字段"
    sets = ", ".join(f"{k} = ?" for k in updates) + ", updated_at = ?"
    get_db().execute(f"UPDATE assets SET {sets} WHERE id = ? AND user_id = ?",
                     [*updates.values(), datetime.now().isoformat(timespec="seconds"),
                      int(asset_id), uid])
    get_db().commit()
    invalidate_user(uid)
    return f"✅ 已更新资产 ID:{asset_id}（{'、'.join(updates)}）"


@tool(effect="write", channels=("invest",))
def delete_asset(asset_id: int) -> str:
    """删除一项资产及其交易流水(不能撤销,不结算盈亏;要结算请用 sell_asset 或 archive_asset)。

    参数:
      asset_id: 资产 ID
    """
    uid = current_user_id()
    row = get_db().execute("SELECT name FROM assets WHERE id = ? AND user_id = ?",
                           (int(asset_id), uid)).fetchone()
    if not row:
        return f"❌ 没找到 ID:{asset_id} 的资产"
    get_db().execute("DELETE FROM asset_transactions WHERE asset_id = ? AND user_id = ?",
                     (int(asset_id), uid))
    get_db().execute("DELETE FROM assets WHERE id = ? AND user_id = ?", (int(asset_id), uid))
    get_db().commit()
    invalidate_user(uid)
    return f"✅ 已删除资产「{row['name']}」(ID:{asset_id})"


def _pnl_text(pnl: float) -> str:
    return f"+¥{pnl:.2f}" if pnl > 0 else (f"-¥{abs(pnl):.2f}" if pnl < 0 else "¥0.00")


_LEDGER_TEXT = {"income": "已计入收入「投资盈利」", "expense": "已计入支出「投资亏损」",
                "none": "盈亏接近 0，未记账"}


@tool(effect="write", channels=("invest",))
def sell_asset(asset_id: int, price: float, quantity: float = 0, fee: float = 0,
               date: str = "", note: str = "") -> str:
    """卖出资产并把盈亏记进账本(盈利记收入「投资盈利」,亏损记支出「投资亏损」)。
    全部卖出后资产会被删除;部分卖出按比例减持仓和成本。

    参数:
      asset_id: 资产 ID
      price: 卖出单价
      quantity: 卖出数量;0 表示全部卖出
      fee: 手续费
      date: 日期 YYYY-MM-DD,不填为今天
      note: 备注
    """
    from services.asset_settle import SettleError
    from services.asset_settle import sell_asset as _sell
    uid = current_user_id()
    try:
        r = _sell(get_db(), uid, int(asset_id), price=float(price),
                  quantity=float(quantity) if quantity and float(quantity) > 0 else None,
                  fee=float(fee or 0), date=date or None, note=note)
    except SettleError as e:
        return f"⚠️ 卖出失败：{e}"
    invalidate_user(uid)
    rest = "资产已清仓删除" if r["remaining_holdings"] == 0 else f"剩余持仓 {r['remaining_holdings']}"
    return (f"✅ 已卖出「{r['asset_name']}」{r['sold_qty']} 份 @ ¥{r['price']:.4f}，"
            f"回款 ¥{r['proceeds']:.2f}，成本 ¥{r['cost']:.2f}，盈亏 {_pnl_text(r['pnl'])}；"
            f"{_LEDGER_TEXT.get(r['ledger'], '')}；{rest}")


@tool(effect="write", channels=("invest",))
def archive_asset(asset_id: int, date: str = "", note: str = "") -> str:
    """归档资产:按当前市值一次性结算盈亏记进账本,然后删除资产。
    适合不再追踪的资产、现金类或一次性资产平账。

    参数:
      asset_id: 资产 ID
      date: 日期 YYYY-MM-DD,不填为今天
      note: 备注
    """
    from services.asset_settle import SettleError
    from services.asset_settle import archive_asset as _archive
    uid = current_user_id()
    try:
        r = _archive(get_db(), uid, int(asset_id), date=date or None, note=note)
    except SettleError as e:
        return f"⚠️ 归档失败：{e}"
    invalidate_user(uid)
    return (f"📦 已归档「{r['asset_name']}」，出场 ¥{r['proceeds']:.2f}，成本 ¥{r['cost']:.2f}，"
            f"盈亏 {_pnl_text(r['pnl'])}；{_LEDGER_TEXT.get(r['ledger'], '')}")


@tool(effect="write", channels=("invest",))
def refresh_portfolio_prices() -> str:
    """强制刷新股票/基金最新行情并更新市值(忽略 10 分钟缓存)。"""
    from services.quotes import refresh_user_assets
    uid = current_user_id()
    stats = refresh_user_assets(get_db(), uid, force=True)
    invalidate_user(uid)
    if stats["updated"] == 0:
        return "ℹ️ 没有可刷新的资产（没有股票/基金，或缺少代码/持仓）"
    msg = f"🔄 已刷新 {stats['updated']} 项股票/基金行情"
    return msg + (f"（其中 {stats['stale']} 项用的是旧缓存）" if stats["stale"] else "")


@tool(effect="write", channels=("invest",))
def add_asset_type(name: str, shape: Literal["security_auto", "security_manual", "lump", "cash"],
                   quote_source: str = "") -> str:
    """新建资产类型。

    参数:
      name: 类型名,如 A股、基金、定存
      shape: security_auto(按代码自动取行情) / security_manual / lump(整笔) / cash
      quote_source: shape 为 security_auto 时必填 stock 或 fund
    """
    qs = (quote_source or "").strip() or None
    if shape == "security_auto":
        if qs not in ("stock", "fund"):
            return "⚠️ security_auto 必须指定 quote_source=stock 或 fund"
    else:
        qs = None
    try:
        get_db().execute(
            "INSERT INTO asset_types (user_id, name, shape, quote_source, created_at) "
            "VALUES (?, ?, ?, ?, datetime('now'))", (current_user_id(), name.strip(), shape, qs))
        get_db().commit()
    except Exception as e:  # noqa: BLE001  唯一约束等
        return f"⚠️ 创建失败：{e}"
    return f"✅ 已创建资产类型「{name}」（{shape}{'·' + qs if qs else ''}）"


@tool(effect="write", channels=("invest",))
def delete_asset_type(name: str) -> str:
    """删除资产类型;还有资产在用时会拒绝。

    参数:
      name: 类型名
    """
    uid = current_user_id()
    in_use = get_db().execute("SELECT COUNT(*) FROM assets WHERE user_id = ? AND type = ?",
                              (uid, name)).fetchone()[0]
    if in_use:
        return f"⚠️ 还有 {in_use} 项资产是「{name}」类型，先改类型或删除这些资产"
    res = get_db().execute("DELETE FROM asset_types WHERE user_id = ? AND name = ?", (uid, name))
    get_db().commit()
    return f"✅ 已删除资产类型「{name}」" if res.rowcount else f"❌ 没有「{name}」这个类型"
