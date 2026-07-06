"""Tenant-scoped query helpers. Centralised so no route can forget the tenant filter (spec §10)."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session


def get_or_404(db: Session, model, tenant_id: UUID, obj_id: UUID):
    obj = db.get(model, obj_id)
    if obj is None or obj.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return obj


def list_scoped(db: Session, model, tenant_id: UUID, **eq_filters):
    stmt = select(model).where(model.tenant_id == tenant_id)
    for field, value in eq_filters.items():
        if value is not None:
            stmt = stmt.where(getattr(model, field) == value)
    return list(db.scalars(stmt.order_by(model.created_at.desc())))


def save(db: Session, obj):
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


def remove(db: Session, obj):
    db.delete(obj)
    db.commit()


def apply_update(obj, data: dict):
    for field, value in data.items():
        setattr(obj, field, value)
    return obj
