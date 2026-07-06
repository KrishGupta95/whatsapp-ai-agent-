"""Contact / lead CRUD."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import crud
from app.database import get_db
from app.deps import get_tenant_id
from app.models import Contact
from app.schemas import ContactCreate, ContactRead, ContactUpdate

router = APIRouter(prefix="/contacts", tags=["contacts"])


@router.post("", response_model=ContactRead, status_code=201)
def create_contact(
    body: ContactCreate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    return crud.save(db, Contact(tenant_id=tenant_id, **body.model_dump()))


@router.get("", response_model=list[ContactRead])
def list_contacts(
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
    status: str | None = None,
):
    return crud.list_scoped(db, Contact, tenant_id, status=status)


@router.get("/{contact_id}", response_model=ContactRead)
def get_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    return crud.get_or_404(db, Contact, tenant_id, contact_id)


@router.patch("/{contact_id}", response_model=ContactRead)
def update_contact(
    contact_id: UUID,
    body: ContactUpdate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    contact = crud.get_or_404(db, Contact, tenant_id, contact_id)
    crud.apply_update(contact, body.model_dump(exclude_unset=True))
    return crud.save(db, contact)


@router.delete("/{contact_id}", status_code=204)
def delete_contact(
    contact_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.remove(db, crud.get_or_404(db, Contact, tenant_id, contact_id))
