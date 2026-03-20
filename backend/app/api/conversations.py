"""对话历史 CRUD"""

import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.core.security import TokenData
from app.db.models import Conversation, Message
from app.db.session import get_db

router = APIRouter(prefix="/conversations", tags=["conversations"])


# ── 模型 ───────────────────────────────────────────


class MessageResponse(BaseModel):
    id: int
    role: str
    content: str
    created_at: str

    @classmethod
    def from_orm(cls, m: Message) -> "MessageResponse":
        return cls(
            id=m.id,
            role=m.role,
            content=m.content,
            created_at=m.created_at.isoformat() if m.created_at else "",
        )


class ConversationResponse(BaseModel):
    id: int
    title: str
    created_at: str
    updated_at: str
    messages: list[MessageResponse] = []


class CreateConversationRequest(BaseModel):
    title: str = "新对话"


class RenameConversationRequest(BaseModel):
    title: str


# ── 路由 ───────────────────────────────────────────


@router.get("", response_model=list[ConversationResponse])
async def list_conversations(
    user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取当前用户所有对话（不含消息详情）。"""
    result = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == user.user_id)
        .order_by(Conversation.updated_at.desc())
    )
    convs = result.scalars().all()
    return [
        ConversationResponse(
            id=c.id,
            title=c.title,
            created_at=c.created_at.isoformat() if c.created_at else "",
            updated_at=c.updated_at.isoformat() if c.updated_at else "",
            messages=[],
        )
        for c in convs
    ]


@router.get("/{conversation_id}", response_model=ConversationResponse)
async def get_conversation(
    conversation_id: int,
    user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取某个对话及其所有消息。"""
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.user_id,
        )
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="对话不存在")

    await db.refresh(conv, ["messages"])
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at.isoformat() if conv.created_at else "",
        updated_at=conv.updated_at.isoformat() if conv.updated_at else "",
        messages=[MessageResponse.from_orm(m) for m in conv.messages],
    )


@router.post("", response_model=ConversationResponse)
async def create_conversation(
    req: CreateConversationRequest,
    user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """创建新对话。"""
    conv = Conversation(user_id=user.user_id, title=req.title)
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at.isoformat() if conv.created_at else "",
        updated_at=conv.updated_at.isoformat() if conv.updated_at else "",
        messages=[],
    )


@router.patch("/{conversation_id}", response_model=ConversationResponse)
async def rename_conversation(
    conversation_id: int,
    req: RenameConversationRequest,
    user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """重命名对话标题。"""
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.user_id,
        )
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="对话不存在")

    conv.title = req.title
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at.isoformat() if conv.created_at else "",
        updated_at=conv.updated_at.isoformat() if conv.updated_at else "",
        messages=[],
    )


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: int,
    user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """删除对话（级联删除所有消息）。"""
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.user_id,
        )
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="对话不存在")

    await db.delete(conv)
    await db.commit()
    return {"ok": True}
