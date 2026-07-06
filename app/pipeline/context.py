"""State passed through and mutated by each pipeline stage (spec §4)."""

from dataclasses import dataclass, field

from app.models import Contact, Conversation, Tenant


@dataclass
class PipelineContext:
    # inbound (from the webhook)
    phone_number_id: str
    wa_from: str
    wa_message_id: str
    text: str  # "" for inbound media until the media stage fills it
    msg_type: str = "text"  # text/audio/image/document (from the webhook)
    media_id: str | None = None  # WhatsApp media id to download, for non-text messages
    mime_type: str | None = None

    # filled in by stages
    tenant: Tenant | None = None
    contact: Contact | None = None
    conversation: Conversation | None = None
    language_directive: str = ""
    history: list[dict] = field(default_factory=list)  # [{"role": "user"|"assistant", "content": str}]
    reply_text: str | None = None
    media_to_send: list[dict] = field(default_factory=list)  # [{"kind", "url", "caption"}] from tools
    rag_chunks: list[dict] = field(default_factory=list)  # [{"chunk_text", "similarity"}] above threshold

    stop: bool = False  # a stage sets this to short-circuit the pipeline
