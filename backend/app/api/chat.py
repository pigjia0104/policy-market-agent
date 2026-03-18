"""
SSE 流式对话接口（无鉴权版 — Milestone 1）

POST /api/chat → SSE 事件流
请求体：{ "message": "...", "history": [...] }
响应：text/event-stream，每个事件是一行 JSON
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.agent.engine import run_agent

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str
    history: list[dict[str, str]] | None = None


@router.post("")
async def chat(req: ChatRequest):
    """
    接收用户消息，返回 SSE 事件流。

    前端通过 EventSource 或 fetch + ReadableStream 消费：
      - 每个 SSE 事件的 data 字段是一个 JSON 对象
      - event 字段对应 SSE 事件类型（text / tool_call / done 等）
    """
    return EventSourceResponse(
        _event_generator(req.message, req.history),
        media_type="text/event-stream",
    )


async def _event_generator(
    message: str,
    history: list[dict[str, str]] | None,
):
    """将 engine 的事件 dict 转为 SSE data 行。"""
    try:
        async for event in run_agent(message, history):
            # full_log 仅供服务端持久化，不发给前端
            sse_event = {k: v for k, v in event.items() if k != "full_log"}
            yield {
                "event": event.get("type", "message"),
                "data": json.dumps(sse_event, ensure_ascii=False, default=str),
            }
    except Exception as e:
        yield {
            "event": "error",
            "data": json.dumps(
                {"type": "error", "message": f"服务端异常：{e}"},
                ensure_ascii=False,
            ),
        }
