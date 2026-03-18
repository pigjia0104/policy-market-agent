"""
ReAct 推理循环（核心引擎）

职责：
  1. 接收用户消息 + 历史文本对
  2. 流式调用 Claude，yield SSE 事件 dict
  3. 遇到 tool_use 时并发执行工具，将结果喂回 Claude
  4. 循环直到 Claude 返回 end_turn 或达到轮次上限
  5. 收集完整推理链（full_log）供持久化

SSE 事件格式参见 CLAUDE.md 的 SSE 事件协议。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, AsyncGenerator

import anthropic

from app.agent.formatter import format_tool_result
from app.agent.prompts import get_system_prompt
from app.core.config import settings
from app.mcp.server import call_tool, get_anthropic_tools

# ── 常量 ────────────────────────────────────────────
MAX_TURNS = 12  # 最大推理轮次（每轮 = 一次 Claude 调用）
MAX_TOKENS = 8192  # 单次响应最大 token


def _make_client() -> anthropic.AsyncAnthropic:
    """创建 Anthropic 异步客户端（通过 DMXAPI 代理）。"""
    return anthropic.AsyncAnthropic(
        api_key=settings.DMXAPI_KEY,
        base_url=settings.DMXAPI_BASE_URL,
    )


def _detect_output_mode(text: str) -> str:
    """根据用户措辞判断输出模式。"""
    report_keywords = ["详细", "分析", "报告", "全面", "为什么", "怎么看"]
    conclusion_keywords = ["哪些", "推荐", "利好", "影响", "买什么"]

    if any(kw in text for kw in report_keywords):
        return "report"
    if any(kw in text for kw in conclusion_keywords):
        return "conclusion"
    return "asking"


# ── 主入口 ──────────────────────────────────────────


async def run_agent(
    user_message: str,
    history: list[dict[str, str]] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """
    运行 Agent 推理循环，yield SSE 事件 dict。

    Args:
        user_message: 用户当前提问
        history: 历史文本对，格式 [{"role": "user", "content": "..."}, ...]
                 只含 user/assistant 文本，不含 tool_use/tool_result

    Yields:
        SSE 事件 dict，type 字段标识事件类型
    """
    client = _make_client()
    tools = await get_anthropic_tools()

    # 构建 messages：历史 + 当前用户消息
    messages: list[dict[str, Any]] = []
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": user_message})

    # 意图检测
    output_mode = _detect_output_mode(user_message)
    yield {"type": "meta", "output_mode": output_mode}

    # 完整推理日志（存入 Message.full_log）
    full_log: list[dict[str, Any]] = []
    all_text_parts: list[str] = []  # 跨轮次累积最终文本

    for turn in range(MAX_TURNS):
        # ── 流式调用 Claude ──────────────────────────
        tool_use_blocks: list[dict[str, Any]] = []
        current_tool_use: dict[str, Any] | None = None
        input_json_parts: list[str] = []

        async with client.messages.stream(
            model=settings.CLAUDE_MODEL,
            max_tokens=MAX_TOKENS,
            system=get_system_prompt(),
            tools=tools,
            messages=messages,
        ) as stream:
            async for event in stream:
                if event.type == "content_block_start":
                    block = event.content_block
                    if block.type == "thinking":
                        yield {"type": "thinking", "content": ""}
                    elif block.type == "tool_use":
                        current_tool_use = {
                            "id": block.id,
                            "name": block.name,
                            "input": {},
                        }
                        input_json_parts = []

                elif event.type == "content_block_delta":
                    delta = event.delta
                    if delta.type == "thinking_delta":
                        yield {"type": "thinking", "content": delta.thinking}
                    elif delta.type == "text_delta":
                        all_text_parts.append(delta.text)
                        yield {"type": "text", "delta": delta.text}
                    elif delta.type == "input_json_delta":
                        input_json_parts.append(delta.partial_json)

                elif event.type == "content_block_stop":
                    if current_tool_use is not None:
                        # 拼接完整的 input JSON
                        raw_json = "".join(input_json_parts)
                        try:
                            current_tool_use["input"] = json.loads(raw_json) if raw_json else {}
                        except json.JSONDecodeError:
                            current_tool_use["input"] = {}
                        tool_use_blocks.append(current_tool_use)
                        yield {
                            "type": "tool_call",
                            "tool": current_tool_use["name"],
                            "args": current_tool_use["input"],
                        }
                        current_tool_use = None

            # 获取完整响应
            response = await stream.get_final_message()

        # 记录日志（将 SDK 对象转为可序列化的 dict）
        content_log = []
        for block in response.content:
            if hasattr(block, "model_dump"):
                content_log.append(block.model_dump())
            else:
                content_log.append(str(block))

        full_log.append({
            "turn": turn,
            "role": "assistant",
            "content": content_log,
            "stop_reason": response.stop_reason,
            "usage": {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
            },
        })

        # ── 判断是否结束 ────────────────────────────
        if response.stop_reason == "end_turn":
            break

        if response.stop_reason != "tool_use":
            # 非预期的 stop_reason（如 max_tokens），结束
            break

        # ── 并发执行工具 ────────────────────────────
        # 先把 assistant 的完整响应追加到 messages
        messages.append({"role": "assistant", "content": response.content})

        async def _exec_tool(block: dict[str, Any]) -> dict[str, Any]:
            result_text = await call_tool(block["name"], block["input"])
            success = not result_text.startswith("工具") and "失败" not in result_text[:20]
            return {
                "tool_use_id": block["id"],
                "name": block["name"],
                "result": result_text,
                "success": success,
            }

        tool_results = await asyncio.gather(
            *[_exec_tool(b) for b in tool_use_blocks]
        )

        # 发送工具结果事件 + 可视化事件 + 构建 tool_result 消息
        tool_result_blocks: list[dict[str, Any]] = []
        for tr in tool_results:
            yield {
                "type": "tool_result",
                "tool": tr["name"],
                "content": tr["result"],
                "success": tr["success"],
            }
            # 尝试转换为 chart/table 可视化事件
            viz_event = format_tool_result(tr["name"], tr["result"])
            if viz_event is not None:
                yield viz_event

            tool_result_blocks.append({
                "type": "tool_result",
                "tool_use_id": tr["tool_use_id"],
                "content": tr["result"],
            })

        messages.append({"role": "user", "content": tool_result_blocks})

        # 记录工具结果日志
        full_log.append({
            "turn": turn,
            "role": "tool_results",
            "results": [
                {"name": tr["name"], "success": tr["success"], "content": tr["result"][:500]}
                for tr in tool_results
            ],
        })

    # ── 完成 ────────────────────────────────────────
    final_text = "".join(all_text_parts)

    yield {
        "type": "done",
        "message_id": str(uuid.uuid4()),
        "full_text": final_text,
        "full_log": full_log,
        "output_mode": output_mode,
    }
