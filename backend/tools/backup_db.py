"""备份 SQLite 数据库,只保留最近 BACKUP_KEEP 份。

用 SQLite 自带的在线备份(服务在写也能拿到一致的快照),不依赖 sqlite3 命令行。
数据库路径、备份目录、保留份数都在 config.py(DB_FILE / BACKUP_DIR / BACKUP_KEEP)。

    cd backend
    venv/bin/python tools/backup_db.py           # 部署脚本每次部署前会自动跑

每天定时备份(crontab -e):
    17 3 * * * cd /path/to/ai-finance/backend && venv/bin/python tools/backup_db.py >> logs/backup.log 2>&1
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402


def backup(tag: str = "") -> Path | None:
    """备份一次,返回备份文件路径;数据库还不存在(新部署)返回 None。"""
    src_path = Path(config.DB_FILE)
    if not src_path.exists():
        return None
    out_dir = Path(config.BACKUP_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"records-{datetime.now():%Y%m%d-%H%M%S}{'-' + tag if tag else ''}.db"
    dest = out_dir / name
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        src.close()
        dst.close()
    if ok != "ok":
        raise RuntimeError(f"备份文件 {dest} 完整性检查没通过:{ok}")
    dest.chmod(0o600)          # 里面是所有人的账本
    _prune(out_dir, config.BACKUP_KEEP)
    return dest


def _prune(out_dir: Path, keep: int) -> None:
    files = sorted(out_dir.glob("records-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[max(keep, 1):]:
        old.unlink()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--path-only"]
    path = backup(args[0] if args else "")
    if "--path-only" in sys.argv:       # 部署脚本用:只输出路径(没备份就输出空)
        print(path or "")
    else:
        print(f"已备份到 {path}" if path else f"数据库 {config.DB_FILE} 还不存在,跳过备份")
