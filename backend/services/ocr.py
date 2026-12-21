"""图片识别:通过 MCP 协议调用 MiniMax 的 understand_image(minimax_mcp_server.py)。

聊天里上传的小票、账单、持仓截图都走这里,先变成文字,再交给聊天助手处理。
"""
from __future__ import annotations

import asyncio
import logging
import threading

import config

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10MB
_MIME_TO_EXT = {"image/jpeg": "jpeg", "image/png": "png", "image/webp": "webp"}

PROMPTS = {
    "ledger": "请识别这张图片中的消费或收入信息，包括金额、商品名称/服务、商家、日期等。"
              "如果是账单或小票，请逐条列出每一项的金额和名称。",
    "invest": "请识别这张图片中的投资或理财信息：资产名称、代码、持仓数量、成本、当前市值、"
              "收益，或理财目标的名称、目标金额、截止日期等。逐条列出。",
}

# MCP 客户端是 async 的,放在一个常驻事件循环里跑;第一次用到才启动
_loop: asyncio.AbstractEventLoop | None = None
_loop_lock = threading.Lock()


def _event_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _loop_lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, name="ocr-loop", daemon=True).start()
        return _loop


async def _recognize_async(image_b64: str, mime_type: str, prompt: str) -> str:
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    url = f"http://localhost:{config.MINIMAX_MCP_PORT}/sse"
    data_url = f"data:image/{_MIME_TO_EXT.get(mime_type, 'jpeg')};base64,{image_b64}"
    async with sse_client(url) as (read, write):
        async with ClientSession(read, write) as sess:
            await sess.initialize()
            result = await sess.call_tool("understand_image",
                                          {"prompt": prompt, "image_source": data_url})
            return result.content[0].text


try:
    _Group = BaseExceptionGroup
except NameError:          # Python 3.10 没有;anyio 那时用自己的 ExceptionGroup
    _Group = ()


def _explain(e: BaseException) -> str:
    """把底层异常翻译成能看懂的原因。anyio 常把真实异常包在 ExceptionGroup 里。"""
    while isinstance(e, _Group) and e.exceptions:
        e = e.exceptions[0]
    name = type(e).__name__
    if isinstance(e, (ConnectionError, OSError)) or "Connect" in name:
        return (f"无法连接图片识别服务（localhost:{config.MINIMAX_MCP_PORT}）。"
                "请检查 minimax-mcp 服务是否在运行。")
    return f"图片识别服务异常（{name}），请稍后重试或手动输入。"


def recognize_image(image_b64: str, mime_type: str,
                    channel: str = "ledger") -> tuple[str | None, str | None]:
    """返回 (识别出的文字, 错误原因);失败时文字为 None,原因是一句能给用户看的话。"""
    try:
        future = asyncio.run_coroutine_threadsafe(
            _recognize_async(image_b64, mime_type, PROMPTS.get(channel, PROMPTS["ledger"])),
            _event_loop())
        text = future.result(timeout=config.LLM_TIMEOUT_LONG)
        return (text, None) if text else (None, "识别服务返回了空结果，请重试。")
    except TimeoutError:
        logger.warning("图片识别超时(>%ss)", config.LLM_TIMEOUT_LONG)
        return None, "图片识别超时，服务可能繁忙，请稍后重试。"
    except Exception as e:  # noqa: BLE001
        logger.exception("图片识别失败(mime=%s)", mime_type)
        return None, _explain(e)
