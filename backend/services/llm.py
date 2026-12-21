import os
import logging
import requests
from datetime import datetime
from constants import DEFAULT_LLM_URL, DEFAULT_LLM_MODEL, DEFAULT_PERSONA, LLM_TIMEOUT_LONG

logger = logging.getLogger(__name__)

# 为兼容旧调用方，保留 llm_logger 名称；handlers 由 logging_config 统一注册
llm_logger = logging.getLogger("llm_return")
if not llm_logger.handlers:
    # 兜底：未启用集中日志配置时仍写一份本地文件，避免吞日志
    handler = logging.FileHandler("llm_return.log", encoding="utf-8")
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    llm_logger.addHandler(handler)
    llm_logger.setLevel(logging.INFO)


# LLM 成本上限：避免被恶意/失控调用刷爆 API 账单。两道闸：
#   1. 单次调用拒绝（429）：当 user 当日 total_tokens 超过阈值
#   2. 看板可见：admin/llm-usage 仍能继续看到曾经累计
# 阈值通过环境变量配置，0 / 未设置 = 关闭，便于本地调试。
def _daily_token_limit() -> int:
    import os as _os
    try:
        return max(0, int(_os.getenv("LLM_DAILY_TOKEN_LIMIT", "0")))
    except ValueError:
        return 0


class LLMQuotaExceeded(RuntimeError):
    """抛出后由 _call_llm 转成 {"error": ...}，路由层会回 429 类提示文案。"""


def _reserve_quota_slot(endpoint: str, model: str, provider: str) -> int | None:
    """**原子**校验当日额度 + 预占一行（status='pending', tokens=0），返回新行 id。

    旧实现 `_check_user_quota`（只读 SUM）与 `_record_usage`（事后 INSERT）分属两个事务，
    并发下两个请求都能读到 99/100 都过检查再都 INSERT，导致越线。这里用 SQLite
    `BEGIN IMMEDIATE` 取写锁串行化「读 SUM + 写占位行」，杜绝竞态。

    返回值约定：
      - int  —— 成功预占，调用方稍后用 `_finalize_usage_row` 写真实 tokens/status。
      - None —— 没有 Flask 上下文 / 未登录 / 未启用配额（limit<=0）；调用方回退到
        旧的 `_record_usage` 直接 INSERT 路径，保持 MCP 等场景的可观测性。
      - 抛 LLMQuotaExceeded —— 已达上限。
    """
    limit = _daily_token_limit()
    if limit <= 0:
        return None
    try:
        from db import get_db
        from flask import g, has_request_context
        if not has_request_context():
            return None
        user_id = getattr(g, "user_id", None)
        if not user_id:
            return None
        today = datetime.utcnow().strftime("%Y-%m-%d")
        now = datetime.utcnow().isoformat(timespec="seconds")
        rid = getattr(g, "request_id", None)
        db = get_db()
        # SQLite 写锁串行化关键区。前一请求 commit/rollback 之后后一请求才进入，
        # 因此「SUM 读 + 占位行 INSERT」对外是原子的，杜绝并发越线。
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                "SELECT COALESCE(SUM(total_tokens), 0) AS used "
                "FROM llm_usage "
                "WHERE user_id = ? AND substr(created_at, 1, 10) = ? "
                "  AND status IN ('success', 'pending')",
                (user_id, today),
            ).fetchone()
            used = int(row["used"] or 0)
            if used >= limit:
                db.execute("ROLLBACK")
                raise LLMQuotaExceeded(
                    f"今日 LLM 调用已达上限（{used}/{limit} tokens），请明天再试或联系管理员调高额度"
                )
            cur = db.execute(
                """
                INSERT INTO llm_usage
                  (user_id, endpoint, model, prompt_tokens, completion_tokens,
                   total_tokens, cost_usd, request_id, created_at,
                   latency_ms, status, error_reason, provider)
                VALUES (?, ?, ?, 0, 0, 0, 0, ?, ?, 0, 'pending', NULL, ?)
                """,
                (user_id, endpoint, model, rid, now, provider),
            )
            db.execute("COMMIT")
            return int(cur.lastrowid)
        except LLMQuotaExceeded:
            raise
        except Exception:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            raise
    except LLMQuotaExceeded:
        raise
    except Exception as _e:
        logger.debug("LLM 配额预占失败（忽略）：%s", _e)
        return None


def _finalize_usage_row(row_id: int, data: dict | None, *, latency_ms: int,
                        status: str, error_reason: str | None,
                        model: str) -> None:
    """UPDATE 之前 `_reserve_quota_slot` 预占的行：写入真实 tokens / status / cost。"""
    usage = (data or {}).get("usage") or {}
    p_tok = int(usage.get("prompt_tokens") or 0)
    c_tok = int(usage.get("completion_tokens") or 0)
    t_tok = int(usage.get("total_tokens") or (p_tok + c_tok))
    cost_usd = 0.0
    if status == "success" and (p_tok or c_tok):
        try:
            from services.llm_pricing import estimate_cost_usd
            cost_usd = estimate_cost_usd(model, p_tok, c_tok)
        except Exception:  # noqa: BLE001
            cost_usd = 0.0
    try:
        from db import get_db
        db = get_db()
        db.execute(
            "UPDATE llm_usage SET prompt_tokens=?, completion_tokens=?, "
            "total_tokens=?, cost_usd=?, latency_ms=?, status=?, error_reason=? "
            "WHERE id=?",
            (p_tok, c_tok, t_tok, cost_usd, int(latency_ms or 0), status,
             (error_reason or None) and str(error_reason)[:200], row_id),
        )
        db.commit()
    except Exception as e:  # noqa: BLE001
        logger.debug("LLM usage UPDATE 失败（已忽略）：%s", e)


def _record_usage(endpoint: str, model: str, data: dict | None, *,
                  latency_ms: int = 0, status: str = "success",
                  error_reason: str | None = None,
                  provider: str = "openai") -> None:
    """把 LLM 调用结果（成功 / 失败 / 配额）写入 llm_usage 表。

    成功时按 services/llm_pricing 估算 cost_usd；失败时仍记一行（token=0），
    以便 admin 看板能算失败率与各端点 P95 延迟。失败记录由调用方传 status 与
    error_reason；成功记录这两个字段保持 'success' / None。
    """
    usage = (data or {}).get("usage") or {}
    p_tok = int(usage.get("prompt_tokens") or 0)
    c_tok = int(usage.get("completion_tokens") or 0)
    t_tok = int(usage.get("total_tokens") or (p_tok + c_tok))

    cost_usd = 0.0
    if status == "success" and (p_tok or c_tok):
        try:
            from services.llm_pricing import estimate_cost_usd
            cost_usd = estimate_cost_usd(model, p_tok, c_tok)
        except Exception:  # noqa: BLE001
            cost_usd = 0.0

    try:
        from db import get_db
        from flask import g, has_request_context
        user_id = None
        rid = None
        if has_request_context():
            user_id = getattr(g, "user_id", None)
            rid = getattr(g, "request_id", None)
        db = get_db()
        db.execute(
            """
            INSERT INTO llm_usage
              (user_id, endpoint, model, prompt_tokens, completion_tokens,
               total_tokens, cost_usd, request_id, created_at,
               latency_ms, status, error_reason, provider)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, endpoint, model, p_tok, c_tok, t_tok, cost_usd, rid,
                datetime.utcnow().isoformat(timespec="seconds"),
                int(latency_ms or 0), status,
                (error_reason or None) and str(error_reason)[:200],
                provider,
            ),
        )
        db.commit()
    except Exception as e:
        logger.debug("LLM usage 记录失败（已忽略）：%s", e)


def _call_llm(
    messages: list[dict],
    llm: dict | None = None,
    tools: list | None = None,
    tool_choice: str | None = None,
    temperature: float = 0.3,
    timeout: int = 10,
    endpoint: str = "unknown",
) -> dict | None:
    """统一 LLM 调用入口，按 provider 字段 dispatch。

    无论用户配置的是 OpenAI 兼容 / Anthropic / Gemini，provider 内部都会把响应
    转成 OpenAI 兼容的 {choices, usage} 结构，让上层调用代码无需关心厂商差异。
    """
    from services.llm_providers import resolve as _resolve_provider

    llm = llm or {}
    provider_name = (llm.get("provider") or "openai").strip().lower() or "openai"
    api_key = llm.get("apikey") or os.getenv("DEEPSEEK_API_KEY")
    url = llm.get("url") or DEFAULT_LLM_URL
    model = llm.get("model") or DEFAULT_LLM_MODEL

    # 原子预占额度槽位（成功返回 row_id；超额抛；无上下文返回 None 走旧 INSERT 路径）
    slot_id: int | None = None
    try:
        slot_id = _reserve_quota_slot(endpoint, model, provider_name)
    except LLMQuotaExceeded as e:
        logger.warning("LLM quota exceeded endpoint=%s err=%s", endpoint, e)
        _record_usage(endpoint, model, None, status="quota_exceeded",
                      error_reason=str(e), provider=provider_name)
        return {"error": {"message": str(e), "code": "quota_exceeded"}}

    def _log_usage(data, *, latency_ms, status, error_reason, provider):
        if slot_id is not None:
            _finalize_usage_row(slot_id, data, latency_ms=latency_ms,
                                status=status, error_reason=error_reason,
                                model=model)
        else:
            _record_usage(endpoint, model, data, latency_ms=latency_ms,
                          status=status, error_reason=error_reason,
                          provider=provider)

    provider = _resolve_provider(provider_name)
    import time as _time
    t0 = _time.perf_counter()
    try:
        data = provider.call(
            messages=messages, api_key=api_key, url=url, model=model,
            tools=tools, tool_choice=tool_choice,
            temperature=temperature, timeout=timeout,
        )
    except Exception as e:  # noqa: BLE001
        elapsed_ms = int((_time.perf_counter() - t0) * 1000)
        logger.error("LLM 调用失败（provider=%s endpoint=%s latency=%dms）: %s",
                     provider.name, endpoint, elapsed_ms, e)
        _log_usage(None, latency_ms=elapsed_ms, status="error",
                   error_reason=str(e), provider=provider.name)
        return {"error": {"message": str(e) or "调用异常"}}

    elapsed_ms = int((_time.perf_counter() - t0) * 1000)
    if "error" in data:
        err_msg = (data["error"] or {}).get("message", "") if isinstance(data["error"], dict) else str(data["error"])
        # 超时归类为 timeout，便于 admin 看板单独筛
        st = "timeout" if "超时" in err_msg or "timeout" in err_msg.lower() else "error"
        logger.error("LLM API 错误（provider=%s endpoint=%s latency=%dms）：%s",
                     provider.name, endpoint, elapsed_ms, data["error"])
        _log_usage(None, latency_ms=elapsed_ms, status=st,
                   error_reason=err_msg, provider=provider.name)
        return data
    _log_usage(data, latency_ms=elapsed_ms, status="success",
               error_reason=None, provider=provider.name)
    return data


class _Thinking:
    """stream_llm 产出的"模型还在思考"标记(不是文本)。"""
    __slots__ = ()

    def __repr__(self):
        return "THINKING"


THINKING = _Thinking()
_THINKING_EVERY = 2.0   # 推理阶段每隔这么多秒报一次信,不必每个 token 都报


def stream_llm(messages: list[dict], llm: dict | None = None, *,
               temperature: float = 0.5, timeout: int = 60,
               endpoint: str = "unknown", with_thinking: bool = False):
    """流式生成器:逐段 yield 文本增量。

    provider 支持 call_stream 时走真流式;否则退回一次性 _call_llm 后整段 yield
    (Anthropic/Gemini 目前走这条降级路径,体验上仍是"一次到位"但不报错)。
    配额预占 / usage 记录与非流式一致。异常以 yield 一段错误文案收尾,不抛。

    with_thinking=True 时,推理模型出正文之前的"思考"阶段会隔几秒 yield 一次
    THINKING(不是 str,调用方自己判断),用来告诉用户在想、也让连接保持有数据。
    timeout 对流式是"两次收到数据之间最多等多久",不是总时长。
    """
    from services.llm_providers import resolve as _resolve_provider
    import time as _time

    llm = llm or {}
    provider_name = (llm.get("provider") or "openai").strip().lower() or "openai"
    api_key = llm.get("apikey") or os.getenv("DEEPSEEK_API_KEY")
    url = llm.get("url") or DEFAULT_LLM_URL
    model = llm.get("model") or DEFAULT_LLM_MODEL

    slot_id: int | None = None
    try:
        slot_id = _reserve_quota_slot(endpoint, model, provider_name)
    except LLMQuotaExceeded as e:
        logger.warning("LLM(stream) quota exceeded endpoint=%s", endpoint)
        _record_usage(endpoint, model, None, status="quota_exceeded",
                      error_reason=str(e), provider=provider_name)
        yield "⏳ 今日 AI 额度已用完，明天 0 点自动重置。"
        return

    provider = _resolve_provider(provider_name)
    t0 = _time.perf_counter()
    usage: dict = {}
    err: str | None = None
    got_any = False
    last_tick = 0.0

    def _finish(status):
        elapsed = int((_time.perf_counter() - t0) * 1000)
        data = {"usage": usage} if usage else None
        if slot_id is not None:
            _finalize_usage_row(slot_id, data, latency_ms=elapsed, status=status,
                                error_reason=err, model=model)
        else:
            _record_usage(endpoint, model, data, latency_ms=elapsed, status=status,
                          error_reason=err, provider=provider_name)

    stream_fn = getattr(provider, "call_stream", None)
    try:
        if stream_fn is not None:
            for ev in stream_fn(messages=messages, api_key=api_key, url=url,
                                model=model, temperature=temperature, timeout=timeout):
                if "delta" in ev:
                    got_any = True
                    yield ev["delta"]
                elif "reasoning" in ev:
                    now = _time.perf_counter()
                    if with_thinking and now - last_tick >= _THINKING_EVERY:
                        last_tick = now
                        yield THINKING
                elif "usage" in ev:
                    usage = ev["usage"]
                elif "error" in ev:
                    err = ev["error"]
                    break
        else:
            # 降级:非流式一次性调用,整段吐出
            data = provider.call(messages=messages, api_key=api_key, url=url,
                                 model=model, temperature=temperature, timeout=timeout)
            if data and "choices" in data:
                usage = data.get("usage") or {}
                content = data["choices"][0]["message"].get("content") or ""
                got_any = bool(content)
                yield content
            else:
                err = ((data or {}).get("error") or {}).get("message") or "无响应"
    except Exception as e:  # noqa: BLE001
        logger.exception("stream_llm 异常 endpoint=%s", endpoint)
        err = str(e)

    if err and not got_any:
        yield f"\n⚠️ 生成失败：{err}"
    _finish("success" if (got_any and not err) else ("error" if err else "success"))


def call_llm_intent(message: str, llm: dict | None = None, finance_tools: list | None = None,
                    extra_system: str | None = None, timeout: int = 10) -> dict | None:
    """意图识别（带工具调用）。extra_system 可注入用户长期画像等上下文。

    timeout 默认 10s(纯文字聊天输入短、够用);图片识别把整段 OCR 文本转记账时
    内容长得多,调用方应显式传更长的超时。
    """
    today_str = datetime.now().strftime("%Y-%m-%d")
    messages = [
        {"role": "system", "content": f"今天是 {today_str}。你是智能财务助手，根据用户输入调用合适的工具完成记账操作。用户有多个操作时可同时调用多个工具。闲聊时不调用工具。"},
    ]
    if extra_system:
        messages.append({"role": "system", "content": extra_system})
    messages.append({"role": "user", "content": message})
    return _call_llm(
        messages, llm=llm, tools=finance_tools, tool_choice="auto", temperature=0.3,
        timeout=timeout, endpoint="chat.intent",
    )


def _summary_messages(user_msg: str, handler_result: str, llm: dict | None) -> list[dict]:
    llm = llm or {}
    persona = llm.get("persona") or DEFAULT_PERSONA
    summary_prompt = (
        f"你是{persona}，你的名字叫Anon。请根据用户的操作结果进行总结和建议。\n"
        f"用户输入：{user_msg}\n"
        f"系统执行结果：{handler_result}\n"
        "请用自然语言总结这次操作及执行结果，并提出简短合理的建议（50字以内）,不要添加不必要的格式化符号。\n"
        "当系统执行结果涉及具体数值时，必须保留全部数值，严禁省略！\n"
        "涉及总额（总支出、总收入、结余）时，一律使用系统执行结果里直接给出的总额；排行只列了前几名，严禁把排行里的分类金额相加当作总额！\n"
        "回复尽量人性化且风趣。\n"
        "不要做()括起来的额外回复。\n"
        "如果用户此次操作为本月消费分析请求，给出消费行为详细分析及评分，此时不限制回答字数，必须分别分析当月消费和总体消费，严禁混淆分析！"
    )
    return [
        {"role": "system", "content": "你是一个善于总结和分析的财务顾问。"},
        {"role": "user", "content": summary_prompt},
    ]


def call_llm_summary(user_msg: str, handler_result: str, llm: dict | None = None) -> str:
    """操作结果总结"""
    messages = _summary_messages(user_msg, handler_result, llm)
    # 聊天页「本月分析 / 推荐预算 / 预算余额 / 存钱建议」都走这里:先调工具查账,
    # 再让模型写分析。本月分析要求"不限字数的详细分析",原来写死 30s,
    # 慢一点的模型(尤其带推理的)还没写完就被判超时。和其它长生成一样用 LLM_TIMEOUT_LONG。
    # 注意这是同步请求:Nginx 的 proxy_read_timeout、Cloudflare 的 100s 上限也会卡住它。
    result = _call_llm(messages, llm=llm, timeout=LLM_TIMEOUT_LONG, endpoint="chat.summary")
    if result and "choices" in result:
        return result["choices"][0]["message"]["content"]
    if result and "error" in result:
        logger.error("DeepSeek API error: %s", result["error"])
        return "❌ 分析失败：" + result["error"].get("message", "未知错误")
    return "⚠️ 暂时无法获取 AI 总结，请稍后重试"


def stream_llm_summary(user_msg: str, handler_result: str, llm: dict | None = None):
    """call_llm_summary 的流式版:同一套提示词,逐段 yield(含 THINKING 标记)。"""
    yield from stream_llm(_summary_messages(user_msg, handler_result, llm), llm=llm,
                          temperature=0.3, timeout=LLM_TIMEOUT_LONG,
                          endpoint="chat.summary", with_thinking=True)


def _chat_messages(history: list[dict], llm: dict | None,
                   extra_system: str | None) -> list[dict]:
    llm = llm or {}
    persona = llm.get("persona") or DEFAULT_PERSONA
    prompt = (
        f"你是{persona}，你的名字叫Anon。可以和用户闲聊，并在合适的时候提醒保持良好的记账习惯。\n"
        "回答控制在50字以内。"
    )
    messages = [{"role": "system", "content": prompt}]
    if extra_system:
        messages.append({"role": "system", "content": extra_system})
    messages += history[-10:]
    return messages


def call_llm_chat(history: list[dict], llm: dict | None = None,
                  extra_system: str | None = None) -> str:
    """当用户没有执行记账相关操作时，与其闲聊。"""
    messages = _chat_messages(history, llm, extra_system)
    result = _call_llm(messages, llm=llm, timeout=10, endpoint="chat.freeform")
    if result and "choices" in result:
        return result["choices"][0]["message"]["content"]
    return "⚠️ 暂时无法回复"


def stream_llm_chat(history: list[dict], llm: dict | None = None,
                    extra_system: str | None = None):
    """call_llm_chat 的流式版。闲聊回复本来就短,不报 THINKING。"""
    yield from stream_llm(_chat_messages(history, llm, extra_system), llm=llm,
                          temperature=0.3, timeout=30, endpoint="chat.freeform")


def call_llm_budget_advice(prompt: str, llm: dict | None = None) -> str:
    """预算建议 LLM 调用（供 handlers.py 使用）"""
    messages = [{"role": "user", "content": prompt}]
    result = _call_llm(messages, llm=llm, temperature=0.5, timeout=60, endpoint="budget.advice")
    if result is None:
        raise RuntimeError("预算推荐 API 调用失败")
    if "choices" not in result:
        raise RuntimeError(f"预算推荐 API 响应异常：{result.get('error', result)}")
    return result["choices"][0]["message"]["content"]


# ===== 投资顾问相关 =====

def call_llm_rebalance_suggest(risk_level: str | None, types: list[dict],
                                by_type: list[dict], llm: dict | None = None) -> dict | None:
    """再平衡：LLM 根据当前持仓 + 风险等级生成每个类型的目标占比 + 一句理由。

    返回 {"targets": {name: pct}, "rationale": str} 或 None（失败时）。
    """
    import json as _json
    import re as _re
    from prompts.investment import REBALANCE_SUGGEST_SYSTEM, build_rebalance_prompt

    messages = [
        {"role": "system", "content": REBALANCE_SUGGEST_SYSTEM},
        {"role": "user", "content": build_rebalance_prompt(risk_level, types, by_type)},
    ]
    result = _call_llm(messages, llm=llm, temperature=0.3, timeout=30, endpoint="invest.rebalance")
    if not result or "choices" not in result:
        return None
    content = (result["choices"][0]["message"]["content"] or "").strip()
    parsed = None
    try:
        parsed = _json.loads(content)
    except _json.JSONDecodeError:
        m = _re.search(r"\{[\s\S]*\}", content)
        if m:
            try:
                parsed = _json.loads(m.group(0))
            except _json.JSONDecodeError:
                parsed = None
    if not isinstance(parsed, dict) or "targets" not in parsed:
        return None
    targets = parsed.get("targets") or {}
    if not isinstance(targets, dict):
        return None
    clean: dict[str, float] = {}
    for k, v in targets.items():
        try:
            clean[str(k)] = max(0.0, float(v))
        except (TypeError, ValueError):
            continue
    # 归一化到总和 100
    total = sum(clean.values())
    if total > 0 and abs(total - 100) > 0.5:
        clean = {k: round(v / total * 100, 1) for k, v in clean.items()}
    return {
        "targets": clean,
        "rationale": str(parsed.get("rationale") or "").strip(),
    }


def _portfolio_messages(allocation, drift, returns, risk_level, holdings) -> list[dict]:
    from prompts.investment import PORTFOLIO_ANALYST_SYSTEM, build_portfolio_analyst_prompt
    return [
        {"role": "system", "content": PORTFOLIO_ANALYST_SYSTEM},
        {"role": "user", "content": build_portfolio_analyst_prompt(
            allocation, drift, returns, risk_level, holdings=holdings,
        )},
    ]


def stream_portfolio_advice(allocation: dict, drift: list[dict], returns: dict,
                            risk_level: str | None = None, llm: dict | None = None,
                            holdings: list[dict] | None = None):
    """一键诊断持仓的流式版:同一套提示词,末尾附免责声明。"""
    from prompts.investment import DISCLAIMER
    yield from stream_llm(_portfolio_messages(allocation, drift, returns, risk_level, holdings),
                          llm=llm, temperature=0.4, timeout=LLM_TIMEOUT_LONG,
                          endpoint="invest.portfolio_advice", with_thinking=True)
    yield DISCLAIMER


def call_llm_portfolio_advice(allocation: dict, drift: list[dict], returns: dict,
                              risk_level: str | None = None, llm: dict | None = None,
                              holdings: list[dict] | None = None) -> str:
    """Portfolio Analyst：输入持仓 + 漂移 + 回报 + 单品种明细，输出诊断与行动项。"""
    from prompts.investment import DISCLAIMER
    messages = _portfolio_messages(allocation, drift, returns, risk_level, holdings)
    result = _call_llm(messages, llm=llm, temperature=0.4, timeout=60, endpoint="invest.portfolio_advice")
    if result and "choices" in result:
        return result["choices"][0]["message"]["content"] + DISCLAIMER
    if result and "error" in result:
        return f"⚠️ 投资分析失败：{result['error'].get('message', '未知错误')}" + DISCLAIMER
    return "⚠️ 暂时无法获取投资分析，请稍后再试。" + DISCLAIMER


def call_llm_goal_plan(goal: dict, plan: dict, llm: dict | None = None) -> str:
    """Goal Coach：输入目标 + 三档方案，输出 Markdown 表格与建议。"""
    from prompts.investment import GOAL_COACH_SYSTEM, build_goal_coach_prompt, DISCLAIMER
    messages = [
        {"role": "system", "content": GOAL_COACH_SYSTEM},
        {"role": "user", "content": build_goal_coach_prompt(goal, plan)},
    ]
    result = _call_llm(messages, llm=llm, temperature=0.4, timeout=60, endpoint="invest.goal_plan")
    if result and "choices" in result:
        return result["choices"][0]["message"]["content"] + DISCLAIMER
    if result and "error" in result:
        return f"⚠️ 目标方案生成失败：{result['error'].get('message', '未知错误')}" + DISCLAIMER
    return "⚠️ 暂时无法生成目标方案，请稍后再试。" + DISCLAIMER


RISK_THRESHOLDS = {
    "conservative": (5, 10),
    "balanced":     (11, 18),
    "aggressive":   (19, 25),
}
RISK_MAX_SCORE = 25


def _level_from_score(score: int) -> str:
    if score <= RISK_THRESHOLDS["conservative"][1]:
        return "conservative"
    if score <= RISK_THRESHOLDS["balanced"][1]:
        return "balanced"
    return "aggressive"


def call_llm_risk_questionnaire(answers: dict, llm: dict | None = None) -> dict:
    """Risk Questionnaire：输入答案，输出 {score, level, summary, thresholds, max_score}。

    任何解析失败都会回退到本地打分，保证接口稳定。
    """
    import json as _json
    import re as _re
    from prompts.investment import (
        RISK_QUIZ_SYSTEM, RISK_QUIZ_QUESTIONS, build_risk_quiz_prompt,
    )

    # 先本地算分兜底
    try:
        score = sum(int(answers.get(q["id"], 0)) for q in RISK_QUIZ_QUESTIONS)
    except (TypeError, ValueError):
        score = 0
    fallback_level = _level_from_score(score)

    messages = [
        {"role": "system", "content": RISK_QUIZ_SYSTEM},
        {"role": "user", "content": build_risk_quiz_prompt(answers)},
    ]
    result = _call_llm(messages, llm=llm, temperature=0.2, timeout=20, endpoint="invest.risk_quiz")
    content = ""
    if result and "choices" in result:
        content = result["choices"][0]["message"]["content"] or ""

    parsed = None
    if content:
        try:
            parsed = _json.loads(content)
        except (_json.JSONDecodeError, TypeError):
            m = _re.search(r"\{[\s\S]*\}", content)
            if m:
                try:
                    parsed = _json.loads(m.group(0))
                except _json.JSONDecodeError:
                    parsed = None

    meta = {
        "thresholds": {k: list(v) for k, v in RISK_THRESHOLDS.items()},
        "max_score": RISK_MAX_SCORE,
    }
    if isinstance(parsed, dict) and parsed.get("level") in {"conservative", "balanced", "aggressive"}:
        return {
            "score": int(parsed.get("score") or score),
            "level": parsed["level"],
            "summary": str(parsed.get("summary") or ""),
            **meta,
        }

    return {
        "score": score,
        "level": fallback_level,
        "summary": "根据你的答题得分，我们给出了默认级别（LLM 解析失败时的本地兜底结果）。",
        **meta,
    }


def call_llm_categorize(note: str, candidates: list[str], llm: dict | None = None) -> str | None:
    """从候选分类中挑出最匹配的一个。temperature=0 提高一致性，最坏返回 None。"""
    if not candidates:
        return None
    cand_str = "/".join(candidates)
    messages = [
        {"role": "system", "content": (
            "你是一名记账分类助手。根据用户的备注内容，从候选分类中精确选择一个最匹配的分类。\n"
            f"候选分类（必须严格从中选择，不能新创建）：{cand_str}\n"
            "仅输出该分类名，不要解释，不要标点，不要 Markdown。\n"
            "如果备注与所有分类都明显不相关，输出 NONE。"
        )},
        {"role": "user", "content": f"备注：{note}"},
    ]
    result = _call_llm(messages, llm=llm, temperature=0.0, timeout=10, endpoint="smart.categorize")
    if not result or "choices" not in result:
        return None
    raw = (result["choices"][0]["message"]["content"] or "").strip()
    raw = raw.strip("「」\"'`. \n")
    if raw == "NONE" or raw not in candidates:
        return None
    return raw


def call_llm_monthly_report(insights: dict, llm: dict | None = None) -> str:
    """生成 Markdown 月度报告。"""
    import json as _json
    period = insights.get("period")
    today_str = datetime.now().strftime("%Y-%m-%d")
    system = (
        "你是一名个人财务顾问。基于以下结构化数据生成中文 Markdown 月度报告。\n"
        f"今天日期是 {today_str}。不要在报告中自行写『生成时间』『报告日期』等字段，"
        "系统会在外层卡片展示时间戳。\n"
        "格式要求：\n"
        "1. 一级标题：「{period} 月度报告」\n"
        "2. 二级章节：① 概览 ② 支出明细 ③ 收入明细 ④ 预算执行 ⑤ 异常提醒 "
        "⑥ 资产与投资 ⑦ 下月建议\n"
        "3. 数字一律保留两位小数，表格用 Markdown 表格语法。\n"
        "4. 概览段必须明确给出净结余金额并指出是结余还是赤字；若有投资组合，\n"
        "   在概览中补充『净资产/总市值=XX，累计浮盈=XX』一句。\n"
        "5. 异常提醒只列举提供的数据，不要编造。\n"
        "6. 「资产与投资」章节要求：\n"
        "   - 若 portfolio.has_portfolio 为 false，写『尚未录入资产，建议从一笔基金或定存开始建立投资档案。』\n"
        "   - 否则列出：总市值 / 总成本 / 累计盈亏金额 + 百分比；类型分布（表格）；"
        "前 5 持仓（表格含名称/持仓/成本价/现值/盈亏%）；重点点评 1-2 只偏离较大的持仓。\n"
        "   - 若 goals 非空，追加『理财目标进度』子表格（名称/目标/已完成/进度%/截止）。\n"
        "7. 下月建议给 3 条具体可执行的行动项；如果有投资组合，至少 1 条涉及资产配置或目标储蓄。\n"
        "8. 不要使用 `---` 或 `***` 等水平分隔线，章节之间用空行和二级标题自然分隔。\n"
        "9. 禁止编造未提供的市场数据或预测价格；金额一律引用输入 JSON。\n"
    ).replace("{period}", str(period))
    user_msg = "数据如下：\n```json\n" + _json.dumps(insights, ensure_ascii=False, indent=2) + "\n```"
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_msg},
    ]
    # 月报 LLM 输出量大（7 章节 + 表格 + 列表），DeepSeek/SiliconFlow 经常 90~150s。
    # 异步路径下不会阻塞 worker，单次给到 180s；超时后再延长重试一次。
    result = _call_llm(messages, llm=llm, temperature=0.5, timeout=180,
                       endpoint="smart.monthly_report")
    if not result or (isinstance(result, dict) and "error" in result):
        err_msg = (result or {}).get("error", {}).get("message", "")
        if "超时" in err_msg or "timeout" in err_msg.lower():
            logger.warning("monthly_report 首次超时，延长 timeout 重试一次")
            result = _call_llm(messages, llm=llm, temperature=0.5, timeout=240,
                               endpoint="smart.monthly_report")
    if result and "choices" in result:
        return result["choices"][0]["message"]["content"]
    return f"# {period} 月度报告\n\n⚠️ 生成失败，请稍后重试。"


def call_llm_profile_extract(history: list[dict], old_facts: dict | None = None,
                             llm: dict | None = None) -> dict | None:
    """从最近对话中提取/合并用户长期事实。返回严格 JSON 字典或 None。"""
    import json as _json
    import re as _re
    snippets = "\n".join(
        f"{m.get('role', '?')}: {(m.get('content') or '')[:200]}" for m in history[-30:]
    )
    old_str = _json.dumps(old_facts or {}, ensure_ascii=False)
    messages = [
        {"role": "system", "content": (
            "你是一名画像构建助手。基于用户与 AI 的对话片段，提取/合并用户的长期事实信息。\n"
            "输出必须是严格 JSON：{\"facts\": {\"income_band\": str|null, \"family_size\": int|null,"
            " \"mortgage\": float|null, \"goals\": [str], \"preferences\": [str], \"risk_tolerance\": str|null}}\n"
            "保留旧 facts 中已有的字段（除非对话中明确推翻）。不能编造。"
        )},
        {"role": "user", "content": f"旧 facts：{old_str}\n\n最近对话片段：\n{snippets}"},
    ]
    result = _call_llm(messages, llm=llm, temperature=0.2, timeout=20, endpoint="smart.profile")
    if not result or "choices" not in result:
        return None
    content = (result["choices"][0]["message"]["content"] or "").strip()
    try:
        return _json.loads(content)
    except _json.JSONDecodeError:
        m = _re.search(r"\{[\s\S]*\}", content)
        if not m:
            return None
        try:
            return _json.loads(m.group(0))
        except _json.JSONDecodeError:
            return None


def _advisor_messages(history: list[dict], context: dict | None):
    import json as _json
    from prompts.investment import ADVISOR_CHAT_SYSTEM
    ctx_msg = ""
    if context:
        ctx_msg = "\n\n当前用户数据摘要：\n```json\n" + _json.dumps(context, ensure_ascii=False) + "\n```"
    return [{"role": "system", "content": ADVISOR_CHAT_SYSTEM + ctx_msg}] + history[-10:]


def stream_advisor_chat(history: list[dict], context: dict | None = None, llm: dict | None = None):
    """投资顾问对话的流式版:逐段 yield 文本增量,末尾附免责声明。"""
    from prompts.investment import DISCLAIMER
    messages = _advisor_messages(history, context)
    yield from stream_llm(messages, llm=llm, temperature=0.5, timeout=LLM_TIMEOUT_LONG,
                          endpoint="invest.advisor_chat", with_thinking=True)
    yield DISCLAIMER


def call_llm_advisor_chat(history: list[dict], context: dict | None = None, llm: dict | None = None) -> str:
    """投资顾问对话：在 system 中注入用户资产/目标摘要，再接 history。"""
    from prompts.investment import DISCLAIMER
    messages = _advisor_messages(history, context)
    result = _call_llm(messages, llm=llm, temperature=0.5, timeout=30, endpoint="invest.advisor_chat")
    if result and "choices" in result:
        return result["choices"][0]["message"]["content"] + DISCLAIMER
    if result and "error" in result:
        return f"⚠️ 顾问服务失败：{result['error'].get('message', '未知错误')}" + DISCLAIMER
    return "⚠️ 暂时无法回复，请稍后再试。" + DISCLAIMER
