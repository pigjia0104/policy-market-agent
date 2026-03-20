"""
SSE 流式对话接口（多轮对话版）

POST /api/chat → SSE 事件流
请求体：{ "message": "...", "conversation_id": 123 | null }
响应：text/event-stream
"""

from __future__ import annotations

from typing import Any, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import run_agent
from app.api.auth import get_current_user
from app.core.security import TokenData
from app.db.models import Conversation, Message
from app.db.session import get_db, _async_session_factory
from sse_starlette.sse import EventSourceResponse

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str
    conversation_id: int | None = None


@router.post("")
async def chat(req: ChatRequest, user: TokenData = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """SSE 流式对话入口，支持多轮上下文。"""

    # ── 获取或创建 conversation ──────────────────────
    if req.conversation_id:
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == req.conversation_id,
                Conversation.user_id == user.user_id,
            )
        )
        conv = result.scalar_one_or_none()
        if conv is None:
            raise HTTPException(status_code=404, detail="对话不存在")
    else:
        conv = Conversation(user_id=user.user_id, title=req.message[:50])
        db.add(conv)
        await db.commit()
        await db.refresh(conv)

    conv_id = conv.id

    # ── 加载历史文本对 ──────────────────────────────
    await db.refresh(conv, ["messages"])
    history = [
        {"role": m.role, "content": m.content}
        for m in conv.messages
        if m.role in ("user", "assistant") and m.content
    ]

    # ── 保存用户消息 ────────────────────────────────
    user_msg = Message(conversation_id=conv_id, role="user", content=req.message)
    db.add(user_msg)
    await db.commit()

    # ── 构建 SSE generator（使用独立 session 保存 assistant 消息）───
    async def event_generator() -> AsyncGenerator[dict[str, Any], None]:
        # 每个事件yield前，先把当前 session 状态 flush
        try:
            async for event in run_agent(req.message, history):
                if event.get("type") == "done":
                    # 保存 assistant 最终回复
                    async with _async_session_factory() as session:
                        msg = Message(
                            conversation_id=conv_id,
                            role="assistant",
                            content=event.get("full_text", ""),
                        )
                        session.add(msg)
                        await session.commit()
                    # full_log 不发前端
                    event = {k: v for k, v in event.items() if k != "full_log"}
                yield event
        except Exception as e:
            yield {"type": "error", "message": f"Agent 异常：{e}"}

    return EventSourceResponse(event_generator(), media_type="text/event-stream")
