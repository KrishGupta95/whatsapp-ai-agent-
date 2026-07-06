"""Meeting CRUD + the book_meeting tool handler (spec §6)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import crud
from app.database import get_db
from app.deps import get_tenant_id
from app.models import Contact, Meeting, Property
from app.schemas import MeetingCreate, MeetingRead, MeetingUpdate

router = APIRouter(prefix="/meetings", tags=["meetings"])


def _resolve_property(db: Session, tenant_id: UUID, property_id) -> UUID | None:
    """Return the property's id if it exists for this tenant, else None (booking still proceeds)."""
    if not property_id:
        return None
    try:
        pid = UUID(str(property_id))
    except (ValueError, TypeError):
        return None
    prop = db.get(Property, pid)
    return pid if prop is not None and prop.tenant_id == tenant_id else None


def create_meeting_from_tool(db: Session, tenant_id: UUID, contact_id: UUID, args: dict) -> Meeting | None:
    """Handler for the book_meeting tool: create a tenant/contact-scoped meetings row.

    Returns None if preferred_datetime isn't a clear ISO date-time — the model is told to
    resolve relative times ('tomorrow evening') to ISO itself and to ask the customer to
    clarify rather than guess, so None means "the AI should ask", not "silently drop".
    ponytail: ISO only; add python-dateutil if we ever accept free-text datetimes here.
    """
    try:
        scheduled_at = datetime.fromisoformat((args.get("preferred_datetime") or "").strip())
    except ValueError:
        return None
    return crud.save(db, Meeting(
        tenant_id=tenant_id,
        contact_id=contact_id,
        property_id=_resolve_property(db, tenant_id, args.get("property_id")),
        scheduled_at=scheduled_at,
        status="requested",
        notes=args.get("notes"),
    ))


@router.post("", response_model=MeetingRead, status_code=201)
def create_meeting(
    body: MeetingCreate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.get_or_404(db, Contact, tenant_id, body.contact_id)
    if body.property_id is not None:
        crud.get_or_404(db, Property, tenant_id, body.property_id)
    return crud.save(db, Meeting(tenant_id=tenant_id, **body.model_dump()))


@router.get("", response_model=list[MeetingRead])
def list_meetings(
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
    contact_id: UUID | None = None,
    status: str | None = None,
):
    return crud.list_scoped(db, Meeting, tenant_id, contact_id=contact_id, status=status)


@router.get("/{meeting_id}", response_model=MeetingRead)
def get_meeting(
    meeting_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    return crud.get_or_404(db, Meeting, tenant_id, meeting_id)


@router.patch("/{meeting_id}", response_model=MeetingRead)
def update_meeting(
    meeting_id: UUID,
    body: MeetingUpdate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    meeting = crud.get_or_404(db, Meeting, tenant_id, meeting_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("property_id") is not None:
        crud.get_or_404(db, Property, tenant_id, data["property_id"])
    crud.apply_update(meeting, data)
    return crud.save(db, meeting)


@router.delete("/{meeting_id}", status_code=204)
def delete_meeting(
    meeting_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.remove(db, crud.get_or_404(db, Meeting, tenant_id, meeting_id))
