# AI Finance

AI Finance 是一个支持自然语言记账的个人财务助手，提供 Web 前端、REST 后端与 **MCP 接口**三种使用方式。

- **Web 界面**：对话式记账 + 账本管理 + 图表统计
- **MCP Server**：让任意支持 MCP 协议的 AI Agent 直接调用记账工具，无需登录

## 功能特性

### 智能记账
- 自然语言记账（支出 / 收入），聊天或语音即可录入
- 图片识别：上传账单 / 小票 / 发票截图自动提取金额、分类
- **定期账单**：水电、订阅、房租等周期性扣款建一次规则，cron 每天展开当日到期的笔目
- **收据归档**：上传发票/小票图片，自动绑定到记录上备查
- 异常支出检测：偏离历史习惯的单笔消费会自动打上标记
- 分类管理与月度预算设置，超支实时预警
- **热力日历 + 桑基图**：年度支出热力图直观看到「哪天最败家」；收入桑基图按"来源 → 分类 → 净结余"可视化资金流
- 服务端全局排序的账本表，大数据量下依然流畅
- 软删除：误删记录可在管理端恢复

### AI 助手 Anon
- **会自己查账的聊天助手**：记账聊天和投资顾问是同一个 Anon。一句话里的多笔会分别记下；问"本月花了多少""那上个月呢"会先查账再回答，追问接得上；删除、改预算这类操作会先查到是哪一条、跟你确认后再做。记账、登记资产这类写入先出**确认卡片**，点确认才入账
- 兼容 OpenAI 兼容服务、Anthropic、Gemini 三家的工具调用；回复在后台生成、逐字显示，关掉页面也会写完并存进聊天记录
- **💭 买之前问一下（决策助手）**：输入"想买什么 + 价格 + 分类"，结合你近 3 月真实支出、本月预算余量、储蓄目标进度，Anon 给出"建议买 / 等等 / 更便宜替代 / 放弃"的个性化判断
- **🩺 财务体检**：基于真实数据由 AI 打 0-100 健康分，分储蓄率 / 预算执行 / 投资情况 / 消费结构四维拆解 + 趋势折线
- **✨ 本月回顾卡片**：动森风可视化卡，AI 写俏皮回顾文案，一键导出 PNG 分享
- **AI 月度报告**：一键生成 Markdown 报告（KPI 卡 + 分类表 + 异常提醒 + 建议），LLM 长任务异步生成 + 状态轮询，持久化到 `reports` 表可回查 / 导出 CSV / PDF
- 配置个性化 Persona，让 Anon 用你喜欢的语气说话；所有 AI 路径在无 key / 解析失败时都有本地规则兜底

### 投资理财
- 资产、持仓、理财目标多维管理，目标进度实时可视化（攒钱目标用**动森风小岛进度条**，100% 庆祝特效）
- 股票 / 基金行情自动同步：输入代码即可，系统按 `持仓 × 最新价` 自动算市值与盈亏（新浪财经 / 天天基金源，10 分钟 TTL 缓存）
- **资产市值历史快照**：每次刷新行情写一条快照，AssetTable 抽屉里画历史折线（保留 90 天，定期清理）
- 风险测评问卷 → 对应目标配比 → 再平衡建议，悬停 ℹ️ 查看算法说明
- 聊天 / 图片联动：截图持仓或对 Anon 说「我买了 100 股贵州茅台」，AI 识别后弹出**可编辑待确认卡片**，确认即入库（和记账体验一致）
- 理财目标三色优先级徽章（高 红 / 中 橙 / 低 灰），影响 AI 方案推荐档位（激进 / 平衡 / 保守）
- AI 投资顾问：一键诊断持仓、自定义问答、生成储蓄方案

### 系统与界面
- **多 LLM 厂商**：原生支持 OpenAI 兼容（DeepSeek / SiliconFlow / Qwen / Kimi / 智谱 / Ollama）、Anthropic Claude、Google Gemini 三家，UI 配置弹窗里一键切换（详见下文「LLM 厂商配置」）
- **🎨 主题系统**：默认动森暖色 + 四季 / 暗色等多套配色，可手动切或按月自动跟季节
- **动森风视觉**：原创小动物头像（兔/柴犬/猫头鹰/河狸/狐狸）、波浪/椰子树等装饰素材，配有机圆角、3D 阴影
- LLM API Key 加密存储（Fernet）、CSRF 双重提交保护、LLM-WAF 频率限制 + 安全模式、CSP / HSTS / X-Frame-Options 等响应头加固
- **每日 token 配额**：默认每个用户每天 20 万 token（`LLM_DAILY_TOKEN_LIMIT`，`0` 为不限），并发预占用 SQLite IMMEDIATE 事务防越线
- 管理端 `llm_usage` 看板：各端点延迟 P95 / 失败率 / token 消耗一目了然
- MCP Server（Streamable HTTP，Bearer 鉴权，供 AI Agent 直接调用；工具和 App 内的助手是同一套）
- 速率限制、图片大小校验、请求追踪 ID 等基础安全
- 管理员用户管理 + 自助账号注销（GDPR 删除）

## 项目结构

```
backend/
  config.py          # 全部配置项(名字、默认值、说明)都在这一个文件;值写在 backend/.env
  app.py             # REST API 主入口(注册 CSRF / 安全中间件 / 限流 / 蓝图)
  mcp_server.py      # MCP Server(FastMCP),工具来自 tool_registry
  tool_registry.py   # 助手工具注册表:每个工具只定义一次,App 里的助手和 MCP 共用
  handlers/          # 工具实现(ledger_tools / invest_tools)和记账落库
  llm_security_middleware.py  # 安全中间件:频率 / 扫描封禁 + 可选的 AI 判定
  routes/            # chat / decide / checkup / reports / stats / investment / travel / health ...
  services/
    agent.py         # 多轮工具调用循环(和具体哪家模型无关)
    assistant.py     # Anon 聊天:上下文、确认卡片、后台作业
    ai_jobs.py       # 所有耗时 AI 任务的统一后台作业(聊天、图片、月报、体检、行程……)
    llm.py           # 统一 LLM 调用入口 + 配额预占
    llm_providers/   # openai_compat / anthropic / gemini 三家协议适配
    ocr.py           # 图片识别(MiniMax MCP)
    ...
  prompts/           # 各场景提示词(chat.py 是 Anon 的分段系统提示词)
  migrations/        # 按文件名顺序执行的迁移,服务启动时自动执行
  tools/
    backup_db.py     # 数据库备份(部署时自动跑,也可以放 cron)
    eval_chat.py     # 用真实模型跑一组典型对话,改提示词 / 换模型前后对比
frontend/            # Vue 3 + Vite + Element Plus
scripts/run_recurring.py   # 定期账单 + 资产历史清理 cron
skills/              # 给外部 Agent 用的说明(工具参考由代码生成)和命令行客户端
deploy.sh            # 服务器一键部署 / 更新 / 回滚
dev.sh / dev.ps1     # 本地开发:一键启动全部服务
.github/workflows/ci.yml   # CI:后端测试 + 代码检查、前端构建、部署脚本演练
```

## 配置

所有配置项都在 `backend/config.py` 里声明(名字、类型、默认值、说明)。**要改值写到 `backend/.env`,不要改代码文件**:服务器上改代码会让下次更新冲突。

```bash
cd backend
python config.py --init-env    # 第一次:生成 .env(SECRET_KEY 随机生成),再填 DEEPSEEK_API_KEY
python config.py               # 查看当前生效的全部配置(密钥只显示是否已设置)
```

只有两项必填:`SECRET_KEY`(生成 .env 时已自动填好)和 `DEEPSEEK_API_KEY`(系统默认模型的 key;不填的话,用户可以在 App 里配置自己的模型)。其余常用项:

| 配置项 | 默认 | 说明 |
|---|---|---|
| `DEFAULT_LLM_PROVIDER` / `DEFAULT_LLM_URL` / `DEFAULT_LLM_MODEL` | openai / SiliconFlow / DeepSeek-V4-Pro | 系统默认模型 |
| `LLM_TIMEOUT_LONG` | 300 | 生成类调用的超时(秒) |
| `LLM_DAILY_TOKEN_LIMIT` | 200000 | 每个用户每天的 token 上限,`0` 不限 |
| `AI_JOB_WORKERS` | 4 | 后台 AI 任务并发数 |
| `SESSION_COOKIE_SECURE` | 0 | 站点走 HTTPS 时设 `1` |
| `WAF_*` | — | 安全中间件:白名单、频率、封禁时长、AI 判定用的模型 |
| `MCP_HOST` / `MCP_PUBLIC_URL` | 0.0.0.0 / 空 | MCP 监听地址和对外地址;走 Nginx HTTPS 时设 `127.0.0.1` 和 `https://<域名>` |
| `DEPLOY_BRANCH` / `DEPLOY_SERVICES` | main / 三个 systemd 服务 | 部署脚本用 |
| `DEPLOY_FRONTEND` | download | 前端用云端构建好的包;设成 `build` 才在服务器上构建(需要 Node.js) |
| `PIP_INDEX_URL` / `NPM_REGISTRY` | 官方源 | 服务器访问官方源慢时填镜像 |

### LLM 厂商配置

后端原生支持三种 provider,登录后在 **⚙ LLM 配置** 弹窗里选 provider + 填 URL/Key/Model:

| Provider | URL 示例 | 备注 |
|---|---|---|
| `openai`(OpenAI 兼容) | `https://api.siliconflow.cn/v1/chat/completions` | 完整 `/chat/completions` 路径;适配 DeepSeek / SiliconFlow / Qwen / Kimi / 智谱 / Ollama 等 |
| `anthropic` | `https://api.anthropic.com` | Claude Messages API,自动补 `/v1/messages` |
| `gemini` | `https://generativelanguage.googleapis.com` | API Key 自动注入 query 参数 |

不在 UI 配置时用 `.env` 的 `DEEPSEEK_API_KEY` + `DEFAULT_LLM_*`。聊天助手需要模型支持工具调用(上面三家的主流模型都支持)。

## 服务器部署

环境:Linux + systemd,Python ≥ 3.10,git,curl,前面一层 Nginx。**服务器不需要 Node.js**:前端由 GitHub Actions 构建。

```bash
git clone <仓库地址> ai-finance && cd ai-finance
sudo ./deploy.sh          # 第一次:建虚拟环境、装依赖、生成 backend/.env、取前端
                          # 之后每次更新也是这一条
```

`deploy.sh` 依次:检查环境 → 拉取 `DEPLOY_BRANCH`(默认 `main`)→ 装依赖 → 备份数据库 → 取出这个提交的前端(云端构建好的)整体替换(旧版本的静态文件保留 14 天,部署时开着的页面不会缺样式)→ 重启 `DEPLOY_SERVICES` 里的 systemd 服务 → 检查 `/api/heartbeat`。数据库迁移在服务启动时自动执行。

- **前端从哪来**:每次推送到 `main`,GitHub Actions 的「前端构建发布」构建前端,提交到 `frontend-dist` 分支(提交说明「dist for <提交号>」)。`deploy.sh` 拉代码时顺带拉这个分支,取出对应提交的前端,和拉代码走同一个 git 连接。刚推送时云端可能还在构建,脚本会等它(最多 `DEPLOY_DIST_WAIT` 秒)。想在服务器上自己构建,在 `.env` 设 `DEPLOY_FRONTEND=build`
- **回滚**:`sudo ./deploy.sh --ref <提交>`(每次部署结束都会打印上一版的提交号和数据库备份位置)
- **服务器上改过代码文件**:脚本会停下、什么都不动,并把改动另存成 patch;把配置搬到 `.env` 后用 `--force` 重跑(改动会 `git stash` 起来)
- **定时备份**:`crontab -e` 加一行 `17 3 * * * cd <仓库>/backend && venv/bin/python tools/backup_db.py`

Nginx 关键配置(按你的路径和端口改):

```nginx
root <仓库>/frontend/dist;
location /assets/ { try_files $uri =404; add_header Cache-Control "public, max-age=31536000, immutable"; }
location = /index.html { add_header Cache-Control "no-cache"; }
location / { try_files $uri /index.html; }
location /api/ {
    proxy_pass http://127.0.0.1:5000;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_read_timeout 300s;
}
```

`/assets/` 找不到文件一定要返回 404:否则 CDN 可能把首页 HTML 当成样式文件缓存下来,页面框架全乱。

## 本地开发

```bash
./dev.sh                  # Linux / macOS:装依赖,启动后端 5000、MCP 5001/5002、前端 5173
./dev.ps1                 # Windows(PowerShell,先 Set-ExecutionPolicy -Scope Process Bypass)
```

浏览器打开 http://localhost:5173。**首次启动**会自动创建管理员 `admin`,初始密码随机生成并写入 `backend/logs/initial_admin.txt`(或用 `INITIAL_ADMIN_PASSWORD` 指定),登录后请改密并删除该文件。

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest -q                      # 后端测试(CI 里还会跑 ruff 检查和前端构建)
python tools/eval_chat.py                # 用真实模型跑典型对话(需要 .env 里的 key)
python tools.py --write-docs             # 改了工具之后,重新生成 skills/ai-finance.md 的工具参考
```

---

## 远程 MCP 接入

MCP Server 使用 **Streamable HTTP 传输**,供 Claude Code、自建 Agent 系统等远程调用记账和投资工具。

### 1. 创建接入令牌

登录网页,点侧边栏 **🔑 令牌** → 新建令牌:

- **每个外部系统建一个**,名字写清楚是谁在用;不用了随时吊销,吊销**立即生效**(已连着的会话也会断)
- **权限**:只读(只能查账、看持仓,看不到写操作的工具)或读写(还能记账、删除、改预算、改持仓)
- **有效期**:30 天 / 90 天 / 1 年 / 不过期
- 创建时要再输一次登录密码;令牌**只显示一次**,服务器只存它的哈希
- 列表里能看到每个令牌最近一次使用的时间和来源 IP

请求时带上 `Authorization: Bearer <令牌>`。以前的「用户名:密码」方式已停用。同一 IP 认证失败过多会被暂时拒绝(和网页登录共用次数限制)。

### 2. 地址:建议走 HTTPS

令牌是长期凭据,不要用明文 HTTP 在公网上传。推荐让 Nginx 转发,MCP 端口只监听本机:

```nginx
location /mcp {
    proxy_pass http://127.0.0.1:5001;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_buffering off;          # MCP 用流式回复
    proxy_read_timeout 3600s;
}
```

`backend/.env` 里设 `MCP_HOST=127.0.0.1`(不再对外开放 5001)和 `MCP_PUBLIC_URL=https://<你的域名>`,地址就是 `https://<你的域名>/mcp`,网页的令牌页面也会显示它。前面有 Cloudflare 且开了机器人防护的话,给 `/mcp` 加一条跳过规则,否则 Agent 的请求可能被拦。

### 3. 客户端配置

Claude Code(`~/.claude.json`):

```json
{
  "mcpServers": {
    "ai-finance": {
      "type": "http",
      "url": "https://<你的域名>/mcp",
      "headers": { "Authorization": "Bearer aif_..." }
    }
  }
}
```

其他支持 Streamable HTTP 和自定义请求头的 MCP 客户端同样配置。不支持 MCP 的 Agent 可以用 `skills/finance_client.py`(命令行或 Python import,工具清单从服务器实时读取):

```bash
export FINANCE_MCP_URL=https://<你的域名>/mcp FINANCE_TOKEN=aif_...
python skills/finance_client.py list
```

### 工具列表

全部工具和参数见 [`skills/ai-finance.md`](skills/ai-finance.md),那一段由代码生成,和服务器实际提供的一致。把它复制到 `~/.claude/skills/ai-finance.md`,在 Claude Code 里执行 `/ai-finance` 即可让 Agent 了解调用规范。

注意:通过 MCP 调用的写操作(记账、删除、改预算、改持仓)**直接生效**,不像 App 里那样先出确认卡片。只想让外部系统查数据,就给它只读令牌。

---

## 管理员功能

管理员登录后可在侧边菜单访问「用户管理」页面，也可直接调用以下接口：

- `GET /api/users`：查看所有普通用户
- `PUT /api/users/<id>/password`：修改指定用户密码
- `POST /api/users/batch_delete`：批量删除用户（参数 `user_ids` 为 ID 数组）

---

## License

MIT
