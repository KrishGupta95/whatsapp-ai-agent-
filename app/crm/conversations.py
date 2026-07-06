"""Conversation CRUD + append/read messages within a conversation."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import crud
from app.database import get_db
from app.deps import get_tenant_id
from app.models import Contact, Conversation, Message
from app.schemas import (
    ConversationCreate,
    ConversationRead,
    ConversationUpdate,
    MessageCreate,
    MessageRead,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.post("", response_model=ConversationRead, status_code=201)
def create_conversation(
    body: ConversationCreate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.get_or_404(db, Contact, tenant_id, body.contact_id)  # contact must be same tenant
    return crud.save(db, Conversation(tenant_id=tenant_id, **body.model_dump()))


@router.get("", response_model=list[ConversationRead])
def list_conversations(
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
    contact_id: UUID | None = None,
    status: str | None = None,
):
    return crud.list_scoped(db, Conversation, tenant_id, contact_id=contact_id, status=status)


@router.get("/{conversation_id}", response_model=ConversationRead)
def get_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    return crud.get_or_404(db, Conversation, tenant_id, conversation_id)


@router.patch("/{conversation_id}", response_model=ConversationRead)
def update_conversation(
    conversation_id: UUID,
    body: ConversationUpdate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    conv = crud.get_or_404(db, Conversation, tenant_id, conversation_id)
    crud.apply_update(conv, body.model_dump(exclude_unset=True))
    return crud.save(db, conv)


@router.post("/{conversation_id}/enable-ai", response_model=ConversationRead)
def enable_ai(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    """Owner re-enables AI for a chat after an escalation (spec §7): AI resumes this chat."""
    conv = crud.get_or_404(db, Conversation, tenant_id, conversation_id)
    conv.ai_enabled = True
    conv.status = "ai_active"
    return crud.save(db, conv)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.remove(db, crud.get_or_404(db, Conversation, tenant_id, conversation_id))


@router.post("/{conversation_id}/messages", response_model=MessageRead, status_code=201)
def add_message(
    conversation_id: UUID,
    body: MessageCreate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.get_or_404(db, Conversation, tenant_id, conversation_id)
    return crud.save(
        db, Message(tenant_id=tenant_id, conversation_id=conversation_id, **body.model_dump())
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.get_or_404(db, Conversation, tenant_id, conversation_id)
    return crud.list_scoped(db, Message, tenant_id, conversation_id=conversation_id)
