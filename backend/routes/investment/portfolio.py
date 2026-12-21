"""投资组合概览 + 再平衡建议。"""
from __future__ import annotations

from flask import g, jsonify, request

from auth import login_required
from db import get_db
from services.portfolio import compute_allocation, compute_return, compute_top_movers
from services import ai_jobs
from services.llm_config import current_llm
from services.quotes import refresh_user_assets

from ._common import (
    investment_bp,
    fetch_assets, list_asset_types_db,
)


@investment_bp.route("/api/investment/portfolio", methods=["GET"])
@login_required
def portfolio_summary():
    db = get_db()
    want_refresh = request.args.get("refresh", "").lower() in {"1", "true", "yes"}
    quote_stats = refresh_user_assets(db, g.user_id) if want_refresh else None
    assets = fetch_assets()
    allocation = compute_allocation(assets)
    returns = compute_return(assets)
    movers = compute_top_movers(assets)

    risk_row = db.execute(
        "SELECT level FROM risk_profiles WHERE user_id = ?", (g.user_id,),
    ).fetchone()
    risk_level = risk_row["level"] if risk_row else None

    return jsonify({
        "total_value": allocation["total_value"],
        "allocation": allocation,
        "returns": returns,
        "top_movers": movers,
        "risk_level": risk_level,
        "asset_count": len(assets),
        "quotes": quote_stats,
    })


def _run_rebalance(ctx) -> dict:
    from flask import g as _g
    from services.rebalance import suggest_rebalance
    _g.user_id = ctx.user_id          # fetch_assets / list_asset_types_db 读 g.user_id
    db = get_db()
    risk_row = db.execute("SELECT level FROM risk_profiles WHERE user_id = ?",
                          (ctx.user_id,)).fetchone()
    risk_level = risk_row["level"] if risk_row else None
    result = suggest_rebalance(db, ctx.user_id, compute_allocation(fetch_assets()), risk_level,
                               list_asset_types_db(), llm=ctx.llm,
                               force=bool(ctx.payload.get("force")))
    return {**result, "risk_level": risk_level}


ai_jobs.register("rebalance", _run_rebalance)


@investment_bp.route("/api/investment/rebalance", methods=["POST"])
@login_required
def rebalance():
    """再平衡建议(后台作业,命中缓存时几毫秒就完成)。
    body: {"force": false};返回 job_id,结果 {targets, rationale, drift, cached_at, source,
    risk_level} 去 /api/ai-jobs/<id> 取。"""
    data = request.get_json(silent=True) or {}
    job_id = ai_jobs.submit(g.user_id, "rebalance", {"force": bool(data.get("force"))},
                            current_llm(data), dedup_key="rebalance")
    return jsonify({"job_id": job_id}), 201
