"""Resolve tenant/contact/conversation, persist the inbound message, apply the AI gate."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Contact, Conversation, Message, Tenant
from app.pipeline.context import PipelineContext


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    tenant = db.scalar(
        select(Tenant).where(Tenant.whatsapp_phone_number_id == ctx.phone_number_id)
    )
    if tenant is None:
        ctx.stop = True  # message from a number we don't serve — ignore
        return ctx
    ctx.tenant = tenant

    contact = db.scalar(
        select(Contact).where(Contact.tenant_id == tenant.id, Contact.wa_phone == ctx.wa_from)
    )
    if contact is None:
        contact = Contact(tenant_id=tenant.id, wa_phone=ctx.wa_from)
        db.add(contact)
        db.flush()
    ctx.contact = contact

    conversation = db.scalar(
        select(Conversation)
        .where(
            Conversation.tenant_id == tenant.id,
            Conversation.contact_id == contact.id,
            Conversation.status != "closed",
        )
        .order_by(Conversation.created_at.desc())
    )
    if conversation is None:
        conversation = Conversation(tenant_id=tenant.id, contact_id=contact.id)
        db.add(conversation)
        db.flush()
    ctx.conversation = conversation

    db.add(
        Message(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            direction="in",
            sender="customer",
            type=ctx.msg_type,  # text/audio/image/document; media stage fills transcript next
            content=ctx.text,
        )
    )
    contact.last_active_at = datetime.now(timezone.utc)
    db.commit()

    # AI-enabled gate (spec §4 step 0): owner disabled AI for this chat -> persist only, no reply.
    if not conversation.ai_enabled:
        ctx.stop = True
    return ctx
