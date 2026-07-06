"""All SQLAlchemy tables (spec §3). Every table except `tenants` carries tenant_id."""

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _tenant_fk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Tenant(Base):
    __tablename__ = "tenants"
    id = _pk()
    name = mapped_column(String, nullable=False)
    industry = mapped_column(String, nullable=False, default="real_estate")
    config = mapped_column(JSONB, nullable=False, default=dict)
    whatsapp_phone_number_id = mapped_column(String, nullable=True)
    created_at = _created()


class User(Base):
    __tablename__ = "users"
    id = _pk()
    tenant_id = _tenant_fk()
    email = mapped_column(String, nullable=False)
    password_hash = mapped_column(String, nullable=False)
    role = mapped_column(String, nullable=False, default="agent")  # owner/agent
    created_at = _created()


class Contact(Base):
    __tablename__ = "contacts"
    id = _pk()
    tenant_id = _tenant_fk()
    wa_phone = mapped_column(String, nullable=False)
    name = mapped_column(String, nullable=True)
    preferred_language = mapped_column(String, nullable=True)
    # new/engaged/qualified/needs_human/booked/lost
    status = mapped_column(String, nullable=False, default="new")
    lead_score = mapped_column(Integer, nullable=False, default=0)
    budget_min = mapped_column(Numeric, nullable=True)
    budget_max = mapped_column(Numeric, nullable=True)
    location_pref = mapped_column(String, nullable=True)
    property_type_pref = mapped_column(String, nullable=True)
    summary = mapped_column(Text, nullable=True)
    created_at = _created()
    last_active_at = mapped_column(DateTime(timezone=True), nullable=True)


class Conversation(Base):
    __tablename__ = "conversations"
    id = _pk()
    tenant_id = _tenant_fk()
    contact_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
    )
    status = mapped_column(String, nullable=False, default="ai_active")  # ai_active/human_active/closed
    ai_enabled = mapped_column(Boolean, nullable=False, default=True)
    assigned_user_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = _created()


class Message(Base):
    __tablename__ = "messages"
    id = _pk()
    tenant_id = _tenant_fk()
    conversation_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    direction = mapped_column(String, nullable=False)  # in/out
    sender = mapped_column(String, nullable=False)  # customer/ai/human
    type = mapped_column(String, nullable=False, default="text")  # text/image/audio/video/document
    content = mapped_column(Text, nullable=True)
    media_url = mapped_column(String, nullable=True)
    transcript = mapped_column(Text, nullable=True)
    created_at = _created()


class Property(Base):
    __tablename__ = "properties"
    id = _pk()
    tenant_id = _tenant_fk()
    title = mapped_column(String, nullable=False)
    description = mapped_column(Text, nullable=True)
    city = mapped_column(String, nullable=False)
    locality = mapped_column(String, nullable=True)
    price = mapped_column(Numeric, nullable=True)
    bedrooms = mapped_column(Integer, nullable=True)
    bathrooms = mapped_column(Integer, nullable=True)
    area_sqft = mapped_column(Numeric, nullable=True)
    property_type = mapped_column(String, nullable=False)  # apartment/villa/plot/commercial
    status = mapped_column(String, nullable=False, default="available")  # available/sold/hold
    hero_image_url = mapped_column(String, nullable=True)
    attributes = mapped_column(JSONB, nullable=False, default=dict)
    created_at = _created()


class PropertyMedia(Base):
    __tablename__ = "property_media"
    id = _pk()
    tenant_id = _tenant_fk()
    property_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("properties.id", ondelete="CASCADE"), nullable=False
    )
    kind = mapped_column(String, nullable=False, default="image")  # image/video/document
    url = mapped_column(String, nullable=False)
    caption = mapped_column(String, nullable=True)
    is_hero = mapped_column(Boolean, nullable=False, default=False)
    created_at = _created()


class Document(Base):
    __tablename__ = "documents"
    id = _pk()
    tenant_id = _tenant_fk()
    property_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("properties.id", ondelete="CASCADE"), nullable=True
    )
    filename = mapped_column(String, nullable=False)
    source_type = mapped_column(String, nullable=False)
    storage_url = mapped_column(String, nullable=False)
    status = mapped_column(String, nullable=False, default="processing")  # processing/ready/failed
    created_at = _created()


class DocChunk(Base):
    __tablename__ = "doc_chunks"
    # ivfflat cosine index for embedding search (spec §3; used from Phase 5).
    __table_args__ = (
        Index(
            "ix_doc_chunks_embedding",
            "embedding",
            postgresql_using="ivfflat",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"lists": 100},
        ),
    )
    id = _pk()
    tenant_id = _tenant_fk()
    document_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    property_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("properties.id", ondelete="CASCADE"), nullable=True
    )
    chunk_text = mapped_column(Text, nullable=False)
    embedding = mapped_column(Vector(768), nullable=True)  # populated in Phase 5 (RAG)
    created_at = _created()


class Meeting(Base):
    __tablename__ = "meetings"
    id = _pk()
    tenant_id = _tenant_fk()
    contact_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
    )
    property_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("properties.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_at = mapped_column(DateTime(timezone=True), nullable=False)
    status = mapped_column(String, nullable=False, default="requested")  # requested/confirmed/completed/cancelled
    notes = mapped_column(Text, nullable=True)
    created_at = _created()


class Escalation(Base):
    __tablename__ = "escalations"
    id = _pk()
    tenant_id = _tenant_fk()
    conversation_id = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    reason = mapped_column(String, nullable=False)  # discount/human_request/low_confidence/frustration/booking
    status = mapped_column(String, nullable=False, default="open")  # open/handled
    created_at = _created()
    handled_by = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    handled_at = mapped_column(DateTime(timezone=True), nullable=True)
