"""健康检查 + 系统信息端点。

供反向代理 / 监控探针 / 部署后 smoke test 使用。CSRF middleware 已把
/api/heartbeat 列入豁免名单（csrf.py），所以可以匿名调用。
"""
from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime

from flask import Blueprint, jsonify

from db import get_db

health_bp = Blueprint("health", __name__)

# 进程启动时刻，用于 uptime 显示
_START_TIME = time.time()


@health_bp.route("/api/heartbeat", methods=["GET"])
def heartbeat():
    """轻量探活：500ms 内必返；不依赖外部服务（LLM / 行情）。

    返回字段：
      status        ok / degraded（DB 出错时 degraded，但仍 200，让 LB 不立刻摘流量）
      version       commit short hash（若存在 .git/HEAD）
      uptime_sec    进程已运行秒数
      db_ok         True/False；SELECT 1 是否成功
      timestamp     ISO8601 当前服务器时间
    """
    db_ok = True
    try:
        get_db().execute("SELECT 1").fetchone()
    except sqlite3.Error:
        db_ok = False

    return jsonify({
        "status": "ok" if db_ok else "degraded",
        "version": _VERSION,
        "uptime_sec": int(time.time() - _START_TIME),
        "db_ok": db_ok,
        "timestamp": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    })


def _read_version() -> str:
    """当前 commit 的短 SHA;非 git 仓库或读不到时返回 'unknown'。
    在进程启动时读一次:报的是正在跑的版本,不是磁盘上刚拉下来、还没重启的版本。"""
    try:
        git_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".git"))
        with open(os.path.join(git_dir, "HEAD"), encoding="utf-8") as f:
            head = f.read().strip()
        if not head.startswith("ref:"):
            return head[:7]
        ref = head[4:].strip()
        ref_path = os.path.join(git_dir, ref)
        if os.path.isfile(ref_path):
            with open(ref_path, encoding="utf-8") as f:
                return f.read().strip()[:7]
        # git gc 之后分支指针在 packed-refs 里
        with open(os.path.join(git_dir, "packed-refs"), encoding="utf-8") as f:
            for line in f:
                sha, _, name = line.strip().partition(" ")
                if name == ref:
                    return sha[:7]
    except OSError:
        pass
    return "unknown"


_VERSION = _read_version()
