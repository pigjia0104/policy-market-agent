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

| 工具名 | 数据源 | 说明 |
|--------|--------|------|
| `search_policy_news` | Brave Search | 政策原文/解读/新闻 |
| `search_financial_news` | Brave Search | 财经新闻 |
| `get_stock_price` | AKShare | 实时/历史股价、K 线 |
| `get_stock_fundamental` | AKShare | PE/PB/ROE/营收等 |
| `get_industry_stocks` | AKShare | 行业成分股列表 |
| `get_industry_fund_flow` | AKShare | 行业资金流向 |
| `get_concept_stocks` | AKShare | 政策概念板块成分股 |
| `get_macro_indicator` | AKShare | PMI/CPI/利率/社融 |
| `get_stock_news` | AKShare | 个股近期新闻 |
| `compare_stock_performance` | AKShare | 多股涨跌对比 |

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

### Milestone 1 — 核心链路
- [ ] #1  初始化项目结构（当前任务）
- [ ] #2  FastMCP 工具层（AKShare）
- [ ] #3  FastMCP 工具层（Brave Search）
- [ ] #4  Agent 系统 Prompt 设计
- [ ] #5  Agent ReAct 推理循环
- [ ] #6  输出 formatter（数据→可视化事件）
- [ ] #7  FastAPI + SSE 接口（无鉴权版）
- [ ] #8  React 基础对话 UI
- [ ] #9  ✓ Milestone 1 联调

### Milestone 2 — 用户系统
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
