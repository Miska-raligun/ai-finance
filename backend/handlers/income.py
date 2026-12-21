"""收入相关 handler：add_income / query_income / delete_income。"""
from __future__ import annotations

from typing import Any

from cache import invalidate_user
from constants import (
    CATEGORY_EXPENSE, CATEGORY_INCOME,
    PARAM_AMOUNT, PARAM_CATEGORY, PARAM_DATE, PARAM_NOTE,
)
from db import get_db

from ._common import today_str


def add_income(user_id: int, params: dict[str, Any]) -> str:
    db = get_db()
    category = params.get(PARAM_CATEGORY, "").strip()
    note = params.get(PARAM_NOTE, "").strip()
    amount = float(params.get(PARAM_AMOUNT, 0))

    date = params.get(PARAM_DATE, "").strip()
    if not date:
        date = today_str()

    if not category or not amount:
        return "⚠️ 收入的来源和金额不能为空"

    row = db.execute(
        "SELECT type FROM categories WHERE name = ? AND user_id = ?",
        (category, user_id)
    ).fetchone()
    if row:
        if row['type'] == CATEGORY_EXPENSE:
            return f"⚠️ 「{category}」已作为支出分类存在，不能记录为收入来源，请更换名称。"
    else:
        db.execute(
            "INSERT INTO categories (user_id, name, type) VALUES (?, ?, ?)",
            (user_id, category, CATEGORY_INCOME)
        )

    # 和支出一样:日期落在某趟行程里就自动归过去(退税、退款是旅行里
    # 真实存在的回流,只算支出会把这趟成本算高)
    # 调用方明确指定了就听它的(比如从手记里逐条确认后入账),
    # 那种场景下这笔账属于哪趟是用户当面认过的,比按日期猜准
    from services.trip_spending import auto_trip_for
    db.execute(
        "INSERT INTO income (user_id, category, amount, note, date, trip_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, category, amount, note, date,
         params.get("trip_id") or auto_trip_for(user_id, date))
    )
    db.commit()
    invalidate_user(user_id)

    return f"✅ 成功记录一笔收入：你从「{category}」获得了 ¥{amount}，备注为「{note}」，日期为 {date}。"
