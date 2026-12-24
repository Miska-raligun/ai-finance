"""接入令牌管理(网页里用):列出、创建、吊销。

创建要再输一次登录密码:就算登录状态被别人拿到,也不能悄悄签一个长期有效的令牌。
输错密码和登录失败共用同一个按 IP 的次数限制。
"""
from flask import Blueprint, g, jsonify, request
from werkzeug.security import check_password_hash

import config
from auth import clear_attempts, login_allowed, login_required, record_failure
from db import get_db
from services import api_tokens

tokens_bp = Blueprint("tokens", __name__)


def _mcp_url() -> str:
    """给用户看的 MCP 地址:配了对外地址用它,否则提示用 服务器IP:端口。"""
    base = config.MCP_PUBLIC_URL.rstrip("/")
    return f"{base}/mcp" if base else f"http://<服务器地址>:{config.MCP_PORT}/mcp"


@tokens_bp.route("/api/tokens", methods=["GET"])
@login_required
def list_tokens():
    return jsonify({"items": api_tokens.list_for(g.user_id), "mcp_url": _mcp_url()})


@tokens_bp.route("/api/tokens", methods=["POST"])
@login_required
def create_token():
    """body: {name, scope: read|write, expires_days: 30|90|365|0, password}"""
    data = request.get_json(silent=True) or {}
    ip = request.headers.get("X-Real-IP") or request.remote_addr or ""
    if not login_allowed(ip):
        return jsonify({"error": "密码错误次数过多,请 30 分钟后再试"}), 429
    row = get_db().execute("SELECT password FROM users WHERE id = ?", (g.user_id,)).fetchone()
    if not row or not check_password_hash(row["password"], str(data.get("password") or "")):
        record_failure(ip)
        return jsonify({"error": "登录密码不对"}), 403
    clear_attempts(ip)
    try:
        expires_days = int(data.get("expires_days", 90))
        item, raw = api_tokens.create(g.user_id, data.get("name", ""), data.get("scope", "read"),
                                      expires_days)
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e) or "参数不对"}), 400
    return jsonify({"token": raw, "item": item, "mcp_url": _mcp_url()}), 201


@tokens_bp.route("/api/tokens/<int:token_id>", methods=["DELETE"])
@login_required
def revoke_token(token_id: int):
    if not api_tokens.revoke(g.user_id, token_id):
        return jsonify({"error": "令牌不存在"}), 404
    return jsonify({"success": True})
