"""理财目标的 AI 建议(后台作业)。

投资顾问的对话本身已经并进聊天助手(services/assistant.py,channel=invest),
这里只剩「理财目标 → AI 建议」这个结构化功能:按目标和三档月供方案写执行建议。
"""
from __future__ import annotations

from flask import g, jsonify, request

from auth import login_required
from db import get_db
from services import ai_jobs
from services.llm_config import current_llm
from services.portfolio import compute_goal_plan

from ._common import investment_bp


def _run_goal_plan(ctx) -> dict:
    from services.llm import call_llm_goal_plan
    row = get_db().execute(
        "SELECT * FROM financial_goals WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
        (ctx.payload["goal_id"], ctx.user_id)).fetchone()
    if not row:
        raise RuntimeError("目标不存在")
    goal = dict(row)
    plan = compute_goal_plan(goal["target_amount"], goal.get("current_progress") or 0,
                             goal.get("deadline"), ctx.payload.get("monthly_net_cashflow") or 0,
                             priority=goal.get("priority"))
    return {"reply": call_llm_goal_plan(goal, plan, llm=ctx.llm), "plan": plan}


ai_jobs.register("goal_plan", _run_goal_plan)


@investment_bp.route("/api/investment/goals/<int:goal_id>/advice", methods=["POST"])
@login_required
def goal_advice(goal_id: int):
    """排一个目标建议作业,返回 job_id;结果 {reply, plan} 去 /api/ai-jobs/<id> 取。"""
    if not get_db().execute(
            "SELECT 1 FROM financial_goals WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
            (goal_id, g.user_id)).fetchone():
        return jsonify({"error": "目标不存在"}), 404
    data = request.get_json(silent=True) or {}
    try:
        monthly = float(data.get("monthly_net_cashflow") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "monthly_net_cashflow 必须是数字"}), 400
    job_id = ai_jobs.submit(g.user_id, "goal_plan",
                            {"goal_id": goal_id, "monthly_net_cashflow": monthly},
                            current_llm(data))
    return jsonify({"job_id": job_id}), 201
