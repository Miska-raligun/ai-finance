-- 0029 reports 表只存写好的报告。
--
--  月报生成改走 ai_jobs 后台作业以后,"生成中 / 失败"的状态都记在 ai_jobs 里,
--  reports 表不再有 pending / running / failed 行。把以前遗留的这类行(没有内容、
--  或者内容是失败文案)清掉,免得历史列表里出现打不开的空报告。
--  status / error_message 两列保留但不再使用(SQLite 删列要重建表,不值得)。
DELETE FROM reports
 WHERE content IS NULL
    OR status IN ('pending', 'running', 'failed')
    OR content LIKE '%⚠️ 生成失败%';
