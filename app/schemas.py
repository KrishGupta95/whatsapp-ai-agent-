"""Pydantic request/response models for the CRM API."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- tenants (bootstrap) ---
class TenantCreate(BaseModel):
    name: str
    industry: str = "real_estate"
    config: dict = {}
    whatsapp_phone_number_id: str | None = None


class TenantRead(ORM):
    id: UUID
    name: str
    industry: str
    config: dict
    whatsapp_phone_number_id: str | None
    created_at: datetime


# --- properties ---
class PropertyCreate(BaseModel):
    title: str
    description: str | None = None
    city: str
    locality: str | None = None
    price: float | None = None
    bedrooms: int | None = None
    bathrooms: int | None = None
    area_sqft: float | None = None
    property_type: str
    status: str = "available"
    hero_image_url: str | None = None
    attributes: dict = {}


class PropertyUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    city: str | None = None
    locality: str | None = None
    price: float | None = None
    bedrooms: int | None = None
    bathrooms: int | None = None
    area_sqft: float | None = None
    property_type: str | None = None
    status: str | None = None
    hero_image_url: str | None = None
    attributes: dict | None = None


class PropertyRead(ORM):
    id: UUID
    tenant_id: UUID
    title: str
    description: str | None
    city: str
    locality: str | None
    price: float | None
    bedrooms: int | None
    bathrooms: int | None
    area_sqft: float | None
    property_type: str
    status: str
    hero_image_url: str | None
    attributes: dict
    created_at: datetime


class PropertyMediaRead(ORM):
    id: UUID
    tenant_id: UUID
    property_id: UUID
    kind: str
    url: str
    caption: str | None
    is_hero: bool
    created_at: datetime


# --- documents (RAG uploads) ---
class DocumentRead(ORM):
    id: UUID
    tenant_id: UUID
    property_id: UUID | None
    filename: str
    source_type: str
    storage_url: str
    status: str
    created_at: datetime


# --- contacts (leads) ---
class ContactCreate(BaseModel):
    wa_phone: str
    name: str | None = None
    preferred_language: str | None = None
    status: str = "new"
    lead_score: int = 0
    budget_min: float | None = None
    budget_max: float | None = None
    location_pref: str | None = None
    property_type_pref: str | None = None
    summary: str | None = None


class ContactUpdate(BaseModel):
    name: str | None = None
    preferred_language: str | None = None
    status: str | None = None
    lead_score: int | None = None
    budget_min: float | None = None
    budget_max: float | None = None
    location_pref: str | None = None
    property_type_pref: str | None = None
    summary: str | None = None


class ContactRead(ORM):
    id: UUID
    tenant_id: UUID
    wa_phone: str
    name: str | None
    preferred_language: str | None
    status: str
    lead_score: int
    budget_min: float | None
    budget_max: float | None
    location_pref: str | None
    property_type_pref: str | None
    summary: str | None
    created_at: datetime
    last_active_at: datetime | None


# --- conversations ---
class ConversationCreate(BaseModel):
    contact_id: UUID
    status: str = "ai_active"
    ai_enabled: bool = True
    assigned_user_id: UUID | None = None


class ConversationUpdate(BaseModel):
    status: str | None = None
    ai_enabled: bool | None = None
    assigned_user_id: UUID | None = None


class ConversationRead(ORM):
    id: UUID
    tenant_id: UUID
    contact_id: UUID
    status: str
    ai_enabled: bool
    assigned_user_id: UUID | None
    created_at: datetime


# --- messages ---
class MessageCreate(BaseModel):
    direction: str  # in/out
    sender: str  # customer/ai/human
    type: str = "text"
    content: str | None = None
    media_url: str | None = None
    transcript: str | None = None


class MessageRead(ORM):
    id: UUID
    tenant_id: UUID
    conversation_id: UUID
    direction: str
    sender: str
    type: str
    content: str | None
    media_url: str | None
    transcript: str | None
    created_at: datetime


# --- meetings ---
class MeetingCreate(BaseModel):
    contact_id: UUID
    property_id: UUID | None = None
    scheduled_at: datetime
    status: str = "requested"
    notes: str | None = None


class MeetingUpdate(BaseModel):
    property_id: UUID | None = None
    scheduled_at: datetime | None = None
    status: str | None = None
    notes: str | None = None


class MeetingRead(ORM):
    id: UUID
    tenant_id: UUID
    contact_id: UUID
    property_id: UUID | None
    scheduled_at: datetime
    status: str
    notes: str | None
    created_at: datetime
