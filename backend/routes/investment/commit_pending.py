"""聊天 / 图片识别得到的待确认资产 / 目标卡片落库 + 图片解析。"""
from __future__ import annotations

from flask import g, jsonify, request

from auth import login_required

from ._common import investment_bp


@investment_bp.route("/api/investment/commit-asset", methods=["POST"])
@login_required
def commit_asset():
    """确认把聊天/图片识别得到的资产写入数据库。走与直接新增相同的校验与行情自动同步。"""
    data = request.get_json() or {}
    params = {
        "名称": (data.get("name") or "").strip(),
        "类型": (data.get("type") or "other").strip(),
        "代码": (data.get("symbol") or "").strip(),
        "数量": data.get("holdings") or 0,
        "成本": data.get("cost_basis") or 0,
        "现值": data.get("current_value") or 0,
        "备注": (data.get("notes") or "").strip(),
    }
    from handlers import invest_add_asset
    msg = invest_add_asset(g.user_id, params)
    success = msg.startswith("✅")
    status = 200 if success else (409 if "已存在" in msg else 400)
    return jsonify({"success": success, "message": msg}), status


@investment_bp.route("/api/investment/commit-goal", methods=["POST"])
@login_required
def commit_goal():
    data = request.get_json() or {}
    params = {
        "名称": (data.get("name") or "").strip(),
        "目标金额": data.get("target_amount") or 0,
        "截止日期": (data.get("deadline") or "").strip(),
        "已完成": data.get("current_progress") or 0,
        "优先级": data.get("priority") or 3,
        "备注": (data.get("note") or "").strip(),
    }
    from handlers import invest_add_goal
    msg = invest_add_goal(g.user_id, params)
    success = msg.startswith("✅")
    return jsonify({"success": success, "message": msg}), (200 if success else 400)
