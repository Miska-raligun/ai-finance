"""全部配置项都在这一个文件里。

* 这里只**声明**每一项:名字、类型、默认值、说明。
* 要改值,写到 backend/.env(或进程环境变量),**不要改这个文件**——
  服务器上改代码会让下次 git pull 冲突,改 .env 不会。
* 代码里一律 `import config` 然后 `config.XXX` 取值。取值时才读环境变量,
  所以运行中(测试里)改环境变量也能生效。

查看当前生效的配置(密钥打码):   python config.py
取单个值(部署脚本用):            python config.py DEPLOY_BRANCH
新建 .env(随机 SECRET_KEY):       python config.py --init-env
打印 .env 模板:                    python config.py --env-template
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")


def _bool(v: str) -> bool:
    return v.strip().lower() not in ("0", "false", "no", "off", "")


def _list(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


@dataclass(frozen=True)
class Setting:
    default: Any
    cast: Callable[[str], Any]
    doc: str
    secret: bool = False


_S = Setting
_SETTINGS: dict[str, Setting] = {
    # ── 基础 ──────────────────────────────────────────────────────────
    "SECRET_KEY": _S("", str, "Flask 会话密钥,必填(openssl rand -hex 32)", secret=True),
    "DB_FILE": _S(str(BACKEND_DIR / "records.db"), str, "SQLite 数据库文件路径"),
    "LOG_DIR": _S(str(BACKEND_DIR / "logs"), str, "日志目录"),
    "LOG_LEVEL": _S("INFO", str.upper, "日志级别"),
    "ALLOWED_ORIGINS": _S(["http://localhost:5173", "http://127.0.0.1:5173"], _list,
                          "允许携带 cookie 跨域的来源,逗号分隔"),
    "SESSION_COOKIE_SECURE": _S(False, _bool, "站点走 HTTPS 时设 1"),
    "MAX_CONTENT_LENGTH_MB": _S(8, int, "单个请求体上限(MB,含上传图片)"),
    "CONTENT_SECURITY_POLICY": _S("", str, "自定义 CSP;留空用内置的默认策略"),
    "CSRF_ENABLED": _S(True, _bool, "CSRF 校验开关,生产保持 1"),
    "INITIAL_ADMIN_PASSWORD": _S("", str, "首次启动时 admin 的密码;留空随机生成", secret=True),
    "LLM_SECRET_SALT": _S("ai-finance-llm-config", str,
                          "加密用户 API key 的派生盐,启用后不可再改", secret=True),

    # ── AI(系统默认模型:用户没在设置里填自己的 key 时用这个)──────────
    "DEFAULT_LLM_PROVIDER": _S("openai", str.lower, "openai(含所有 OpenAI 兼容服务)/ anthropic / gemini"),
    "DEFAULT_LLM_URL": _S("https://api.siliconflow.cn/v1/chat/completions", str, "默认模型的接口地址"),
    "DEFAULT_LLM_MODEL": _S("deepseek-ai/DeepSeek-V4-Pro", str, "默认模型名"),
    "DEEPSEEK_API_KEY": _S("", str, "默认模型的 API key(名字沿用旧的)", secret=True),
    "DEFAULT_PERSONA": _S("一个有点傲娇的财务顾问", str, "Anon 的默认人设(只影响语气)"),
    "LLM_TIMEOUT_LONG": _S(300, int, "生成类调用的超时(秒);流式时是两次收到数据之间的上限"),
    "LLM_TIMEOUT_SHORT": _S(15, int, "分类、小贴士、短文案这类短调用的超时(秒),超时就用本地兜底"),
    "LLM_DAILY_TOKEN_LIMIT": _S(200_000, int, "每个用户每天的 token 上限;0 表示不限"),
    "AGENT_MAX_ROUNDS": _S(5, int, "聊天助手一次回答里最多调几轮工具"),
    "CHAT_HISTORY_TURNS": _S(12, int, "聊天助手带上最近多少条历史消息"),

    # ── 后台任务 ──────────────────────────────────────────────────────
    "AI_JOB_WORKERS": _S(4, int, "后台 AI 任务的并发数(聊天、图片识别、月报、体检、行程都在这一个池里)"),

    # ── 安全中间件 ───────────────────────────────────────────────────
    "WAF_ENABLED": _S(True, _bool, "安全中间件总开关"),
    "WAF_LLM_URL": _S("https://api.siliconflow.cn/v1/chat/completions", str, "安全判定用的模型接口"),
    "WAF_LLM_MODEL": _S("deepseek-ai/DeepSeek-V4-Pro", str, "安全判定用的模型"),
    "DEEPSEEK_API_KEY_WAF": _S("", str, "安全判定用的 key;留空则不做 AI 判定,只做频率/扫描封禁",
                               secret=True),
    "WAF_LLM_TIMEOUT": _S(10, int, "安全判定的超时(秒),超时按放行处理"),
    "WAF_WHITELIST": _S(["/login", "/chat", "/ledger", "/admin", "/home", "/travel", "/investment",
                         "/reports", "/s/", "/assets/",
                         "/api/me", "/api/login", "/api/logout", "/api/chat", "/api/register",
                         "/api/captcha", "/api/categories", "/api/income", "/api/records",
                         "/api/stats", "/api/budgets", "/api/llm_config", "/api/heartbeat",
                         "/api/users", "/api/investment", "/api/reports", "/api/profile",
                         "/api/export", "/api/admin", "/api/recurring", "/api/receipts",
                         "/api/anon", "/api/decide", "/api/checkup", "/api/trips",
                         "/api/public", "/api/ai-jobs", "/api/tokens"],
                        _list, "不经安全判定、不计频率的路径前缀,逗号分隔"),
    "WAF_RATE_LIMIT": _S(60, int, "非白名单路径:窗口内每个 IP 最多请求数,超过即封"),
    "WAF_RATE_WINDOW": _S(60, int, "上面那个窗口的长度(秒)"),
    "WAF_404_LIMIT": _S(8, int, "窗口内每个 IP 最多 404 次数,超过视为扫描并封禁"),
    "WAF_404_WINDOW": _S(60, int, "404 窗口长度(秒)"),
    "WAF_BLOCK_LIMIT": _S(3, int, "AI 判定连续拦截几次后封禁"),
    "WAF_BAN_SECONDS": _S(3600, int, "封禁时长(秒)"),

    # ── 接口限流(按用户,未登录按 IP)。值是 JSON 对象,端点名 → 规则 ──────
    "RATE_LIMITS": _S({
        "chat.chat_async": "60/minute",
        "chat.chat_image": "10/minute",
        "chat.commit_record": "120/minute",
        "investment.submit_risk_quiz": "10/minute",
        "reports.api_generate_report": "5/minute",
        "reports.api_recap": "20/minute",
        "checkup.api_compute": "10/minute",
        "travel_ai.ai_generate": "5/minute",
        "travel_ai.ai_extract": "20/minute",
        "travel_ai.ai_fill_days": "5/minute",
        "travel_ai.ai_fill_spots": "5/minute",
        "travel_ai.ai_block": "30/minute",
        "tokens.create_token": "10/minute",
    }, json.loads, "各接口的限流规则(JSON)"),

    # ── MCP 服务 ─────────────────────────────────────────────────────
    "MCP_PORT": _S(5001, int, "记账 MCP 服务端口"),
    "MCP_HOST": _S("0.0.0.0", str,
                   "MCP 服务监听地址;用 Nginx 走 HTTPS 转发时改成 127.0.0.1,别让 5001 直接暴露"),
    "MCP_PUBLIC_URL": _S("", str,
                         "MCP 对外的站点地址(如 https://example.com),MCP 地址就是 <它>/mcp;"
                         "在网页「🔑 令牌」里显示给用户"),
    "MINIMAX_MCP_PORT": _S(5002, int, "图片识别 MCP 服务端口"),
    "MINIMAX_API_KEY": _S("", str, "MiniMax 图片识别的 key", secret=True),
    "MINIMAX_API_HOST": _S("https://api.minimaxi.com", str, "MiniMax 接口地址"),

    # ── 部署(deploy.sh 读这些)────────────────────────────────────────
    "DEPLOY_BRANCH": _S("main", str, "部署哪个分支"),
    "DEPLOY_SERVICES": _S(["jzflask", "ai-finance-mcp", "ai-finance-minimax-mcp"], _list,
                          "部署后要重启的 systemd 服务,逗号分隔;不存在的会跳过"),
    "DEPLOY_HEALTH_URL": _S("http://127.0.0.1:5000/api/heartbeat", str, "部署后检查的健康地址"),
    "DEPLOY_FRONTEND": _S("download", str,
                          "前端怎么来:download = 下载 CI 为这个提交构建好的包(默认,服务器不用装 Node);"
                          "build = 在服务器上构建"),
    "DEPLOY_DIST_URL": _S("", str,
                          "前端包的下载地址,{sha} 换成提交号;留空 = origin 仓库的 frontend-builds 发布页"),
    "DEPLOY_DIST_WAIT": _S(900, int, "刚推送时云端可能还在构建,最多等几秒"),
    "DEPLOY_KEEP_ASSETS_DAYS": _S(14, int,
                                  "前端旧版本静态文件保留天数(部署前打开的页面还能加载)"),
    "BACKUP_DIR": _S(str(BACKEND_DIR / "logs" / "backups"), str, "数据库备份目录"),
    "BACKUP_KEEP": _S(14, int, "数据库备份保留份数"),
    "PIP_INDEX_URL": _S("", str, "pip 镜像地址;留空用官方 PyPI(服务器访问 PyPI 慢时再填)"),
    "NPM_REGISTRY": _S("", str, "npm 镜像地址;留空用官方源(只有 DEPLOY_FRONTEND=build 时用到)"),
}

# 新部署时 .env 里必须填的项(其余都有能用的默认值)
_REQUIRED = ("SECRET_KEY", "DEEPSEEK_API_KEY")


def __getattr__(name: str) -> Any:
    """config.XXX:有环境变量用环境变量(按类型转换),否则用默认值。"""
    try:
        s = _SETTINGS[name]
    except KeyError:
        raise AttributeError(f"config 里没有配置项 {name}") from None
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return s.default
    try:
        return s.cast(raw)
    except (ValueError, TypeError) as e:
        raise ValueError(f"配置项 {name}={raw!r} 格式不对:{e}") from None


def names() -> list[str]:
    return list(_SETTINGS)


def describe() -> list[tuple[str, str, str]]:
    """(名字, 当前值, 说明);密钥只显示是否已设置。"""
    out = []
    for name, s in _SETTINGS.items():
        val = __getattr__(name)
        if s.secret:
            shown = "(已设置)" if val else "(未设置)"
        elif isinstance(val, (list, dict)):
            shown = json.dumps(val, ensure_ascii=False) if isinstance(val, dict) else ",".join(val)
        else:
            shown = str(val)
        out.append((name, shown, s.doc))
    return out


def _env_value(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, list):
        return ",".join(v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def env_template(secret_key: str = "") -> str:
    """.env 模板:必填项放最前面,其余注释掉并写上默认值,要改哪项去掉 # 即可。"""
    lines = ["# 本文件由 `python config.py --init-env` 生成。每一项的含义见 backend/config.py。",
             "# 只写要改的项;没写的用默认值。改完重启服务生效。", "",
             "# ── 必填 ──"]
    for name in _REQUIRED:
        lines += [f"# {_SETTINGS[name].doc}",
                  f"{name}={secret_key if name == 'SECRET_KEY' else ''}"]
    lines += ["", "# ── 可选(去掉行首 # 再改)──"]
    for name, s in _SETTINGS.items():
        if name in _REQUIRED:
            continue
        default = "" if s.secret else _env_value(s.default)
        if name in ("DB_FILE", "LOG_DIR", "BACKUP_DIR"):
            default = ""     # 默认值是本机绝对路径,别写死进模板
        lines += [f"# {s.doc}", f"# {name}={default}"]
    return "\n".join(lines) + "\n"


def init_env(path: Path = BACKEND_DIR / ".env") -> bool:
    """.env 不存在就按模板建一个(随机生成 SECRET_KEY);已存在什么也不做。"""
    if path.exists():
        return False
    import secrets
    path.write_text(env_template(secrets.token_hex(32)), encoding="utf-8")
    path.chmod(0o600)
    return True


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--env-template"]:
        print(env_template(), end="")
    elif args == ["--init-env"]:
        created = init_env()
        print(f"已创建 {BACKEND_DIR / '.env'}(SECRET_KEY 已随机生成),请填写 DEEPSEEK_API_KEY"
              if created else f"{BACKEND_DIR / '.env'} 已存在,未改动")
    elif args == ["--missing"]:
        # 部署脚本用:列出还没填的必填项
        print(" ".join(n for n in _REQUIRED if not __getattr__(n)))
    elif args:
        v = __getattr__(args[0])
        print(" ".join(v) if isinstance(v, list) else _env_value(v))
    else:
        for n, v, d in describe():
            print(f"{n:28} {v[:60]:60}  # {d}")
