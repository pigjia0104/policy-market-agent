"""
FastMCP 工具注册入口 + Anthropic SDK 桥接

架构说明：
  - 本模块创建 FastMCP 实例，akshare_tools / brave_tools 在各自模块用
    @mcp.tool() 注册工具
  - Agent 引擎通过 get_anthropic_tools() 获取 Anthropic 格式的工具定义，
    通过 call_tool() 按名称执行工具
  - 不需要启动 MCP server，全部 in-process 调用
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastmcp import FastMCP

logger = logging.getLogger(__name__)

# ── 工具调用配置 ──────────────────────────────────
TOOL_TIMEOUT = 30  # 单个工具调用最大秒数
TOOL_MAX_RETRIES = 2  # 最大重试次数（含首次）
RETRY_DELAY = 1.0  # 重试间隔秒数

# ── FastMCP 实例（全局单例）──────────────────────────
mcp = FastMCP("policy-market-agent")


# ── Anthropic SDK 桥接 ─────────────────────────────

async def get_anthropic_tools() -> list[dict[str, Any]]:
    """
    将 FastMCP 注册的工具转换为 Anthropic tool 格式。

    返回示例：
    [
        {
            "name": "get_stock_price",
            "description": "获取 A 股历史收盘价…",
            "input_schema": { "type": "object", "properties": {...} }
        },
        ...
    ]
    """
    tools = await mcp.list_tools()
    result = []
    for tool in tools:
        schema = tool.parameters.copy()
        # 移除 FastMCP 自动添加的 $schema 字段，Anthropic 不需要
        schema.pop("$schema", None)
        result.append({
            "name": tool.name,
            "description": tool.description or "",
            "input_schema": schema,
        })
    return result


async def call_tool(name: str, arguments: dict[str, Any]) -> str:
    """
    按名称执行工具，返回纯文本结果。

    带超时保护（30s）和自动重试（最多 2 次）。
    Agent 引擎收到 Claude 的 tool_use 后调用此函数。
    FastMCP 会自动将同步工具放到线程池执行，不阻塞事件循环。
    """
    last_error = ""
    for attempt in range(TOOL_MAX_RETRIES):
        try:
            tool_result = await asyncio.wait_for(
                mcp.call_tool(name, arguments),
                timeout=TOOL_TIMEOUT,
            )
            # ToolResult.content 是 ContentBlock 列表，提取文本
            parts = []
            for block in tool_result.content:
                if hasattr(block, "text"):
                    parts.append(block.text)
                else:
                    parts.append(str(block))
            return "\n".join(parts) if parts else "工具执行完成，无返回内容"
        except asyncio.TimeoutError:
            last_error = f"工具 {name} 执行超时（>{TOOL_TIMEOUT}s）"
            logger.warning(f"{last_error}，第 {attempt + 1}/{TOOL_MAX_RETRIES} 次")
        except Exception as e:
            last_error = f"工具 {name} 执行失败：{e}"
            logger.warning(f"{last_error}，第 {attempt + 1}/{TOOL_MAX_RETRIES} 次")
        # 重试前短暂等待
        if attempt < TOOL_MAX_RETRIES - 1:
            await asyncio.sleep(RETRY_DELAY)

    return last_error


def _ensure_tools_registered():
    """导入工具模块，触发 @mcp.tool() 注册。在应用启动时调用一次。"""
    from app.mcp import akshare_tools as _  # noqa: F401
    from app.mcp import brave_tools as _  # noqa: F401


# 模块加载时自动注册
_ensure_tools_registered()
