"""Understand inbound media (spec §4 step 2): transcribe voice notes, read images, extract
PDF text — so ctx.text carries usable text and every downstream stage works unchanged.

Runs right after ingestion and before language, so language mirroring sees the real words
(a Hinglish voice note transcribes to Latin script -> the reply mirrors Hinglish).
"""

import io

import pypdf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.factory import get_provider
from app.models import Message
from app.pipeline.context import PipelineContext
from app.whatsapp.client import download_media

_AUDIO_INSTRUCTION = (
    "Transcribe this voice note verbatim in the SAME language and script the speaker used. "
    "If they speak Hinglish (Hindi mixed with English), write it in Latin script, not "
    "Devanagari. Output only the transcript text."
)
_IMAGE_INSTRUCTION = (
    "A customer sent this image to a real-estate assistant. In one or two sentences, describe "
    "what it shows and transcribe any text visible in it. Output only that description."
)


def _extract_pdf(data: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages).strip()


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    if ctx.msg_type == "text" or not ctx.media_id:
        return ctx

    data = await download_media(ctx.media_id)
    if ctx.msg_type == "document" and (ctx.mime_type or "").startswith("application/pdf"):
        text = _extract_pdf(data)
    elif ctx.msg_type == "audio":
        text = await get_provider().understand_media(
            data=data, mime_type=ctx.mime_type or "audio/ogg", instruction=_AUDIO_INSTRUCTION)
    elif ctx.msg_type == "image":
        text = await get_provider().understand_media(
            data=data, mime_type=ctx.mime_type or "image/jpeg", instruction=_IMAGE_INSTRUCTION)
    else:  # video or an unhandled document type — nothing to read
        text = ""

    ctx.text = text
    if text:  # record it on the inbound message so memory/generate and the dashboard see it
        msg = db.scalar(
            select(Message)
            .where(Message.conversation_id == ctx.conversation.id, Message.direction == "in")
            .order_by(Message.created_at.desc())
        )
        if msg is not None:
            msg.transcript = text
            db.commit()
    return ctx
