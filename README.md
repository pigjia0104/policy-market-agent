# Policy Market Agent — 政策市场分析智能体

面向散户的 **政策影响分析 AI Agent**。输入一条政策相关的问题，Agent 自主多轮推理，调用真实 A 股金融数据，输出量化分析和投资建议。

```
用户："光伏补贴新政对哪些股票利好？"

Agent 自动执行：
  1. 搜索政策原文 → Brave Search
  2. 查光伏概念成分股 → AKShare
  3. 拉取龙头股实时行情 + 历史走势 → AKShare
  4. 查行业资金流向 → AKShare
  5. 输出：核心结论 + 推荐标的 + 量化数据
```

## 架构

```
React 前端（Vite + Tailwind）
    ↕ SSE 流式传输
FastAPI 后端
    ├── Agent ReAct 循环（Anthropic Claude via DMXAPI）
    └── FastMCP 工具层（16 个工具）
          ├── AKShare（14 个）— 股价/指数/基本面/资金流/宏观
          └── Brave Search（2 个）— 政策搜索/财经新闻
```

## 工具清单

| 工具 | 数据源 | 说明 |
|------|--------|------|
| `get_index_realtime` | 新浪 | 大盘指数实时行情（5 分钟缓存） |
| `get_index_price` | 新浪 | 指数历史日K（支持日期范围） |
| `get_stock_realtime` | 新浪 | 个股实时行情（5 分钟缓存） |
| `get_stock_price` | 新浪 | 个股历史日K（前复权） |
| `compare_stock_performance` | 新浪 | 多股涨跌对比 |
| `get_stock_fundamental` | 同花顺 | 个股基本面（年度财务指标） |
| `get_industry_stocks` | 东财 | 行业成分股列表 |
| `get_concept_stocks` | 东财 | 概念板块成分股 |
| `get_fund_flow` | 东财 | 大盘/行业/概念资金流向 |
| `get_stock_fund_flow` | 东财 | 个股资金流历史 + 排行 |
| `get_main_fund_flow_rank` | 东财 | 主力净流入多周期排名 |
| `get_stock_news` | 东财 | 个股近期新闻 |
| `get_market_overview` | 交易所 | 沪深两市市场总貌 |
| `get_macro_indicator` | 混合 | PMI/CPI/GDP/LPR 等 11 种宏观指标 |
| `search_policy_news` | Brave | 政策原文/解读/新闻 |
| `search_financial_news` | Brave | 财经新闻搜索 |

## 快速开始

### 前置条件

- Python 3.11+
- Node.js 18+
- [DMXAPI](https://www.dmxapi.cn) API Key（Claude 代理）
- [Brave Search](https://brave.com/search/api/) API Key

### 1. 克隆项目

```bash
git clone https://github.com/pigjia0104/policy-market-agent.git
cd policy-market-agent
```

### 2. 后端

```bash
cd backend

# 创建虚拟环境
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp ../.env.example .env
# 编辑 .env，填入你的 API Key：
#   DMXAPI_KEY=sk-your-key
#   BRAVE_API_KEY=your-brave-key

# 启动
uvicorn app.main:app --reload --port 8000
```

### 3. 前端

```bash
cd frontend

# 安装依赖
npm install

# 启动开发服务器
npm run dev
```

打开 http://localhost:5173，开始对话。

## 项目结构

```
policy-market-agent/
├── backend/
│   ├── app/
│   │   ├── agent/
│   │   │   ├── engine.py          # ReAct 推理循环（核心）
│   │   │   ├── prompts.py         # 系统 Prompt
│   │   │   └── formatter.py       # 工具结果 → SSE 事件
│   │   ├── api/
│   │   │   └── chat.py            # SSE 流式对话接口
│   │   ├── mcp/
│   │   │   ├── server.py          # FastMCP 工具注册
│   │   │   ├── akshare_tools.py   # 14 个 AKShare 工具
│   │   │   └── brave_tools.py     # 2 个 Brave Search 工具
│   │   ├── core/
│   │   │   └── config.py          # 环境变量配置
│   │   └── main.py                # FastAPI 入口
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/Chat/       # 对话 UI 组件
│   │   ├── hooks/useSSEChat.ts    # SSE 流式 Hook
│   │   └── store/                 # Zustand 状态管理
│   └── package.json
├── .env.example
├── CLAUDE.md                      # 项目详细上下文
└── README.md
```

## SSE 事件协议

后端通过 Server-Sent Events 实时推送推理过程：

| 事件类型 | 说明 |
|---------|------|
| `thinking` | Agent 推理过程 |
| `tool_call` | 工具调用（工具名 + 参数） |
| `tool_result` | 工具返回结果 |
| `text` | 流式文本输出（delta） |
| `chart` | 图表数据（K线/柱状图/折线图） |
| `table` | 表格数据（基本面等） |
| `done` | 响应完成 |
| `error` | 错误信息 |

## 东财接口保护

东财（EastMoney）接口高频调用容易被封 IP，所有东财调用统一走 `_call_em()` 保护：

- **速率限制**：全局锁，任意两次请求间隔 ≥ 0.6 秒
- **TTL 缓存**：成分股 30 分钟 / 名称列表 1 小时 / 资金流 5 分钟 / 新闻 3 分钟
- **自动重试**：失败最多重试 2 次，指数退避（1.5s → 3.0s）

## 技术栈

| 层 | 技术 |
|----|------|
| Agent 推理 | Anthropic Claude（DMXAPI 代理）+ 自建 ReAct 循环 |
| 工具层 | FastMCP + AKShare + Brave Search |
| 后端 | FastAPI + uvicorn + sse-starlette |
| 前端 | React 18 + TypeScript + Vite + Tailwind CSS |
| 状态管理 | Zustand |
| 可视化 | ECharts |

## License

MIT
