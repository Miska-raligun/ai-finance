"""支出记录相关 handler：add_record / search_records / delete_record / category_sum。"""
from __future__ import annotations

from typing import Any

from cache import invalidate_user
from constants import (
    CATEGORY_EXPENSE, CATEGORY_INCOME,
    PARAM_AMOUNT, PARAM_CATEGORY, PARAM_DATE, PARAM_NOTE,
)
from db import get_db

from ._common import today_str


def add_record(user_id: int, params: dict[str, Any]) -> str:
    db = get_db()
    category = params.get(PARAM_CATEGORY, "").strip()
    note = params.get(PARAM_NOTE, "").strip()
    amount = float(params.get(PARAM_AMOUNT, 0))

    date = params.get(PARAM_DATE, "").strip()
    if not date:
        date = today_str()

    if not category or not amount:
        return "⚠️ 分类和金额不能为空"

    row = db.execute(
        "SELECT type FROM categories WHERE name = ? AND user_id = ?",
        (category, user_id)
    ).fetchone()
    if row:
        if row['type'] == CATEGORY_INCOME:
            return f"⚠️ 分类「{category}」已被设为收入来源，不能作为支出使用，请更换分类名。"
    else:
        db.execute("INSERT INTO categories (user_id, name, type) VALUES (?, ?, ?)",
                   (user_id, category, CATEGORY_EXPENSE))

    # 写入前先计算异常分（基于历史，不含本笔）
    from services.anomaly import detect as _detect_anomaly
    anomaly = _detect_anomaly(user_id, category, amount, date)

    # 这一天正好在某趟行程里就自动归过去——旅行当中记的账十有八九就是这趟的。
    # 只有恰好一趟覆盖时才归(见 auto_trip_for),猜错比不猜糟;用户随时能改。
    # 调用方明确指定了就听它的(比如从手记里逐条确认后入账),
    # 那种场景下这笔账属于哪趟是用户当面认过的,比按日期猜准
    from services.trip_spending import auto_trip_for
    trip_id = params.get("trip_id") or auto_trip_for(user_id, date)

    db.execute(
        "INSERT INTO records (user_id, category, amount, note, date, anomaly_score, "
        "anomaly_flag, trip_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, category, amount, note, date, anomaly["score"], anomaly["flag"], trip_id)
    )
    db.commit()
    invalidate_user(user_id)

    msg = f"✅ 成功记录一笔消费：你在「{category}」方面支出了 ¥{amount}，备注为「{note}」，日期为 {date}。"
    if anomaly["flag"] and anomaly["reason"]:
        msg += f"\n🚨 异常提醒：{anomaly['reason']}"

    # 预算预警
    month = date[:7]
    budget_row = db.execute(
        "SELECT amount FROM budgets WHERE user_id = ? AND category = ? AND month = ?",
        (user_id, category, month),
    ).fetchone()
    if budget_row:
        budget_amount = float(budget_row["amount"])
        spent_total = float(db.execute(
            "SELECT COALESCE(SUM(amount),0) FROM records "
            "WHERE user_id = ? AND category = ? AND strftime('%Y-%m', date) = ? "
            "AND deleted_at IS NULL",
            (user_id, category, month),
        ).fetchone()[0])
        remaining = budget_amount - spent_total
        pct = spent_total / budget_amount * 100 if budget_amount > 0 else 0
        if remaining < 0:
            msg += (
                f"\n⚠️ 注意：「{category}」本月已超预算！"
                f"预算 ¥{budget_amount}，已花 ¥{spent_total:.2f}，超支 ¥{abs(remaining):.2f}。"
            )
        elif pct >= 80:
            msg += (
                f"\n⚠️ 提醒：「{category}」本月预算已用 {pct:.0f}%，"
                f"剩余 ¥{remaining:.2f}，请注意控制支出。"
            )

    return msg
