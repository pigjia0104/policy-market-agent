# Policy Market Agent — 项目上下文

## 项目简介
面向散户的政策影响分析智能体。用户提问某政策对股市/行业/个股的影响，Agent 自主多轮推理，
调用真实金融数据，输出量化分析和投资建议，形成"获取政策→分析数据→给出决策"完整闭环。

---

## 技术栈

| 层 | 技术 |
|----|------|
| Agent 推理 | Anthropic Python SDK（DMXAPI 代理） + 自建 ReAct 循环 |
| MCP 工具层 | FastMCP + AKShare（金融数据） + Brave Search（政策搜索） |
| 后端框架 | FastAPI + uvicorn + sse-starlette |
| 数据库 | PostgreSQL + SQLAlchemy（asyncio）+ Alembic 迁移 |
| 认证 | JWT（python-jose）+ bcrypt |
| 前端 | React 18 + TypeScript + Vite + Tailwind CSS |
| 状态管理 | Zustand |
| 可视化 | ECharts（echarts-for-react） |
| 部署 | Railway（后端+DB）+ Vercel（前端） |
| CI/CD | GitHub Actions |

---

## DMXAPI 接入方式

```python
import os
os.environ["ANTHROPIC_BASE_URL"] = "https://www.dmxapi.cn"
os.environ["ANTHROPIC_API_KEY"] = "<DMXAPI_KEY>"
# 之后正常使用 anthropic Python SDK 即可，无需其他改动
```

模型：`claude-sonnet-4-6`（默认），重要分析可用 `claude-opus-4-6`

---

## 架构图

```
React 前端（Vercel）
    ↕ HTTPS / SSE
FastAPI 后端（Railway）
    ├── JWT 鉴权
    ├── Agent ReAct 循环（Anthropic SDK via DMXAPI）
    │     └── 并发调用工具
    └── FastMCP 工具层
          ├── AKShare Tools（股价/基本面/行业/宏观）
          └── Brave Search Tools（政策/新闻）
PostgreSQL（Railway 插件）
    ├── users
    ├── conversations
    └── messages（含 full_log JSON）
```

---

## 目录结构

```
policy-market-agent/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── auth.py            # 注册/登录/me
│   │   │   ├── chat.py            # SSE 流式对话
│   │   │   └── conversations.py   # 历史记录 CRUD
│   │   ├── agent/
│   │   │   ├── engine.py          # ReAct 推理循环（核心）
│   │   │   ├── prompts.py         # 系统 Prompt
│   │   │   └── formatter.py       # 工具结果 → SSE 可视化事件
│   │   ├── mcp/
│   │   │   ├── server.py          # FastMCP 工具注册入口
│   │   │   ├── akshare_tools.py   # AKShare 工具定义
│   │   │   └── brave_tools.py     # Brave Search 工具定义
│   │   ├── db/
│   │   │   ├── models.py          # ORM 模型
│   │   │   └── session.py         # AsyncSession 工厂
│   │   ├── core/
│   │   │   ├── config.py          # 环境变量（pydantic Settings）
│   │   │   └── security.py        # JWT 签发/验证
│   │   └── main.py                # FastAPI app 入口
│   ├── alembic/                   # 数据库迁移
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── api/                   # axios 封装
│   │   ├── components/
│   │   │   ├── Chat/
│   │   │   │   ├── MessageList.tsx
│   │   │   │   ├── ToolCallCard.tsx   # 工具调用可折叠展示
│   │   │   │   ├── ThinkingBlock.tsx  # 推理过程展示
│   │   │   │   ├── ChartBlock.tsx     # ECharts 图表
│   │   │   │   └── TableBlock.tsx     # 基本面数据表格
│   │   │   ├── Auth/
│   │   │   └── Sidebar/               # 历史对话侧边栏
│   │   ├── hooks/
│   │   │   └── useSSEChat.ts          # SSE 流式 hook
│   │   └── store/                     # Zustand
│   └── Dockerfile
├── .github/workflows/deploy.yml
├── docker-compose.yml
├── .env.example
├── .gitignore
└── CLAUDE.md
```

---

## SSE 事件协议

后端通过 SSE 推送以下事件类型，前端按类型路由到对应组件：

```typescript
type SSEEvent =
  | { type: "thinking";    content: string }
  | { type: "tool_call";   tool: string; args: Record<string, any> }
  | { type: "tool_result"; tool: string; content: string; success: boolean }
  | { type: "text";        delta: string }           // 流式文本 delta
  | { type: "meta";        output_mode: "conclusion" | "report" | "asking" }
  | { type: "chart";       chartType: "kline" | "bar" | "line"; data: any }
  | { type: "table";       columns: string[]; rows: any[][] }
  | { type: "done";        message_id: string }
  | { type: "error";       message: string }
```

---

## FastMCP 工具清单

### Brave Search（2 个）

| 工具名 | 说明 |
|--------|------|
| `search_policy_news` | 政策原文/解读/新闻 |
| `search_financial_news` | 财经新闻 |

### AKShare — 新浪接口（5 个，无并发风险）

| 工具名 | AKShare 接口 | 说明 |
|--------|-------------|------|
| `get_index_realtime` | `stock_zh_index_spot_sina` | 大盘指数实时行情（5 分钟缓存） |
| `get_index_price` | `stock_zh_index_daily` | 指数历史日K（支持 start_date/end_date） |
| `get_stock_realtime` | `stock_zh_a_spot` | 个股实时行情（5 分钟缓存，全市场拉取） |
| `get_stock_price` | `stock_zh_a_daily` | 个股历史日K（前复权） |
| `compare_stock_performance` | `stock_zh_a_daily` | 多股涨跌对比 |

### AKShare — 同花顺接口（1 个）

| 工具名 | AKShare 接口 | 说明 |
|--------|-------------|------|
| `get_stock_fundamental` | `stock_financial_abstract_new_ths` | 个股基本面（年度财务指标，长表 pivot 转宽表） |

### AKShare — 东财接口（6 个，均走 `_call_em` 保护）

| 工具名 | AKShare 接口 | 说明 |
|--------|-------------|------|
| `get_industry_stocks` | `stock_board_industry_cons_em` | 行业成分股列表 |
| `get_concept_stocks` | `stock_board_concept_cons_em` | 概念板块成分股 |
| `get_fund_flow` | `stock_market_fund_flow` / `stock_sector_fund_flow_rank` / `stock_sector_fund_flow_hist` / `stock_concept_fund_flow_hist` | 大盘/行业/概念/地域资金流向 |
| `get_stock_fund_flow` | `stock_individual_fund_flow` / `stock_individual_fund_flow_rank` | 个股资金流历史 + 全市场资金流排行 |
| `get_main_fund_flow_rank` | `stock_main_fund_flow` | 主力净流入多周期排名 |
| `get_stock_news` | `stock_news_em` | 个股近期新闻 |

### AKShare — 交易所接口（1 个）

| 工具名 | AKShare 接口 | 说明 |
|--------|-------------|------|
| `get_market_overview` | `stock_sse_summary` + `stock_szse_summary` | 沪深两市市场总貌 |

### AKShare — 宏观数据（1 个，来源混杂）

| 工具名 | 说明 |
|--------|------|
| `get_macro_indicator` | PMI/CPI/PPI/GDP/LPR/M2/社融/进出口（11 种指标） |

**工具总计：16 个**（2 Brave + 14 AKShare）

---

## 数据库模型

```python
class User:          id, email, hashed_password, created_at
class Conversation:  id, user_id, title, created_at, updated_at
class Message:
    id, conversation_id
    role      # "user" | "assistant"
    content   # 展示给用户的文本（用户问题 / 最终回答）
    full_log  # JSON，完整推理链（tool_calls + results），用于 bad case 追溯
    created_at
```

---

## 关键设计决策（已确认）

1. **Agent 推理**：用 Anthropic SDK 自建 ReAct 循环，而非 claude_agent_sdk
   - claude_agent_sdk 是 CLI 工具封装，工具集面向代码，不适合嵌入 Web 多用户场景

2. **历史传递策略**：多轮对话传给 Claude 的 messages 只含文本对（user/assistant），
   不传 tool_use/tool_result 中间过程，节省 context
   - 前提：系统 Prompt 约束 Claude 把关键量化数据写进最终回答

3. **日志存储**：Message.full_log 存完整推理链（含所有工具调用），用于 bad case 调试
   - 存储和传递是两件事，存全量、传精简

4. **自适应输出**：系统 Prompt 定义意图识别规则
   - 含"详细/分析/报告" → 完整报告
   - 含"哪些/推荐/利好" → 核心结论
   - 意图不明 → 先输出核心结论，推送 `meta: {output_mode: "asking"}`
   - 前端收到 asking 时渲染快捷确认按钮

5. **可视化**：Agent 通过 SSE chart/table 事件推送结构化数据，前端负责渲染
   - 不在服务端生成图表，前端做事件类型→组件路由

6. **目标市场**：A 股为主（沪深港三市），架构预留全球扩展接口

7. **部署**：Railway（后端+PostgreSQL）+ Vercel（前端）

---

## 东财接口保护机制

东财（eastmoney）接口高频并发容易被封 IP，所有东财调用统一走 `_call_em()` 函数：

```
_call_em(fn, *args, cache_key=..., ttl=..., max_retries=2, **kwargs)
  1. 查 TTL 缓存 → 命中直接返回
  2. 全局速率限制（threading.Lock + 0.6s 最小间隔）
  3. 失败自动重试（最多 2 次，指数退避 1.5s / 3.0s）
  4. 成功后写缓存
```

**缓存 TTL 分级：**
| 数据类型 | TTL | 常量 |
|---------|-----|------|
| 行业/概念名称列表 | 1 小时 | `_TTL_BOARD_NAMES` |
| 行业/概念成分股 | 30 分钟 | `_TTL_BOARD_STOCKS` |
| 资金流向数据 | 5 分钟 | `_TTL_FUND_FLOW` |
| 个股新闻 | 3 分钟 | `_TTL_NEWS` |

**新浪接口也有模块级缓存**（与东财保护独立）：
- `_get_index_spot_df()`：指数实时行情，5 分钟
- `_get_spot_df()`：个股实时行情（全市场 ~30s 拉取），5 分钟

---

## 已知问题与踩坑记录

1. **DMXAPI base_url 不含 `/v1`**：Anthropic SDK 自动追加 `/v1`，
   base_url 设为 `https://www.dmxapi.cn`，不要写 `https://www.dmxapi.cn/v1`

2. **AKShare API 改名**：`stock_a_lg_indicator` → `stock_a_indicator_lg`，
   需关注 AKShare 版本更新的 breaking changes

3. **新浪 `stock_zh_a_daily` 日期列为毫秒时间戳**：
   需 `pd.to_datetime(df["date"], unit="ms")` 转换

4. **新浪 `stock_zh_a_spot` 全市场拉取约 30 秒**：
   必须用模块级缓存避免重复拉取

5. **Brave Search 国内需代理**：通过 `HTTP_PROXY` 环境变量 + httpx proxy 参数

6. **FastMCP 3.x `@mcp.tool()` 装饰器**：注册同步函数，FastMCP 自动线程池执行

7. **`full_log` 序列化**：Anthropic SDK 返回的 `response.content` 是 SDK 对象，
   需 `block.model_dump()` 转为可序列化 dict

---

## 系统 Prompt 核心约束（待在 prompts.py 完整实现）

```
三阶段推理：政策解读 → 数据核查 → 投资建议

输出规则：
- 始终先输出【核心结论】（≤3条，含具体股票代码和关键数值）
- 每次分析必须在结论中列出股票代码、核心量化指标数值，不得只给定性描述
- 意图识别：
  · 含"详细/分析/报告/全面/为什么" → 输出完整分析报告
  · 含"哪些/推荐/利好/影响" → 仅输出核心结论
  · 意图不明 → 核心结论 + 询问是否需要完整分析
```

---

## 任务清单

### Milestone 1 — 核心链路（已完成）
- [x] #1  初始化项目结构
- [x] #2  FastMCP 工具层（AKShare）
- [x] #3  FastMCP 工具层（Brave Search）
- [x] #4  Agent 系统 Prompt 设计
- [x] #5  Agent ReAct 推理循环
- [x] #6  输出 formatter（数据→可视化事件）
- [x] #7  FastAPI + SSE 接口（无鉴权版）
- [x] #8  React 基础对话 UI
- [x] #9  ✓ Milestone 1 联调

### Milestone 2 — 用户系统（已回滚，待重新实现）
- [ ] #10 数据库模型（User/Conversation/Message）
- [ ] #11 JWT 注册/登录接口
- [ ] #12 对话历史 CRUD 接口
- [ ] #13 多轮对话上下文传递
- [ ] #14 ✓ Milestone 2 联调

### Milestone 3 — 体验完善
- [ ] #15 前端可视化组件（ECharts）
- [ ] #16 自适应输出 + 快捷确认按钮
- [ ] #17 错误处理与边界情况

### Milestone 4 — 上线
- [ ] #18 Docker 配置
- [ ] #19 Railway + Vercel 部署
- [ ] #20 GitHub Actions CI/CD + README

---

## 环境变量（参考 .env.example）

```
# Claude / DMXAPI
DMXAPI_KEY=sk-...
DMXAPI_BASE_URL=https://www.dmxapi.cn
CLAUDE_MODEL=claude-sonnet-4-6

# Brave Search
BRAVE_API_KEY=...

# 数据库
DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/dbname

# JWT
JWT_SECRET=...
JWT_EXPIRE_MINUTES=10080

# CORS
FRONTEND_URL=http://localhost:5173
```
