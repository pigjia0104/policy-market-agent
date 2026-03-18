"""
Brave Search 工具 — 通过 FastMCP 注册

提供政策新闻搜索和财经新闻搜索两个工具。
使用 Brave Web Search API (https://api.search.brave.com/res/v1/web/search)。
"""

from __future__ import annotations

import httpx

from app.core.config import settings
from app.mcp.server import mcp

_BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"


def _brave_search(query: str, count: int = 8, freshness: str | None = None) -> str:
    """
    调用 Brave Search API，返回格式化的搜索结果文本。

    Args:
        query: 搜索关键词
        count: 返回条数（最大 20）
        freshness: 时效过滤，如 "pd"（过去24h）、"pw"（过去一周）、"pm"（过去一月）
    """
    if not settings.BRAVE_API_KEY:
        return "错误：未配置 BRAVE_API_KEY，无法执行搜索"

    params: dict[str, str | int] = {
        "q": query,
        "count": min(count, 20),
        "search_lang": "zh-hans",
        "text_decorations": "false",
    }
    if freshness:
        params["freshness"] = freshness

    headers = {
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "X-Subscription-Token": settings.BRAVE_API_KEY,
    }

    # 代理配置（国内访问 Brave API 需要）
    proxy = settings.HTTP_PROXY or None

    try:
        resp = httpx.get(
            _BRAVE_ENDPOINT, params=params, headers=headers,
            timeout=30, proxy=proxy,
        )
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPStatusError as e:
        return f"Brave Search 请求失败（HTTP {e.response.status_code}）：{e.response.text[:200]}"
    except Exception as e:
        return f"Brave Search 请求异常：{e}"

    results = data.get("web", {}).get("results", [])
    if not results:
        return f"未搜索到与 '{query}' 相关的结果"

    lines = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "")
        url = r.get("url", "")
        desc = r.get("description", "")
        age = r.get("age", "")
        age_str = f" ({age})" if age else ""
        lines.append(f"[{i}] {title}{age_str}\n    {desc}\n    来源：{url}")

    return "\n\n".join(lines)


# ── MCP 工具注册 ────────────────────────────────────


@mcp.tool()
def search_policy_news(query: str, count: int = 8) -> str:
    """搜索政策原文、政策解读和相关新闻。
    用于了解某项政策的具体内容、官方解读、市场反应。
    会自动限定为最近一个月内的结果，保证时效性。

    Args:
        query: 政策相关搜索词，如 "新能源补贴政策 2024"、"央行降准"、"碳中和政策"
        count: 返回结果数量，默认 8，最大 20
    """
    full_query = f"{query} 政策"
    return _brave_search(full_query, count=count, freshness="pm")


@mcp.tool()
def search_financial_news(query: str, count: int = 8) -> str:
    """搜索财经新闻和市场分析文章。
    用于获取某个行业、公司或话题的最新市场观点和新闻报道。
    会自动限定为最近一周内的结果。

    Args:
        query: 财经搜索词，如 "光伏行业 市场分析"、"宁德时代 业绩"、"半导体 出口管制"
        count: 返回结果数量，默认 8，最大 20
    """
    full_query = f"{query} 财经"
    return _brave_search(full_query, count=count, freshness="pw")
