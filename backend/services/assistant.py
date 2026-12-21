"""Anon:App 里的聊天助手。记账聊天(ledger)和投资顾问(invest)是同一个助手的两个对话。

一次回复是一个 ai_jobs 后台作业(kind=chat_reply):
  1. (上传图片时)先识别图片里的文字
  2. 拼系统提示词(prompts/chat.py)+ 上下文(今天、分类、预算、长期偏好……)+ 最近的对话
  3. services.agent.run_agent 多轮调工具,正文边写边存进作业,前端轮询取
  4. 整段回复存进聊天记录

propose 类工具(记一笔、登记资产、新建目标)在这里不执行,变成待确认卡片:
卡片先通过作业的 meta 给前端,用户点确认后才由各自的接口入账。
"""
from __future__ import annotations

import calendar
import logging
import secrets
import threading
from datetime import datetime

import config
from db import add_chat_message, get_chat_history, get_db
from prompts.chat import IMAGE_MESSAGE, ROUNDS_EXHAUSTED, build_system_prompt
from services import ai_jobs
from services.agent import AgentError, run_agent
from tool_registry import Tool, acting_as, for_channel

import handlers  # noqa: F401,E402  注册全部工具(@tool 在 import 时登记)

logger = logging.getLogger(__name__)

CHANNELS = ("ledger", "invest")
_WEEKDAYS = "一二三四五六日"

# 上传的图片只在内存里交给作业,不进 ai_jobs 的 input_json(动辄几 MB)。
# 进程重启后作业本来就会被收尸成 failed,图片丢了也无所谓。
_images: dict[str, tuple[bytes, str]] = {}
_images_lock = threading.Lock()


# ── 上下文 ──────────────────────────────────────────────────────

def build_context(user_id: int, channel: str) -> dict:
    """放进系统提示词的事实。只放便宜、常用、模型容易用错的东西;其它让它调工具查。"""
    now = datetime.now()
    month = now.strftime("%Y-%m")
    days = calendar.monthrange(now.year, now.month)[1]
    db = get_db()
    cats = db.execute("SELECT name, type FROM categories WHERE user_id = ? ORDER BY name",
                      (user_id,)).fetchall()
    ctx: dict = {
        "today": f"{now:%Y-%m-%d} 星期{_WEEKDAYS[now.weekday()]}",
        "month_progress": f"{month} 第 {now.day} 天 / 共 {days} 天",
        "expense_categories": [c["name"] for c in cats if c["type"] == "支出"],
        "income_categories": [c["name"] for c in cats if c["type"] == "收入"],
    }
    spent = float(db.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM records WHERE user_id = ? AND deleted_at IS NULL "
        "AND strftime('%Y-%m', date) = ?", (user_id, month)).fetchone()[0])
    budget = float(db.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM budgets WHERE user_id = ? AND month = ?",
        (user_id, month)).fetchone()[0])
    ctx["this_month"] = {"spent": round(spent, 2),
                         "budget_total": round(budget, 2) if budget else None}
    if channel == "invest":
        n = db.execute("SELECT COUNT(*) FROM assets WHERE user_id = ? AND deleted_at IS NULL",
                       (user_id,)).fetchone()[0]
        risk = db.execute("SELECT level FROM risk_profiles WHERE user_id = ?",
                          (user_id,)).fetchone()
        types = db.execute("SELECT name FROM asset_types WHERE user_id = ? ORDER BY id",
                           (user_id,)).fetchall()
        ctx["investment"] = {"asset_count": n, "risk_level": risk["level"] if risk else "未测评",
                             "asset_types": [t["name"] for t in types]}
    from services.profile import get_profile
    facts = (get_profile(user_id) or {}).get("facts")
    if facts:
        ctx["user_facts"] = facts
    return ctx


# ── propose:变成待确认卡片 ─────────────────────────────────────────

def _card(tool: Tool, args: dict, receipt_id: int | None) -> tuple[str, dict]:
    """返回 (卡片种类, 卡片内容);参数不对抛 ValueError(交还模型)。"""
    a = tool.clean_args(args)
    if tool.card in ("expense", "income"):
        if a.get("amount", 0) <= 0:
            raise ValueError("金额必须大于 0")
        category, note = a["category"].strip(), (a.get("note") or "").strip()
        if tool.card == "expense" and note:
            # 用户以前把同样的备注归到过哪个分类,就沿用(学到的偏好比模型猜的准)
            from services.categorizer import lookup_cache
            category = lookup_cache(_uid(), note) or category
        rec = {"type": tool.card, "category": category, "amount": a["amount"],
               "date": (a.get("date") or "").strip() or datetime.now().strftime("%Y-%m-%d"),
               "note": note}
        if receipt_id and tool.card == "expense":
            rec["receipt_id"] = receipt_id
        return "pending_records", rec
    if tool.card == "asset":
        known = {r["name"] for r in get_db().execute(
            "SELECT name FROM asset_types WHERE user_id = ?", (_uid(),))}
        if a["type"] not in known:
            raise ValueError(f"资产类型「{a['type']}」还没建。已有类型:"
                             f"{'、'.join(sorted(known)) or '无'};请让用户选一个,或先 add_asset_type")
        return "pending_assets", {
            "name": a["name"].strip(), "type": a["type"], "symbol": a.get("symbol", ""),
            "holdings": a.get("holdings", 0), "cost_basis": a.get("cost_basis", 0),
            "current_value": a.get("current_value", 0), "notes": a.get("notes", "")}
    if tool.card == "goal":
        if a.get("target_amount", 0) <= 0:
            raise ValueError("目标金额必须大于 0")
        return "pending_goals", {
            "name": a["name"].strip(), "target_amount": a["target_amount"],
            "deadline": a.get("deadline", ""), "current_progress": a.get("current_progress", 0),
            "priority": a.get("priority", 3), "note": a.get("note", "")}
    raise ValueError(f"未知卡片种类 {tool.card}")


def _uid() -> int:
    from tool_registry import current_user_id
    return current_user_id()


# ── 作业 ────────────────────────────────────────────────────────

def submit(user_id: int, channel: str, llm: dict | None, *, message: str = "",
           image: tuple[bytes, str] | None = None, receipt_id: int | None = None) -> int:
    """排一次回复。文字消息此刻就记进聊天记录;图片要等识别完才知道写什么。"""
    payload: dict = {"channel": channel, "message": message, "receipt_id": receipt_id}
    if image is not None:
        ref = secrets.token_hex(8)
        with _images_lock:
            _images[ref] = image
        payload["image_ref"] = ref
    else:
        add_chat_message(user_id, "user", message, channel)
    return ai_jobs.submit(user_id, "chat_reply", payload, llm)


def _recognize(ctx) -> str:
    ref = ctx.payload["image_ref"]
    with _images_lock:
        image = _images.pop(ref, None)
    if image is None:
        raise RuntimeError("图片已失效（服务可能刚重启），请重新上传")
    ctx.set_status("正在识别图片…")
    import base64
    from services.ocr import recognize_image
    text, err = recognize_image(base64.b64encode(image[0]).decode(), image[1],
                                ctx.payload["channel"])
    if not text:
        raise RuntimeError(err or "图片识别失败，请重试或直接打字告诉我")
    return text


def _with_error(partial: str, e: Exception) -> str:
    return (partial + "\n\n" if partial else "") + f"⚠️ 出错了：{e}"


def run_reply(ctx) -> dict:
    channel = ctx.payload["channel"]
    llm = ctx.llm or {}
    reply = ""
    cards: dict[str, list] = {"pending_records": [], "pending_assets": [], "pending_goals": []}
    try:
        if ctx.payload.get("image_ref"):
            text = _recognize(ctx)
            add_chat_message(ctx.user_id, "user",
                             "[上传了一张图片，识别出的文字]\n" + text[:800], channel)
            user_turn = IMAGE_MESSAGE.format(text=text)
        else:
            user_turn = ctx.payload["message"]

        ctx.set_status("思考中…")
        history = get_chat_history(ctx.user_id, channel, limit=config.CHAT_HISTORY_TURNS + 1)
        history = history[:-1]   # 最后一条就是这次的消息,下面单独放
        messages = [{"role": "system", "content": build_system_prompt(
            channel, llm.get("persona") or config.DEFAULT_PERSONA,
            build_context(ctx.user_id, channel))}]
        messages += [{"role": m["role"], "content": m["content"]} for m in history]
        messages.append({"role": "user", "content": user_turn})

        def execute(tool: Tool, args: dict):
            if tool.effect != "propose":
                return tool.call(args)
            kind, card = _card(tool, args, ctx.payload.get("receipt_id"))
            cards[kind].append(card)
            ctx.set_meta(**cards)      # 卡片不用等回复写完
            return {"status": "等待用户确认", "card": card,
                    "note": "已生成确认卡片,用户点确认后才会入账"}

        with acting_as(ctx.user_id):
            result = run_agent(
                messages, for_channel(channel), execute=execute, llm=llm,
                max_rounds=config.AGENT_MAX_ROUNDS, endpoint=f"chat.{channel}",
                on_text=ctx.say, on_status=ctx.set_status,
                cancelled=lambda: ctx.cancelled, final_nudge=ROUNDS_EXHAUSTED)
        reply = result.text or "（没有生成回复，请换个说法再试一次）"
        logger.info("chat_reply user=%s channel=%s rounds=%s tools=%s", ctx.user_id, channel,
                    result.rounds, [c["name"] for c in result.tool_calls])
        return {"reply": reply, **cards}
    except AgentError as e:
        if e.code == "quota_exceeded":
            reply = "⏳ 今日 AI 额度已用完，明天 0 点自动重置。你仍然可以在账本页手动记账。"
            ctx.say(reply)
            return {"reply": reply, **cards}
        reply = _with_error(ctx.text, e)
        raise
    except Exception as e:
        reply = _with_error(ctx.text, e)
        raise
    finally:
        # 成功、出错、取消都把这次的回复存下来,刷新后还看得到
        add_chat_message(ctx.user_id, "assistant", reply or "⚠️ 暂时无法回复", channel)


ai_jobs.register("chat_reply", run_reply)
