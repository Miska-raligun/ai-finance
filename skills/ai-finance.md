You are helping the user manage their personal finances using the AI Finance server.

Choose one of the two integration methods below based on your environment.

---

## Method A: MCP-native clients (Claude Code, etc.)

If your agent runtime supports the MCP protocol natively, call the tools directly — your MCP client is already connected.

### Available tools

工具清单和参数由服务端代码生成,跟服务器上实际提供的一致。
写操作(记账、删除、改预算、改持仓)会直接生效,调用前先和用户确认。

<!-- tools:begin (python backend/tools.py --write-docs 生成,别手改) -->
**`add_asset`** (写操作) — 登记一项投资资产。在 App 里会先变成卡片让用户确认。 type 必须是用户已经建好的资产类型名,不确定时先调 list_asset_types。
- `name` (str, 必填): 资产名称,如 沪深300ETF、招行定存
- `type` (str, 必填): 用户已建的资产类型名
- `current_value` (float, 可选): 当前市值(元);股票/基金有代码和持仓时可不填,会自动取行情
- `cost_basis` (float, 可选): 持仓总成本(元)
- `holdings` (float, 可选): 持仓数量(份/股)
- `symbol` (str, 可选): 证券代码,如 sh510300;非证券留空
- `notes` (str, 可选): 备注

**`add_asset_type`** (写操作) — 新建资产类型。
- `name` (str, 必填): 类型名,如 A股、基金、定存
- `shape` (str ∈ security_auto / security_manual / lump / cash, 必填): security_auto(按代码自动取行情) / security_manual / lump(整笔) / cash
- `quote_source` (str, 可选): shape 为 security_auto 时必填 stock 或 fund

**`add_category`** (写操作) — 新建一个分类。会改数据,先和用户确认。
- `name` (str, 必填): 分类名
- `type` (str ∈ 支出 / 收入, 可选): 支出 或 收入

**`add_goal`** (写操作) — 新建理财目标(买房首付、教育金、旅行基金……)。在 App 里会先变成卡片让用户确认。
- `name` (str, 必填): 目标名称
- `target_amount` (float, 必填): 目标金额(元)
- `deadline` (str, 可选): 截止日期 YYYY-MM-DD,可不填
- `current_progress` (float, 可选): 已经攒了多少(元)
- `priority` (int, 可选): 优先级 1(最高)-5(最低),默认 3
- `note` (str, 可选): 备注

**`add_income`** (写操作) — 记一笔收入。在 App 里会先变成卡片让用户确认,确认后才入账。
- `category` (str, 必填): 收入来源分类,如 工资、奖金、理财收益
- `amount` (float, 必填): 金额(元),正数
- `note` (str, 可选): 备注
- `date` (str, 可选): 日期 YYYY-MM-DD,不填为今天

**`add_record`** (写操作) — 记一笔支出。在 App 里会先变成卡片让用户确认,确认后才入账。 一句话里有几笔就调几次。
- `category` (str, 必填): 支出分类;优先用用户已有的分类名,没有合适的再起新名字
- `amount` (float, 必填): 金额(元),正数
- `note` (str, 可选): 备注,比如商家、买了什么
- `date` (str, 可选): 日期 YYYY-MM-DD;用户说"昨天""上周五"要换算成具体日期;不填为今天

**`add_recurring_rule`** (写操作) — 新建定期账单规则:每月固定日子自动记一笔。会改数据,先和用户确认。
- `kind` (str ∈ expense / income, 必填): expense 支出 / income 收入
- `category` (str, 必填): 分类
- `amount` (float, 必填): 金额(元)
- `day_of_month` (int, 必填): 每月几号,1-31;当月没有这天时记在月底
- `note` (str, 可选): 备注

**`analyze_spend`** — 某个月的收支全貌:总支出、总收入、结余、分类排行(前 5 + 其余合计)、 历史累计排行、和上月对比。做"本月分析"、写消费点评时先调它。
- `month` (str, 可选): 月份 YYYY-MM,不填为本月

**`archive_asset`** (写操作) — 归档资产:按当前市值一次性结算盈亏记进账本,然后删除资产。 适合不再追踪的资产、现金类或一次性资产平账。
- `asset_id` (int, 必填): 资产 ID
- `date` (str, 可选): 日期 YYYY-MM-DD,不填为今天
- `note` (str, 可选): 备注

**`asset_value_history`** — 某项资产最近 N 天的市值快照(每天最多一条)。
- `asset_id` (int, 必填): 资产 ID
- `days` (int, 可选): 天数,1-365,默认 30

**`budget_history`** — 给"推荐预算""存钱建议"用的数据:最近几个完整月每个支出分类的花费、月均, 当前已设的预算,以及月均收入。只读,不会改预算;推荐好以后用户同意了 再用 set_budget 逐项设置。
- `months` (int, 可选): 往前看几个完整月,默认 3,最多 12

**`budget_remain`** — 查预算执行情况:每个有预算的支出分类的预算、已花、剩余、使用率。
- `month` (str, 可选): 月份 YYYY-MM,不填为本月
- `category` (str, 可选): 只看这一个分类,不填看全部

**`category_sum`** — 统计支出总额,可按分类、月份、日期范围筛选,都可选。
- `category` (str, 可选): 支出分类
- `month` (str, 可选): 月份 YYYY-MM
- `start_date` (str, 可选): 开始日期 YYYY-MM-DD
- `end_date` (str, 可选): 结束日期 YYYY-MM-DD

**`delete_asset`** (写操作) — 删除一项资产及其交易流水(不能撤销,不结算盈亏;要结算请用 sell_asset 或 archive_asset)。
- `asset_id` (int, 必填): 资产 ID

**`delete_asset_type`** (写操作) — 删除资产类型;还有资产在用时会拒绝。
- `name` (str, 必填): 类型名

**`delete_budget`** (写操作) — 删除某个分类某个月的预算。会改数据,先和用户确认。
- `category` (str, 必填): 支出分类
- `month` (str, 可选): 月份 YYYY-MM,不填为本月

**`delete_income`** (写操作) — 删除一条收入(可在账本页撤销)。先用 search_transactions 或 query_ledger_sql 找到 ID, 并跟用户确认是哪一条。
- `income_id` (int, 必填): 收入记录 ID

**`delete_record`** (写操作) — 删除一条支出(可在账本页撤销)。先用 query_records 找到 ID,并跟用户确认是哪一条。
- `record_id` (int, 必填): 支出记录 ID

**`delete_recurring_rule`** (写操作) — 删除一条定期账单规则(已经记下的历史账不受影响)。会改数据,先和用户确认。
- `rule_id` (int, 必填): 规则 ID

**`list_asset_types`** — 列出用户建好的资产类型(登记资产时 type 只能用这些)。

**`list_categories`** — 列出用户已有的支出分类和收入分类。

**`list_recurring_rules`** — 列出定期账单规则(房租、工资、订阅等每月自动记的账)。

**`portfolio_summary`** — 投资组合全貌:总市值、总成本、累计盈亏、类型分布、每笔持仓(含盈亏和权重)、 风险等级。诊断持仓、给配置建议之前先调它。

**`query_asset_transactions`** — 查询资产交易流水(买入/卖出……)。
- `asset_id` (int, 可选): 只看这项资产;0 表示所有资产
- `limit` (int, 可选): 最多返回条数,默认 20

**`query_assets`** — 查询资产明细(含资产 ID),可按类型、代码筛选。改、卖、删资产前先用它拿 ID。
- `type` (str, 可选): 资产类型名
- `symbol` (str, 可选): 证券代码,模糊匹配
- `limit` (int, 可选): 最多返回条数,默认 50

**`query_goals`** — 查询理财目标(含进度和缺口)。

**`query_income`** — 查询收入。
- `source` (str, 可选): 收入来源分类
- `month` (str, 可选): 月份 YYYY-MM
- `show_all` (bool, 可选): 为 true 时返回最近 20 条明细(含 ID)

**`query_ledger_sql`** — 用只读 SQL 灵活查询账本:按月/分类/关键词聚合、跨表统计都可以,一次出结果。 其它工具答不了的统计问题用它。  只能 SELECT,且只能查以下视图(已按当前用户过滤、剔除已删除行):   my_records(id, date, category, amount, note, anomaly_flag)   -- 支出   my_income(id, date, category, amount, note)                  -- 收入   my_budgets(id, category, amount, month)                      -- 月预算,month 形如 '2026-07'   my_categories(id, name, type)                                -- type: '支出'/'收入'   my_assets(id, name, type, symbol, holdings, cost_basis, current_value, currency, notes, created_at, updated_at)   my_goals(id, name, target_amount, current_progress, deadline, priority, note)   my_asset_transactions(id, asset_id, kind, quantity, price, fee, date, note)   my_recurring_rules(id, kind, category, amount, day_of_month, note, active, last_run_date)   my_asset_value_history(id, asset_id, value, recorded_at) date 都是 'YYYY-MM-DD' 文本,可用 strftime('%Y-%m', date) 按月聚合。 例:近半年每月餐饮支出   SELECT strftime('%Y-%m', date) AS 月, SUM(amount) FROM my_records   WHERE category='餐饮' AND date >= date('now','-6 months') GROUP BY 月 ORDER BY 月
- `sql` (str, 必填): 只读 SELECT 语句
- `max_rows` (int, 可选): 最多返回行数,默认 50,最多 200

**`query_records`** — 查询支出明细(含记录 ID,删除前先用它找到要删的那条)。条件都可选。
- `category` (str, 可选): 支出分类
- `month` (str, 可选): 月份 YYYY-MM
- `start_date` (str, 可选): 开始日期 YYYY-MM-DD
- `end_date` (str, 可选): 结束日期 YYYY-MM-DD
- `keyword` (str, 可选): 在备注和分类里模糊匹配,如 麦当劳、滴滴
- `limit` (int, 可选): 最多返回条数,默认 20,最多 50

**`quote_symbol`** — 按代码查一次最新行情(不保存)。
- `symbol` (str, 必填): 证券代码,如 sh600519、510300
- `asset_type` (str ∈ stock / fund, 可选): stock 股票 / fund 基金

**`rebalance_suggest`** — 按当前持仓和风险等级给出各资产类型的目标占比和偏离(结果会缓存)。
- `force` (bool, 可选): 为 true 时忽略缓存重新生成

**`refresh_portfolio_prices`** (写操作) — 强制刷新股票/基金最新行情并更新市值(忽略 10 分钟缓存)。

**`run_recurring_now`** (写操作) — 立即把当月已到日、还没记过的定期账单记上。

**`search_transactions`** — 在支出和收入里按关键词搜(备注或分类模糊匹配),适合"那顿火锅多少钱"这类回忆。
- `keyword` (str, 必填): 关键词
- `limit` (int, 可选): 最多返回条数,默认 20,最多 50

**`sell_asset`** (写操作) — 卖出资产并把盈亏记进账本(盈利记收入「投资盈利」,亏损记支出「投资亏损」)。 全部卖出后资产会被删除;部分卖出按比例减持仓和成本。
- `asset_id` (int, 必填): 资产 ID
- `price` (float, 必填): 卖出单价
- `quantity` (float, 可选): 卖出数量;0 表示全部卖出
- `fee` (float, 可选): 手续费
- `date` (str, 可选): 日期 YYYY-MM-DD,不填为今天
- `note` (str, 可选): 备注

**`set_budget`** (写操作) — 设置(或覆盖)某个支出分类某个月的预算。会改数据,先和用户确认。
- `category` (str, 必填): 支出分类
- `amount` (float, 必填): 预算金额(元)
- `month` (str, 可选): 月份 YYYY-MM,不填为本月

**`update_asset`** (写操作) — 按 ID 修改资产字段;没给的字段不变(数值字段传 -1 表示不变)。
- `asset_id` (int, 必填): 资产 ID
- `name` (str, 可选): 新名称
- `current_value` (float, 可选): 新市值
- `holdings` (float, 可选): 新持仓数量
- `cost_basis` (float, 可选): 新总成本
- `symbol` (str, 可选): 新代码
- `notes` (str, 可选): 新备注

**`update_asset_value`** (写操作) — 更新某项资产的当前市值。
- `name` (str, 必填): 资产名称
- `current_value` (float, 必填): 新市值(元)
<!-- tools:end -->

---

## Method B: Non-MCP agents (subprocess or Python import)

Use `skills/finance_client.py`. It connects to the remote server over HTTP — no server-side setup needed. You only need Python with the `mcp` package installed on **your own machine**.

### Prerequisites

```bash
pip install mcp

# Set these three env vars — server IP, your web account credentials
export FINANCE_MCP_URL=http://<服务器IP>:5001/mcp/sse
export FINANCE_USERNAME=your_username
export FINANCE_PASSWORD=your_password
```

### CLI usage (subprocess)

```bash
# 列出服务器上的全部工具和参数(参数说明见上面 Method A 的工具参考)
python finance_client.py list

# 调用工具:参数写成 key=value
python finance_client.py add_record category=餐饮 amount=25 note=麦当劳
python finance_client.py add_income category=工资 amount=8000 date=2026-03-10
python finance_client.py query_records month=2026-03 limit=10
python finance_client.py analyze_spend month=2026-03
python finance_client.py search_transactions keyword=麦当劳
python finance_client.py delete_record record_id=42

# 参数复杂时也可以整段传 JSON
python finance_client.py query_ledger_sql --json '{"sql": "SELECT category, SUM(amount) FROM records GROUP BY category"}'
```

### Python import usage

```python
import os
os.environ["FINANCE_MCP_URL"] = "http://<服务器IP>:5001/mcp/sse"
os.environ["FINANCE_USERNAME"] = "your_username"
os.environ["FINANCE_PASSWORD"] = "your_password"

from finance_client import call_tool, list_tools

print([t["name"] for t in list_tools()])
print(call_tool("add_record", {"category": "餐饮", "amount": 25.0, "note": "麦当劳"}))
print(call_tool("search_transactions", {"keyword": "麦当劳"}))
```

---

## Usage notes

- All monetary values are in CNY (¥).
- Resolve relative dates ("yesterday", "last week") to concrete YYYY-MM-DD values before calling tools.
- When recording multiple items, call the tool once per item.
- To delete a record: first call `search_transactions` (or `query_records`) to get the ID, confirm with the user, then call `delete_record`.
- Totals: use `analyze_spend` / `category_sum`, or `query_ledger_sql` for custom aggregates; don't add up rows from a capped list yourself.
