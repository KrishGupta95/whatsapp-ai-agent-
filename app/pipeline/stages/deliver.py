"""Persist the AI reply and send it (text + any property media) over WhatsApp (spec §4 step 8)."""

from sqlalchemy.orm import Session

from app.models import Message
from app.pipeline.context import PipelineContext
from app.whatsapp.client import send_media, send_text


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    if not ctx.reply_text and not ctx.media_to_send:
        return ctx

    if ctx.reply_text:
        db.add(Message(
            tenant_id=ctx.tenant.id, conversation_id=ctx.conversation.id,
            direction="out", sender="ai", type="text", content=ctx.reply_text,
        ))
    for m in ctx.media_to_send:
        db.add(Message(
            tenant_id=ctx.tenant.id, conversation_id=ctx.conversation.id,
            direction="out", sender="ai", type=m["kind"], media_url=m["url"], content=m.get("caption"),
        ))
    db.commit()  # persist first so replies survive even if delivery fails

    if ctx.reply_text:
        await send_text(ctx.wa_from, ctx.reply_text)
    for m in ctx.media_to_send:
        await send_media(ctx.wa_from, m["kind"], m["url"], m.get("caption"))
    return ctx
