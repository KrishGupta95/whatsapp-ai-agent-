"""Property CRUD + basic listing filters. Structured search-as-a-tool comes in Phase 4."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import crud
from app.database import get_db
from app.deps import get_tenant_id
from app.models import Property
from app.schemas import PropertyCreate, PropertyRead, PropertyUpdate

router = APIRouter(prefix="/properties", tags=["properties"])


def search_available(
    db: Session,
    tenant_id: UUID,
    *,
    city: str | None = None,
    budget_min: float | None = None,
    budget_max: float | None = None,
    bedrooms: int | None = None,
    property_type: str | None = None,
    limit: int = 10,
) -> list[Property]:
    """Handler for the search_properties tool (spec §6): tenant-scoped, available only,
    cheapest first. The location term (`city`) is a customer-named area — Dwarka, Yamuna
    Expressway — which may live in city, locality, or title; match all three, case-insensitive
    and partial. Type match stays case-insensitive so 'delhi' == 'Delhi'."""
    stmt = select(Property).where(
        Property.tenant_id == tenant_id, Property.status == "available"
    )
    if city:
        term = f"%{city}%"
        stmt = stmt.where(or_(Property.city.ilike(term), Property.locality.ilike(term),
                              Property.title.ilike(term)))
    if budget_min is not None:
        stmt = stmt.where(Property.price >= budget_min)
    if budget_max is not None:
        stmt = stmt.where(Property.price <= budget_max)
    if bedrooms is not None:
        stmt = stmt.where(Property.bedrooms == bedrooms)
    if property_type:
        stmt = stmt.where(func.lower(Property.property_type) == property_type.lower())
    return list(db.scalars(stmt.order_by(Property.price.asc()).limit(limit)))


@router.post("", response_model=PropertyRead, status_code=201)
def create_property(
    body: PropertyCreate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    return crud.save(db, Property(tenant_id=tenant_id, **body.model_dump()))


@router.get("", response_model=list[PropertyRead])
def list_properties(
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
    city: str | None = None,
    status: str | None = None,
    property_type: str | None = None,
    bedrooms: int | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
):
    stmt = select(Property).where(Property.tenant_id == tenant_id)
    if city is not None:
        stmt = stmt.where(Property.city == city)
    if status is not None:
        stmt = stmt.where(Property.status == status)
    if property_type is not None:
        stmt = stmt.where(Property.property_type == property_type)
    if bedrooms is not None:
        stmt = stmt.where(Property.bedrooms == bedrooms)
    if min_price is not None:
        stmt = stmt.where(Property.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(Property.price <= max_price)
    return list(db.scalars(stmt.order_by(Property.created_at.desc())))


@router.get("/{property_id}", response_model=PropertyRead)
def get_property(
    property_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    return crud.get_or_404(db, Property, tenant_id, property_id)


@router.patch("/{property_id}", response_model=PropertyRead)
def update_property(
    property_id: UUID,
    body: PropertyUpdate,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    prop = crud.get_or_404(db, Property, tenant_id, property_id)
    crud.apply_update(prop, body.model_dump(exclude_unset=True))
    return crud.save(db, prop)


@router.delete("/{property_id}", status_code=204)
def delete_property(
    property_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.remove(db, crud.get_or_404(db, Property, tenant_id, property_id))
