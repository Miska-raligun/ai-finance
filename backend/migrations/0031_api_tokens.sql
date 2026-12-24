-- 0031 接入令牌(给 MCP 等外部系统用,代替以前的"用户名:密码")。
--
--  只存令牌的 SHA-256,不存明文:令牌只在创建时显示一次。
--  scope:read = 只能查;write = 还能记账、删除、改预算、改持仓。
--  时间一律 UTC,ISO 格式。expires_at 为空表示不过期;revoked_at 不为空表示已吊销。
CREATE TABLE IF NOT EXISTS api_tokens (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    name          TEXT    NOT NULL,
    token_hash    TEXT    NOT NULL UNIQUE,
    prefix        TEXT    NOT NULL,
    scope         TEXT    NOT NULL CHECK (scope IN ('read', 'write')),
    created_at    TEXT    NOT NULL,
    expires_at    TEXT,
    last_used_at  TEXT,
    last_used_ip  TEXT,
    revoked_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_api_tokens_user ON api_tokens(user_id);
