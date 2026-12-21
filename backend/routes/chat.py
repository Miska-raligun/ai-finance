"""聊天相关路由:Anon 的对话(记账 / 投资顾问)、上传图片、聊天记录、确认卡片入账。

回复都是后台作业(services/assistant.py):提交立刻返回 job_id,前端轮询
/api/chat/jobs/<id>?since=N 取新写出来的字,看起来是逐字出来的;每个 HTTP 请求
都是一瞬间的事,不占工作线程,也不会撞 Nginx / Cloudflare 的超时。
"""
import logging

from flask import Blueprint, g, jsonify, request

from auth import login_required
from constants import PARAM_AMOUNT, PARAM_CATEGORY, PARAM_DATE, PARAM_NOTE
from db import clear_chat_history, get_chat_history, get_db
from handlers import add_income, add_record
from services import ai_jobs, assistant
from services.llm_config import current_llm
from services.ocr import ALLOWED_IMAGE_TYPES, MAX_IMAGE_SIZE

logger = logging.getLogger(__name__)
chat_bp = Blueprint("chat", __name__)

# 聊天类作业的种类:轮询端点只认这些
_CHAT_JOB_KINDS = ("chat_reply",)


def _channel(value) -> str | None:
    value = (value or "ledger").strip()
    return value if value in assistant.CHANNELS else None


@chat_bp.route("/api/chat/async", methods=["POST"])
@login_required
def chat_async():
    """发一条消息,立刻返回 job_id。body: {message, channel?: ledger|invest, llm?}"""
    data = request.get_json(silent=True) or {}
    message = data.get("message", "")
    channel = _channel(data.get("channel"))
    if not channel:
        return jsonify({"error": "未知的对话"}), 400
    if not isinstance(message, str) or not message.strip():
        return jsonify({"error": "消息不能为空"}), 400
    job_id = assistant.submit(g.user_id, channel, current_llm(data), message=message.strip())
    return jsonify({"job_id": job_id}), 202


@chat_bp.route("/api/chat/image", methods=["POST"])
@login_required
def chat_image():
    """上传图片(小票、账单、持仓截图),立刻返回 job_id;识别和处理都在后台。
    form: image=<文件>, channel=ledger|invest"""
    channel = _channel(request.form.get("channel"))
    if not channel:
        return jsonify({"error": "未知的对话"}), 400
    file = request.files.get("image")
    if file is None:
        return jsonify({"error": "未收到图片文件"}), 400
    mime = file.content_type
    if mime not in ALLOWED_IMAGE_TYPES:
        return jsonify({"error": f"不支持的图片格式：{mime}，仅支持 JPEG/PNG/WebP"}), 400
    data = file.read()
    if len(data) > MAX_IMAGE_SIZE:
        return jsonify({"error": "图片大小超过 10MB 限制"}), 400

    receipt_id = None
    if channel == "ledger":
        # 小票归档:哪怕后面识别失败,图本身也留着,方便回查
        try:
            from services.receipts import store_receipt
            receipt_id = store_receipt(g.user_id, data, mime)["id"]
        except Exception as e:  # noqa: BLE001
            logger.warning("收据归档失败（不阻断识别）：%s", e)

    job_id = assistant.submit(g.user_id, channel, current_llm({}), image=(data, mime),
                              receipt_id=receipt_id)
    return jsonify({"job_id": job_id, "receipt_id": receipt_id}), 202


@chat_bp.route("/api/chat/jobs/<int:job_id>", methods=["GET"])
@login_required
def chat_job(job_id: int):
    """回复的进度。since=N:前端已经拿到前 N 个字,这里只回之后新增的。
    跑完以后 result 里是完整回复和待确认卡片,前端以它为准。"""
    job = ai_jobs.get(g.user_id, job_id)
    if not job or job["kind"] not in _CHAT_JOB_KINDS:
        return jsonify({"error": "任务不存在"}), 404
    try:
        since = max(0, int(request.args.get("since") or 0))
    except ValueError:
        since = 0
    out = {"status": job["status"], "error": job["error"]}
    if job["status"] in ("done", "failed", "cancelled"):
        out["result"] = job["result"]
    else:
        out.update(ai_jobs.live(job_id, since))
    return jsonify(out)


@chat_bp.route("/api/chat/jobs/<int:job_id>/cancel", methods=["POST"])
@login_required
def chat_job_cancel(job_id: int):
    job = ai_jobs.get(g.user_id, job_id)
    if not job or job["kind"] not in _CHAT_JOB_KINDS:
        return jsonify({"error": "任务不存在"}), 404
    return jsonify({"success": ai_jobs.cancel(g.user_id, job_id)})


@chat_bp.route("/api/chat/history", methods=["GET", "DELETE"])
@login_required
def chat_history_api():
    """某个对话的聊天记录(?channel=ledger|invest);DELETE 清空。"""
    channel = _channel(request.args.get("channel"))
    if not channel:
        return jsonify({"error": "未知的对话"}), 400
    if request.method == "DELETE":
        return jsonify({"deleted": clear_chat_history(g.user_id, channel)})
    return jsonify(get_chat_history(g.user_id, channel))


@chat_bp.route("/api/profile", methods=["GET"])
@login_required
def get_user_profile():
    from services.profile import get_profile
    return jsonify(get_profile(g.user_id) or {"facts": None})


@chat_bp.route("/api/profile/refresh", methods=["POST"])
@login_required
def refresh_user_profile():
    from services.profile import refresh_profile
    from services.llm_config import get_llm_config
    llm_cfg = get_llm_config(g.user_id) or {}
    return jsonify(refresh_profile(g.user_id, llm=llm_cfg))


@chat_bp.route("/api/commit_record", methods=["POST"])
@login_required
def commit_record():
    data = request.get_json()
    rec_type = data.get("type")
    params = {
        PARAM_CATEGORY: data.get("category", "").strip(),
        PARAM_AMOUNT: float(data.get("amount", 0)),
        PARAM_NOTE: data.get("note", "").strip(),
        PARAM_DATE: data.get("date", "").strip(),
    }
    if not params[PARAM_CATEGORY] or not params[PARAM_AMOUNT]:
        return jsonify({"success": False, "message": "分类和金额不能为空"}), 400
    if rec_type == "expense":
        result = add_record(g.user_id, params)
    elif rec_type == "income":
        result = add_income(g.user_id, params)
    else:
        return jsonify({"success": False, "message": "未知类型"}), 400
    success = result.startswith("✅")
    if success and rec_type == "expense" and params[PARAM_NOTE]:
        # 记住"这个备注 → 这个分类"(用户在卡片上可能改过分类),下次聊天记账直接沿用
        from services.categorizer import remember
        remember(g.user_id, params[PARAM_NOTE], params[PARAM_CATEGORY])

    # 如果用户从图片识别走过来并带了 receipt_id，把刚插入的记录与图片关联
    receipt_id = data.get("receipt_id")
    if success and receipt_id:
        try:
            from services.receipts import attach_to_record
            tbl = "records" if rec_type == "expense" else "income"
            row = get_db().execute(
                f"SELECT id FROM {tbl} WHERE user_id = ? AND category = ? AND amount = ? "
                f"AND date = ? ORDER BY id DESC LIMIT 1",
                (g.user_id, params[PARAM_CATEGORY], params[PARAM_AMOUNT], params[PARAM_DATE]),
            ).fetchone()
            if row:
                attach_to_record(g.user_id, int(receipt_id),
                                 record_id=row["id"], kind=rec_type)
        except Exception as e:  # noqa: BLE001
            logger.warning("收据关联失败（不阻断记账成功）：%s", e)

    # 预算预警：支出类型且成功时查询该分类本月预算状态
    budget_warning = None
    if success and rec_type == "expense":
        month = (data.get("date") or "")[:7]
        category = data.get("category", "").strip()
        if month and category:
            db = get_db()
            budget_row = db.execute(
                "SELECT amount FROM budgets WHERE user_id = ? AND category = ? AND month = ?",
                (g.user_id, category, month),
            ).fetchone()
            if budget_row:
                budget_amt = float(budget_row["amount"])
                spent = float(db.execute(
                    "SELECT COALESCE(SUM(amount),0) FROM records "
                    "WHERE user_id = ? AND category = ? AND strftime('%Y-%m', date) = ? "
                    "AND deleted_at IS NULL",
                    (g.user_id, category, month),
                ).fetchone()[0])
                remaining = budget_amt - spent
                pct = spent / budget_amt * 100 if budget_amt > 0 else 0
                if remaining < 0:
                    budget_warning = {
                        "level": "over", "category": category,
                        "budget": budget_amt, "spent": round(spent, 2),
                        "remaining": round(remaining, 2),
                    }
                elif pct >= 80:
                    budget_warning = {
                        "level": "warn", "category": category,
                        "budget": budget_amt, "spent": round(spent, 2),
                        "remaining": round(remaining, 2),
                    }

    return jsonify({"success": success, "message": result, "budget_warning": budget_warning})
