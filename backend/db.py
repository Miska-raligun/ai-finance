import os
import sqlite3
import logging
from datetime import datetime
import config

# 平时为 None:每次连接时读 config.DB_FILE(和其它配置一样,运行时生效)。
# 测试可以直接指定一个路径。
DB_FILE: str | None = None
logger = logging.getLogger(__name__)


def _tune_connection(conn: sqlite3.Connection) -> None:
    """统一在每个连接打开后开 WAL + 放宽 fsync + 设置 busy_timeout。

    journal_mode=WAL 在 DB 文件层是持久设置,首次打开后即一直生效——但每次连接
    再 PRAGMA 一遍是幂等的,无副作用。WAL 模式下 reader 不会被 writer 阻塞,
    多端并发(REST + MCP + cron)写入的延迟尖刺会显著减少。

    synchronous=NORMAL 把每次提交 fsync 改成 checkpoint 时再统一刷盘,常规
    workload 不会丢数据但写延迟降一个量级。崩溃恢复仍由 WAL 保护。

    busy_timeout 给并发写撞锁时一个温和的退避窗口,避免立刻抛 OperationalError。
    """
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")
    except sqlite3.Error as e:
        logger.warning("PRAGMA 调优失败(已忽略):%s", e)


def db_path() -> str:
    return DB_FILE or config.DB_FILE


def connect() -> sqlite3.Connection:
    """新开一个独立连接(调用方负责关闭)。"""
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    _tune_connection(conn)
    return conn


def get_db():
    """在 Flask 请求上下文中复用连接并自动关闭；Flask 外返回独立连接（调用方需自行关闭）"""
    try:
        from flask import g, has_app_context
        if has_app_context():
            if 'db' not in g:
                g.db = connect()
            return g.db
    except ImportError:
        pass
    return connect()


def close_db(e=None):
    """Flask teardown 回调，自动关闭请求级连接"""
    try:
        from flask import g
        db = g.pop('db', None)
        if db is not None:
            db.close()
    except ImportError:
        pass


def init_app(app):
    """注册 teardown 回调，在 app.py 中调用"""
    app.teardown_appcontext(close_db)


def _persist_initial_admin_password(password: str) -> None:
    """把首启随机管理员密码写入 <LOG_DIR>/initial_admin.txt（0600）。"""
    try:
        log_dir = config.LOG_DIR
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, "initial_admin.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                "默认管理员账号 admin 的初始密码（首次登录后请立即修改并删除本文件）：\n"
                f"{password}\n"
            )
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception as e:
        logger.error("写入初始管理员密码文件失败：%s（请查看 stderr 中的随机密码）", e)
        logger.error("INITIAL ADMIN PASSWORD: %s", password)

def column_exists(cur, table, column):
    """Check if a column exists in a SQLite table."""
    cur.execute(f"PRAGMA table_info({table})")
    return any(row[1] == column for row in cur.fetchall())


def init_db():
    # 自己开连接、用完关掉:不能借用当前请求的连接(结束时会把它关了,请求后面就没法用)
    conn = connect()
    cur = conn.cursor()

    # ✅ 每次启动清空所有表（调试用）
    #cur.execute("DROP TABLE IF EXISTS records")
    #cur.execute("DROP TABLE IF EXISTS budgets")
    #cur.execute("DROP TABLE IF EXISTS categories")
    #cur.execute("DROP TABLE IF EXISTS income")  
    #cur.execute("DROP TABLE IF EXISTS users")

    # ✅ 支出记录表
    cur.execute("""
        CREATE TABLE IF NOT EXISTS records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            category TEXT,
            amount REAL,
            note TEXT,
            date TEXT
        )
    """)

    # ✅ 预算设置表（按月）
    cur.execute("""
        CREATE TABLE IF NOT EXISTS budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            category TEXT,
            amount REAL,
            cycle TEXT DEFAULT 'monthly',
            month TEXT,
            UNIQUE(category, month, user_id)
        )
    """)

    # ✅ 支出分类表
    cur.execute("""
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            name TEXT,
            type TEXT CHECK(type IN ('支出', '收入')) DEFAULT '支出',
            UNIQUE(name, user_id)
        )
    """)

    # ✅ 收入记录表
    cur.execute("""
        CREATE TABLE IF NOT EXISTS income (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            category TEXT,
            amount REAL,
            note TEXT,
            date TEXT
        )
    """)

    # ✅ 用户表
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE,
            password TEXT,
            is_admin INTEGER DEFAULT 0
        )
    """
    )

    # ✅ LLM 配置表，每个用户一条记录
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_config (
            user_id INTEGER PRIMARY KEY,
            url TEXT,
            apikey TEXT,
            model TEXT,
            persona TEXT
        )
    """
    )

    # ✅ 聊天记录表，保存每个用户最近10条对话
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            role TEXT,
            content TEXT
        )
    """
    )

    # ✅ 补充缺失的 is_admin 字段（向后兼容）
    if not column_exists(cur, "users", "is_admin"):
        cur.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER DEFAULT 0")

    # 兼容旧版数据库，补充缺失的 user_id 字段
    for tbl in ("records", "budgets", "categories", "income"):
        if not column_exists(cur, tbl, "user_id"):
            cur.execute(f"ALTER TABLE {tbl} ADD COLUMN user_id INTEGER")

    # 迁移：移除 records/income 表中冗余的 month/year 列（SQLite 3.35+）
    for tbl in ("records", "income"):
        if column_exists(cur, tbl, "month"):
            cur.execute(f"ALTER TABLE {tbl} DROP COLUMN month")
        if column_exists(cur, tbl, "year"):
            cur.execute(f"ALTER TABLE {tbl} DROP COLUMN year")

    # ✅ 索引：加速按用户+日期、用户+分类的常用查询
    cur.execute("CREATE INDEX IF NOT EXISTS idx_records_user_date ON records(user_id, date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_records_user_cat ON records(user_id, category)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_income_user_date ON income(user_id, date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_income_user_cat ON income(user_id, category)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budgets_user_month ON budgets(user_id, month)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_budgets_user_month_cat ON budgets(user_id, month, category)")
    # 累计支出窗口函数 SUM() OVER (PARTITION BY user_id, category ORDER BY date, id) 的覆盖索引
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_records_user_cat_date_id ON records(user_id, category, date, id)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_chat_history_user ON chat_history(user_id, id)"
    )

    admin_row = cur.execute(
        "SELECT id FROM users WHERE username = ? AND is_admin = 1", ("admin",)
    ).fetchone()

    if not admin_row:
        from werkzeug.security import generate_password_hash
        import secrets as _secrets

        # ⚠️ 确保不会因为已有非管理员 admin 用户而报错
        cur.execute("SELECT id FROM users WHERE username = ?", ("admin",))
        existing_user = cur.fetchone()

        if existing_user:
            logger.warning("已存在名为 admin 的用户，无法创建默认管理员，请手动检查权限。")
        else:
            # 安全：不再使用固定的 admin/admin。允许通过 INITIAL_ADMIN_PASSWORD
            # 显式指定，否则随机生成 16 字节密码并写入 <LOG_DIR>/initial_admin.txt（0600）。
            initial_pw = config.INITIAL_ADMIN_PASSWORD.strip()
            if initial_pw:
                where = "初始密码为 INITIAL_ADMIN_PASSWORD 的值"
            else:
                initial_pw = _secrets.token_urlsafe(16)
                _persist_initial_admin_password(initial_pw)
                where = (f"初始密码已写入 {os.path.join(config.LOG_DIR, 'initial_admin.txt')}，"
                         "登录后请删除该文件")
            cur.execute(
                "INSERT INTO users (username, password, is_admin) VALUES (?, ?, 1)",
                ("admin", generate_password_hash(initial_pw)),
            )
            logger.warning("已创建默认管理员 admin。%s，并尽快修改密码。", where)


    conn.commit()

    # 应用增量迁移（baseline 对老库幂等无副作用，新版本表按需创建）
    try:
        from migrations import apply_migrations
        apply_migrations(conn)
    except Exception as e:
        logger.error("迁移执行失败：%s", e)

    # 启动后回填：把历史明文存储的 llm_config.apikey 升级为加密格式。
    # 完全幂等——已加密的行（带 enc:v1: 前缀）会被 crypto.encrypt_secret 自动跳过。
    try:
        _backfill_encrypt_llm_keys(conn)
    except Exception as e:
        logger.error("LLM key 加密回填失败（不影响启动）：%s", e)
    finally:
        conn.close()


def _backfill_encrypt_llm_keys(conn) -> None:
    """把 llm_config.apikey 中的历史明文逐条加密回写。"""
    rows = conn.execute("SELECT user_id, apikey FROM llm_config").fetchall()
    if not rows:
        return
    from crypto import encrypt_secret
    upgraded = 0
    for r in rows:
        key = r["apikey"] if isinstance(r, sqlite3.Row) else r[1]
        uid = r["user_id"] if isinstance(r, sqlite3.Row) else r[0]
        if not key:
            continue
        if str(key).startswith("enc:v1:"):
            continue
        conn.execute(
            "UPDATE llm_config SET apikey = ? WHERE user_id = ?",
            (encrypt_secret(str(key)), uid),
        )
        upgraded += 1
    if upgraded:
        conn.commit()
        logger.warning("LLM key 加密回填：升级了 %d 条历史明文记录", upgraded)


def add_chat_message(user_id: int, role: str, content: str, channel: str = "ledger"):
    """存一条聊天消息;每个对话(channel)只保留最近 50 条。"""
    db = get_db()
    db.execute(
        "INSERT INTO chat_history (user_id, role, content, channel) VALUES (?, ?, ?, ?)",
        (user_id, role, content, channel),
    )
    db.execute(
        """
        DELETE FROM chat_history
        WHERE user_id = ? AND channel = ? AND id NOT IN (
            SELECT id FROM chat_history WHERE user_id = ? AND channel = ?
            ORDER BY id DESC LIMIT 50
        )
        """,
        (user_id, channel, user_id, channel),
    )
    db.commit()


def get_chat_history(user_id: int, channel: str = "ledger", limit: int | None = None):
    """某个对话的聊天记录,按时间正序;limit 取最近的几条。"""
    rows = get_db().execute(
        "SELECT role, content FROM (SELECT id, role, content FROM chat_history "
        "WHERE user_id = ? AND channel = ? ORDER BY id DESC LIMIT ?) ORDER BY id",
        (user_id, channel, limit if limit else -1),
    ).fetchall()
    return [dict(row) for row in rows]


def clear_chat_history(user_id: int, channel: str) -> int:
    cur = get_db().execute("DELETE FROM chat_history WHERE user_id = ? AND channel = ?",
                           (user_id, channel))
    get_db().commit()
    return cur.rowcount


def cleanup_empty_category(user_id: int, category: str):
    """删除指定用户下没有任何记录的分类（及关联预算）。"""
    db = get_db()
    has_records = db.execute(
        "SELECT 1 FROM records WHERE user_id = ? AND category = ? LIMIT 1",
        (user_id, category),
    ).fetchone()
    if has_records:
        return
    has_income = db.execute(
        "SELECT 1 FROM income WHERE user_id = ? AND category = ? LIMIT 1",
        (user_id, category),
    ).fetchone()
    if has_income:
        return
    db.execute("DELETE FROM budgets WHERE user_id = ? AND category = ?", (user_id, category))
    db.execute("DELETE FROM categories WHERE user_id = ? AND name = ?", (user_id, category))
    db.commit()


def cleanup_all_empty_categories():
    """启动时清理所有用户下没有任何记录的分类。"""
    db = get_db()
    db.execute("""
        DELETE FROM budgets WHERE NOT EXISTS (
            SELECT 1 FROM categories
            WHERE categories.user_id = budgets.user_id AND categories.name = budgets.category
        )
    """)
    db.execute("""
        DELETE FROM categories WHERE type = '支出' AND NOT EXISTS (
            SELECT 1 FROM records
            WHERE records.user_id = categories.user_id AND records.category = categories.name
        )
    """)
    db.execute("""
        DELETE FROM categories WHERE type = '收入' AND NOT EXISTS (
            SELECT 1 FROM income
            WHERE income.user_id = categories.user_id AND income.category = categories.name
        )
    """)
    db.commit()


# 外键 / 级联清理 ------------------------------------------------------------
# SQLite 默认 PRAGMA foreign_keys = OFF，且历史 schema 也没声明 FK。直接给所有
# 表加 FK 需要重建表，风险大；改为提供单点入口，让 admin/账号注销/合规请求都
# 走同一份级联逻辑，避免散落各处的"忘了删 X 表"。
_USER_DATA_TABLES = (
    "records",
    "income",
    "categories",
    "budgets",
    "llm_config",
    "chat_history",
    "assets",
    "asset_transactions",
    "asset_types",
    "financial_goals",
    "risk_profiles",
    "monthly_reports",
    "user_profiles",
    "rebalance_cache",
    "llm_usage",
    "api_tokens",
)


def purge_user_data(user_ids: list[int]) -> dict[str, int]:
    """物理删除指定用户在所有业务表里的痕迹。返回 {table: rowcount}。

    仅在以下场景使用：管理员批量删除用户、用户主动注销账号、GDPR 删除请求。
    业务路由的 DELETE 应改用软删，不要直接调用此函数。
    """
    if not user_ids:
        return {}
    placeholders = ",".join(["?"] * len(user_ids))
    db = get_db()
    counts: dict[str, int] = {}
    for tbl in _USER_DATA_TABLES + ("users",):
        try:
            cur = db.execute(
                f"DELETE FROM {tbl} WHERE user_id IN ({placeholders})"
                if tbl != "users"
                else f"DELETE FROM users WHERE id IN ({placeholders})",
                user_ids,
            )
            counts[tbl] = cur.rowcount
        except sqlite3.OperationalError:
            # 表可能在该环境下尚未通过迁移创建——忽略
            counts[tbl] = 0
    db.commit()
    return counts


def soft_delete(table: str, *, user_id: int, row_id: int) -> bool:
    """把指定用户的某条记录标记为已删除（不真正 DELETE）。返回是否命中。"""
    if table not in {"records", "income", "assets", "financial_goals"}:
        raise ValueError(f"软删未覆盖此表：{table}")
    db = get_db()
    cur = db.execute(
        f"UPDATE {table} SET deleted_at = ? "
        f"WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
        (datetime.utcnow().isoformat(timespec="seconds"), row_id, user_id),
    )
    db.commit()
    return cur.rowcount > 0

