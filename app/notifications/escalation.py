"""Escalate a conversation to a human (spec §7): disable AI for that one chat, record the
escalation, send a professional holding message, and fire owner notifications (email + urgent
log + dashboard websocket). Called by the rules stage (keyword triggers) and by generate (when
the model calls the escalate_to_human tool).
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Escalation, Message, Tenant, User
from app.notifications.email import send_email
from app.notifications.realtime import manager
from app.pipeline.context import PipelineContext
from app.whatsapp.client import send_text

log = logging.getLogger(__name__)

HOLDING_MESSAGE = (
    "Thank you for your question. I want to make sure you get an accurate answer, so I'm "
    "checking this with our senior team member now — please bear with us and we'll get back "
    "to you shortly."
)

# valid Escalation.reason values (spec §3)
_REASONS = ("discount", "human_request", "low_confidence", "frustration", "booking")


def normalize_reason(reason: str | None) -> str:
    """Map the model's free-text escalate_to_human reason onto the reason enum."""
    r = (reason or "").lower()
    if any(k in r for k in ("discount", "price", "negotiat", "cheap")):
        return "discount"
    if any(k in r for k in ("human", "agent", "person", "call")):
        return "human_request"
    if any(k in r for k in ("frustrat", "angry", "upset")):
        return "frustration"
    return "low_confidence"  # default: "couldn't answer from context"


def _owner_email(db: Session, tenant_id) -> str:
    email = db.scalar(select(User.email).where(User.tenant_id == tenant_id, User.role == "owner"))
    return email or settings.alert_email_to


async def escalate(ctx: PipelineContext, db: Session, reason: str) -> None:
    if reason not in _REASONS:
        reason = "low_confidence"
    conv = ctx.conversation
    conv.ai_enabled = False  # disables AI for THIS chat only
    conv.status = "human_active"
    db.add(Escalation(tenant_id=ctx.tenant.id, conversation_id=conv.id, reason=reason))
    db.add(Message(
        tenant_id=ctx.tenant.id, conversation_id=conv.id, direction="out",
        sender="ai", type="text", content=HOLDING_MESSAGE,
    ))
    db.commit()

    await send_text(ctx.wa_from, HOLDING_MESSAGE)
    await _notify(db, ctx.tenant, reason, question=ctx.text, customer=ctx.wa_from)

    ctx.reply_text = None  # holding message already sent; no normal AI answer
    ctx.stop = True


async def notify_booking(db: Session, tenant: Tenant, meeting, customer: str) -> None:
    """Owner alert for a new meeting booking (spec §7 channels, reused). Unlike escalate(),
    this does NOT disable AI or send a holding message — the AI still confirms to the customer."""
    when = meeting.scheduled_at.isoformat()
    subject = f"[Booking] {tenant.name}: visit requested"
    body = (
        "A customer booked a property visit.\n\n"
        f"Customer: {customer}\nWhen: {when}\n"
        f"Property: {meeting.property_id or '(unspecified)'}\nNotes: {meeting.notes or '-'}\n"
    )
    send_email(_owner_email(db, tenant.id), subject, body)  # logs if SMTP unconfigured
    log.warning("[URGENT-ALERT] tenant=%s booking customer=%s when=%s — new visit on the calendar",
                tenant.name, customer, when)
    await manager.broadcast(
        str(tenant.id),
        {"type": "booking", "customer": customer, "when": when,
         "property_id": str(meeting.property_id or "")},
    )


async def _notify(db: Session, tenant: Tenant, reason: str, question: str, customer: str) -> None:
    subject = f"[Escalation] {tenant.name}: {reason}"
    body = (
        "A WhatsApp conversation needs a human.\n\n"
        f"Reason: {reason}\nCustomer: {customer}\nQuestion: {question}\n"
    )
    send_email(_owner_email(db, tenant.id), subject, body)  # logs if SMTP unconfigured
    log.warning("[URGENT-ALERT] tenant=%s reason=%s customer=%s — ring the dashboard",
                tenant.name, reason, customer)
    await manager.broadcast(
        str(tenant.id),
        {"type": "escalation", "reason": reason, "customer": customer, "question": question},
    )
