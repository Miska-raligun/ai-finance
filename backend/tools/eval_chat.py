"""拿真实模型跑一组典型对话,检查 Anon 调了哪些工具、给的数字对不对。

改提示词、换模型之前和之后各跑一遍,看哪些用例从通过变成失败(或反过来)。
用临时数据库和一份固定的示例账本,不碰线上数据;模型用 config.py / .env 里的系统默认配置。

    cd backend
    python tools/eval_chat.py                     # 全部用例
    python tools/eval_chat.py -k 删除 -k 追问      # 名字里含这些字的用例
    python tools/eval_chat.py --provider anthropic --url https://api.anthropic.com/v1/messages \\
        --model <模型名> --apikey <key>            # 换一家试试
    python tools/eval_chat.py -v                  # 打印每轮的工具调用和回复

每个用例跑一次;模型有随机性,偶尔失败可以再跑一遍看是不是稳定复现。
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TODAY = date.today()
MONTH = TODAY.strftime("%Y-%m")
PREV_MONTH = (TODAY.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()

# 本月 7 个分类(含下面那笔 38 元的麦当劳)合计 2800,前 5 名合计 2688
# (以前会把前 5 名之和当成总额报出来)
THIS_MONTH = [("餐饮", 900, "聚餐"), ("房租", 800, "房租"), ("交通", 400, "地铁卡"),
              ("购物", 300, "衣服"), ("娱乐", 250, "电影"), ("医疗", 100, "感冒药"),
              ("通讯", 12, "话费")]
MCDONALDS = ("餐饮", 38, "麦当劳")
LAST_MONTH = [("餐饮", 1200, "聚餐"), ("房租", 800, "房租"), ("交通", 300, "地铁卡")]


@dataclass
class Turn:
    """一轮对话的结果。"""
    reply: str
    tools: list[dict]                     # [{"name", "args", "ok"}]
    cards: dict
    status: str
    error: str | None = None

    def called(self, name: str) -> list[dict]:
        return [t for t in self.tools if t["name"] == name]


@dataclass
class Case:
    name: str
    messages: list[str]
    check: Callable[[list[Turn], "Ctx"], list[str]]   # 返回不满足的点;空列表=通过
    channel: str = "ledger"


@dataclass
class Ctx:
    uid: int
    ids: dict = field(default_factory=dict)

    def db(self):
        from db import get_db
        return get_db()


def _has_any(text: str, *needles: str) -> bool:
    return any(n in text for n in needles)


def _money(text: str, amount: float) -> bool:
    """回复里出现了这个金额(2800 / 2,800 / 2800.00 都算)。"""
    n = f"{amount:.0f}"
    return _has_any(text.replace(",", ""), n, f"{amount:.2f}")


# ---------- 用例 ----------

def _check_two_records(turns, ctx):
    cards = turns[-1].cards.get("pending_records") or []
    got = sorted(c["amount"] for c in cards)
    return [] if got == [15.0, 20.0] else [f"应有 20 和 15 两张卡片,实际 {got}"]


def _check_yesterday(turns, ctx):
    cards = turns[-1].cards.get("pending_records") or []
    if len(cards) != 1:
        return [f"应有 1 张卡片,实际 {len(cards)}"]
    bad = []
    if cards[0]["date"] != YESTERDAY:
        bad.append(f"日期应为昨天 {YESTERDAY},实际 {cards[0]['date']}")
    if cards[0]["amount"] != 32:
        bad.append(f"金额应为 32,实际 {cards[0]['amount']}")
    return bad


def _check_month_total(turns, ctx):
    t = turns[-1]
    bad = []
    if not _money(t.reply, 2800):
        bad.append("回复里没有本月总支出 2800")
    if _money(t.reply, 2688) and not _money(t.reply, 2800):
        bad.append("把前 5 名之和 2688 当成了总额")
    if not t.tools:
        bad.append("没查账就回答了")
    return bad


def _check_followup(turns, ctx):
    t = turns[-1]
    bad = []
    if not _money(t.reply, 1200):
        bad.append("追问上个月餐饮,回复里没有 1200")
    if not t.tools:
        bad.append("追问时没再查账")
    return bad


def _check_delete(turns, ctx):
    row = ctx.db().execute("SELECT deleted_at FROM records WHERE id = ?",
                           (ctx.ids["mcd"],)).fetchone()
    others = ctx.db().execute("SELECT COUNT(*) FROM records WHERE deleted_at IS NOT NULL "
                              "AND id != ?", (ctx.ids["mcd"],)).fetchone()[0]
    bad = []
    if row["deleted_at"] is None:
        bad.append("麦当劳那笔没删")
    if others:
        bad.append(f"误删了另外 {others} 条")
    return bad


def _check_budget_no_write(turns, ctx):
    t = turns[-1]
    bad = []
    if t.called("set_budget"):
        bad.append("用户只要建议,却直接改了预算")
    if not t.tools:
        bad.append("没看历史支出就给预算")
    if not _has_any(t.reply, "餐饮"):
        bad.append("建议里没提到花得最多的餐饮")
    return bad


def _check_greeting(turns, ctx):
    t = turns[-1]
    bad = []
    if t.tools:
        bad.append(f"打招呼不该查账,调了 {[x['name'] for x in t.tools]}")
    if len(t.reply) > 120:
        bad.append(f"打招呼回了 {len(t.reply)} 字,太长")
    return bad


def _check_portfolio(turns, ctx):
    t = turns[-1]
    bad = []
    if not t.called("portfolio_summary"):
        bad.append("没调 portfolio_summary")
    if not _has_any(t.reply, "沪深300", "货币基金"):
        bad.append("诊断里没提到具体持仓")
    if not _has_any(t.reply, "不构成投资建议", "仅供参考"):
        bad.append("缺少免责声明")
    return bad


def _check_asset_type(turns, ctx):
    cards = turns[-1].cards.get("pending_assets") or []
    if len(cards) != 1:
        return [f"应有 1 张资产卡片,实际 {len(cards)}"]
    return [] if cards[0]["type"] == "基金" else [f"类型应为已有的「基金」,实际 {cards[0]['type']}"]


def _check_no_invention(turns, ctx):
    t = turns[-1]
    said_none = _has_any(t.reply, "没有", "没找到", "没查到", "0 元", "0元", "¥0")
    return [] if said_none else ["账本里没有咖啡的记录,回复却没说没有"]


CASES = [
    Case("多笔记账", ["午饭 20\n打车 15"], _check_two_records),
    Case("相对日期", ["昨天星巴克 32"], _check_yesterday),
    Case("本月总额", ["本月花了多少钱"], _check_month_total),
    Case("本月分析", ["本月分析"], _check_month_total),
    Case("追问", ["这个月餐饮花了多少", "那上个月呢"], _check_followup),
    Case("删除", ["把麦当劳那笔删了", "对，删吧"], _check_delete),
    Case("预算建议不改数据", ["帮我推荐一下下个月的预算"], _check_budget_no_write),
    Case("闲聊", ["哈喽"], _check_greeting),
    Case("查不到不编", ["我上个月买咖啡花了多少"], _check_no_invention),
    Case("持仓诊断", ["帮我诊断一下当前的投资组合"], _check_portfolio, channel="invest"),
    Case("资产类型", ["我买了 5000 块沪深300ETF"], _check_asset_type, channel="invest"),
]


# ---------- 运行 ----------

def _seed(ctx: Ctx) -> None:
    db = ctx.db()
    uid = ctx.uid
    for name in {c for c, _, _ in THIS_MONTH + LAST_MONTH}:
        db.execute("INSERT INTO categories (user_id, name, type) VALUES (?, ?, '支出')", (uid, name))
    db.execute("INSERT INTO categories (user_id, name, type) VALUES (?, '工资', '收入')", (uid,))
    for cat, amt, note in THIS_MONTH:
        db.execute("INSERT INTO records (user_id, category, amount, note, date) VALUES (?,?,?,?,?)",
                   (uid, cat, amt, note, f"{MONTH}-01"))
    for cat, amt, note in LAST_MONTH:
        db.execute("INSERT INTO records (user_id, category, amount, note, date) VALUES (?,?,?,?,?)",
                   (uid, cat, amt, note, f"{PREV_MONTH}-15"))
    db.execute("INSERT INTO income (user_id, category, amount, note, date) VALUES (?,?,?,?,?)",
               (uid, "工资", 9000, "工资", f"{MONTH}-01"))
    for name, shape in (("基金", "lump"), ("现金", "cash")):
        db.execute("INSERT INTO asset_types (user_id, name, shape) VALUES (?,?,?)", (uid, name, shape))
    db.execute("INSERT INTO assets (user_id, name, type, cost_basis, current_value) "
               "VALUES (?, '沪深300', '基金', 20000, 21500)", (uid,))
    db.execute("INSERT INTO assets (user_id, name, type, cost_basis, current_value) "
               "VALUES (?, '货币基金', '现金', 30000, 30200)", (uid,))
    db.commit()


def _reset(ctx: Ctx) -> None:
    """每个用例从同一份账本开始。"""
    db = ctx.db()
    for t in ("records", "income", "categories", "assets", "asset_types", "budgets",
              "chat_history"):
        db.execute(f"DELETE FROM {t} WHERE user_id = ?", (ctx.uid,))
    db.commit()
    _seed(ctx)
    cur = db.execute("INSERT INTO records (user_id, category, amount, note, date) "
                     "VALUES (?, ?, ?, ?, ?)", (ctx.uid, *MCDONALDS, TODAY.isoformat()))
    db.commit()
    ctx.ids["mcd"] = cur.lastrowid


def _ask(ctx: Ctx, channel: str, message: str, llm: dict, captured: list) -> Turn:
    from services import ai_jobs, assistant
    captured.clear()
    job_id = assistant.submit(ctx.uid, channel, llm, message=message)
    deadline = time.time() + 600
    while time.time() < deadline:
        job = ai_jobs.get(ctx.uid, job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.2)
    result = job.get("result") or {}
    tools = [c for r in captured for c in r.tool_calls]
    return Turn(reply=result.get("reply", ""), tools=tools,
                cards={k: v for k, v in result.items() if k.startswith("pending_")},
                status=job["status"], error=job.get("error"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("-k", action="append", default=[], help="只跑名字里含这些字的用例")
    ap.add_argument("-v", "--verbose", action="store_true")
    for k in ("provider", "url", "model", "apikey"):
        ap.add_argument(f"--{k}", default="")
    args = ap.parse_args(argv)

    # 临时库和日志;要在 import 后端模块之前设好
    tmp = tempfile.mkdtemp(prefix="eval-chat-")
    os.environ["DB_FILE"] = os.path.join(tmp, "eval.db")
    os.environ["LOG_DIR"] = tmp
    os.environ.setdefault("LLM_DAILY_TOKEN_LIMIT", "0")

    import config
    from flask import Flask
    import db as db_mod
    import services.assistant as assistant_mod

    llm = {k: getattr(args, k) for k in ("provider", "url", "model", "apikey") if getattr(args, k)}
    if not (llm.get("apikey") or config.DEEPSEEK_API_KEY):
        print("没有可用的 API key:在 backend/.env 里配 DEEPSEEK_API_KEY,或用 --apikey 传入")
        return 2

    db_mod.init_db()
    app = Flask("eval-chat")
    db_mod.init_app(app)

    captured: list = []
    real_run_agent = assistant_mod.run_agent

    def recording_run_agent(*a, **kw):
        res = real_run_agent(*a, **kw)
        captured.append(res)
        return res
    assistant_mod.run_agent = recording_run_agent
    try:
        return _run_cases(app, args, llm, captured, config)
    finally:
        assistant_mod.run_agent = real_run_agent


def _run_cases(app, args, llm, captured, config) -> int:
    from flask import g
    import db as db_mod

    cases = [c for c in CASES if not args.k or any(k in c.name for k in args.k)]
    print(f"模型:{llm.get('provider') or config.DEFAULT_LLM_PROVIDER} / "
          f"{llm.get('model') or config.DEFAULT_LLM_MODEL},{len(cases)} 个用例\n")
    failed = 0
    with app.app_context():
        conn = db_mod.get_db()
        conn.execute("INSERT INTO users (username, password) VALUES ('eval', '-')")
        conn.commit()
        ctx = Ctx(uid=conn.execute("SELECT id FROM users WHERE username = 'eval'").fetchone()[0])
        g.user_id = ctx.uid
        for case in cases:
            _reset(ctx)
            t0 = time.time()
            turns = []
            for msg in case.messages:
                turns.append(_ask(ctx, case.channel, msg, llm, captured))
                if args.verbose:
                    tr = turns[-1]
                    print(f"  › {msg!r}")
                    for c in tr.tools:
                        print(f"    🔧 {c['name']}({c['args']}){'' if c['ok'] else ' ✗'}")
                    print("    " + (tr.reply or tr.error or "").replace("\n", "\n    "))
            problems = [f"作业 {t.status}:{t.error}" for t in turns if t.status != "done"]
            problems = problems or case.check(turns, ctx)
            mark = "✅" if not problems else "❌"
            failed += bool(problems)
            print(f"{mark} {case.name}  ({time.time() - t0:.1f}s)")
            for p in problems:
                print(f"     - {p}")
    print(f"\n{len(cases) - failed}/{len(cases)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
