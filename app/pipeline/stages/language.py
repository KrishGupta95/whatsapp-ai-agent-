"""Detect the customer's script and set a per-message language directive (spec §4 step 3).

English vs Hinglish are both Latin script and hard to separate cheaply, so we let the model
mirror those; we only need to positively flag Devanagari (Hindi)."""

from sqlalchemy.orm import Session

from app.pipeline.context import PipelineContext


def _has_devanagari(text: str) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in text)


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    if _has_devanagari(ctx.text):
        ctx.contact.preferred_language = "hi"
        ctx.language_directive = (
            "The customer's latest message is in Hindi (Devanagari script). "
            "Reply in Hindi using Devanagari script."
        )
        db.commit()
    else:
        ctx.language_directive = (
            "The customer's latest message is in Latin script. If it is English, reply in "
            "English. If it is Hinglish (Hindi written in Latin script), reply in natural "
            "Hinglish. Mirror the customer's exact language and script."
        )
    return ctx
