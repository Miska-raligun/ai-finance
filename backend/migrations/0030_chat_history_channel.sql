-- 0030 聊天记录分对话保存。
--
--  记账聊天和投资顾问现在是同一个助手(Anon)的两个对话(channel):
--  ledger = 记账聊天,invest = 投资顾问。以前投资顾问的对话只存在浏览器里,
--  刷新就没了,助手也看不到之前聊过什么。已有的记录都属于记账聊天。
ALTER TABLE chat_history ADD COLUMN channel TEXT NOT NULL DEFAULT 'ledger';
CREATE INDEX IF NOT EXISTS idx_chat_history_channel ON chat_history(user_id, channel, id);
