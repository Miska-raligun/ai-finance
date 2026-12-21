"""月度报告生成：聚合数据 → LLM 写 Markdown → 持久化到 reports 表。

LLM 写一整篇带表格的报告经常要一两分钟,所以生成走 ai_jobs 后台作业
(和体检、行程、聊天同一个线程池、同一个状态端点):
  * POST /api/reports/generate 立刻返回 job_id;该月没有任何数据时直接写好"空报告"
  * 同一个月已经在生成就复用那个作业,不重复打 LLM
  * 前端轮询 /api/ai-jobs/<id>,done 之后取 /api/reports/<period>
reports 表只存**写好的**报告;生成中 / 失败的状态都在 ai_jobs 里。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Optional

from db import get_db
from services import ai_jobs

logger = logging.getLogger(__name__)


def _aggregate(user_id: int, period: str) -> dict:
    db = get_db()
    spend = [dict(r) for r in db.execute(
        "SELECT category, SUM(amount) AS total, COUNT(*) AS cnt "
        "FROM records WHERE user_id = ? AND strftime('%Y-%m', date) = ? "
        "AND deleted_at IS NULL "
        "GROUP BY category ORDER BY total DESC",
        (user_id, period),
    ).fetchall()]
    income = [dict(r) for r in db.execute(
        "SELECT category, SUM(amount) AS total FROM income "
        "WHERE user_id = ? AND strftime('%Y-%m', date) = ? "
        "AND deleted_at IS NULL "
        "GROUP BY category ORDER BY total DESC",
        (user_id, period),
    ).fetchall()]
    budgets = [dict(r) for r in db.execute(
        "SELECT category, amount FROM budgets WHERE user_id = ? AND month = ?",
        (user_id, period),
    ).fetchall()]
    anomalies = [dict(r) for r in db.execute(
        "SELECT date, category, amount, note, anomaly_score FROM records "
        "WHERE user_id = ? AND strftime('%Y-%m', date) = ? AND anomaly_flag = 1 "
        "AND deleted_at IS NULL "
        "ORDER BY date DESC LIMIT 10",
        (user_id, period),
    ).fetchall()]

    spend_total = sum(r["total"] for r in spend)
    income_total = sum(r["total"] for r in income)
    return {
        "period": period,
        "spend_total": round(spend_total, 2),
        "income_total": round(income_total, 2),
        "net": round(income_total - spend_total, 2),
        "by_category_spend": spend,
        "by_category_income": income,
        "budgets": budgets,
        "anomalies": anomalies,
        "portfolio": _aggregate_portfolio(user_id),
    }


def _aggregate_portfolio(user_id: int) -> dict:
    """投资组合快照（报告生成时刻）：总市值 / 盈亏 / 类型分布 / 前 5 持仓 / 目标进度。"""
    from services.portfolio import (
        build_holding_details, compute_allocation, compute_return,
    )
    db = get_db()
    asset_rows = db.execute(
        "SELECT name, type, symbol, holdings, cost_basis, current_value "
        "FROM assets WHERE user_id = ? AND deleted_at IS NULL",
        (user_id,),
    ).fetchall()
    assets = [dict(r) for r in asset_rows]
    has_portfolio = bool(assets)

    goal_rows = db.execute(
        "SELECT name, target_amount, current_progress, deadline, priority "
        "FROM financial_goals WHERE user_id = ? AND deleted_at IS NULL "
        "ORDER BY priority ASC, deadline ASC",
        (user_id,),
    ).fetchall()
    goals = []
    for r in goal_rows:
        target = float(r["target_amount"] or 0)
        done = float(r["current_progress"] or 0)
        goals.append({
            "name": r["name"],
            "target_amount": round(target, 2),
            "current_progress": round(done, 2),
            "progress_pct": round((done / target * 100) if target > 0 else 0.0, 2),
            "deadline": r["deadline"],
            "priority": r["priority"],
        })

    if not has_portfolio:
        return {"has_portfolio": False, "goals": goals}

    allocation = compute_allocation(assets)
    returns = compute_return(assets)
    holdings = build_holding_details(assets)
    return {
        "has_portfolio": True,
        "total_value": returns["total_value"],
        "total_cost": returns["total_cost"],
        "pnl": returns["pnl"],
        "return_pct": returns["return_pct"],
        "by_type": allocation.get("by_type", []),
        "top_holdings": holdings[:5],
        "goals": goals,
    }


def generate_monthly_report(user_id: int, period: Optional[str] = None,
                            llm: Optional[dict] = None) -> dict:
    """启动生成。该月没有任何数据:直接写好空报告,返回 status=done + content;
    否则排一个后台作业,返回 status=pending + job_id。"""
    if not period:
        period = datetime.now().strftime("%Y-%m")

    insights = _aggregate(user_id, period)
    has_activity = bool(insights["by_category_spend"] or insights["by_category_income"])
    has_portfolio = bool(insights.get("portfolio", {}).get("has_portfolio"))
    now = datetime.now().isoformat(timespec="seconds")

    if not has_activity and not has_portfolio:
        # 无数据时直接落库为 done，跳过 LLM
        empty_content = f"# {period} 月度报告\n\n📭 该月无任何记录，无需生成报告。"
        _upsert_report(user_id, period, empty_content, insights, now=now)
        return {
            "period": period,
            "status": "done",
            "content": empty_content,
            "insights": insights,
            "created_at": now,
            "stored": True,
        }

    job_id = ai_jobs.submit(user_id, "monthly_report", {"period": period}, llm,
                            dedup_key=f"report:{period}")
    return {
        "period": period,
        "status": "pending",
        "job_id": job_id,
        "message": "报告生成已开始（一般 1-3 分钟内完成）",
    }


def _run_report_job(ctx) -> dict:
    """ai_jobs runner:重新聚合(排队期间可能又记了账)→ LLM → 落库。"""
    from services.llm import call_llm_monthly_report

    period = ctx.payload["period"]
    insights = _aggregate(ctx.user_id, period)
    content = call_llm_monthly_report(insights, llm=ctx.llm)   # 失败会抛,作业记 failed
    _upsert_report(ctx.user_id, period, content, insights,
                   now=datetime.now().isoformat(timespec="seconds"))
    logger.info("monthly_report done user=%s period=%s", ctx.user_id, period)
    return {"period": period}


ai_jobs.register("monthly_report", _run_report_job)


def _upsert_report(user_id: int, period: str, content: str,
                   insights: dict, *, now: str) -> None:
    db = get_db()
    db.execute(
        """
        INSERT INTO reports (user_id, period, format, content, insights_json,
                             status, created_at, updated_at)
        VALUES (?, ?, 'markdown', ?, ?, 'done', ?, ?)
        ON CONFLICT(user_id, period) DO UPDATE SET
            content = excluded.content,
            insights_json = excluded.insights_json,
            created_at = excluded.created_at,
            updated_at = excluded.updated_at
        """,
        (user_id, period, content, json.dumps(insights, ensure_ascii=False), now, now),
    )
    db.commit()


def list_reports(user_id: int) -> list[dict]:
    rows = get_db().execute(
        "SELECT period, created_at FROM reports WHERE user_id = ? ORDER BY period DESC",
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_report(user_id: int, period: str) -> dict | None:
    row = get_db().execute(
        "SELECT period, content, insights_json, created_at FROM reports "
        "WHERE user_id = ? AND period = ?",
        (user_id, period),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    if d.get("insights_json"):
        try:
            d["insights"] = json.loads(d["insights_json"])
        except json.JSONDecodeError:
            d["insights"] = None
    d.pop("insights_json", None)
    return d
