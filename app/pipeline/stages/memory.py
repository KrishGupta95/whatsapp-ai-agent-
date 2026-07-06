"""Load recent conversation history for the model (spec §4 step 4)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Message
from app.pipeline.context import PipelineContext

HISTORY_LIMIT = 10


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == ctx.conversation.id)
        .order_by(Message.created_at.desc())
        .limit(HISTORY_LIMIT)
    ).all()

    history = []
    for m in reversed(rows):  # oldest -> newest; ends on the current inbound (user) turn
        content = m.content or m.transcript or ""
        if content:
            history.append({"role": "user" if m.direction == "in" else "assistant", "content": content})
    ctx.history = history
    return ctx
