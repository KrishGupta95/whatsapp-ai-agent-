"""Minimal tenant bootstrap. Real tenant management/auth arrives in Phase 9."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import crud
from app.database import get_db
from app.models import Tenant
from app.schemas import TenantCreate, TenantRead

router = APIRouter(prefix="/tenants", tags=["tenants"])


@router.post("", response_model=TenantRead, status_code=201)
def create_tenant(body: TenantCreate, db: Session = Depends(get_db)):
    return crud.save(db, Tenant(**body.model_dump()))


@router.get("", response_model=list[TenantRead])
def list_tenants(db: Session = Depends(get_db)):
    # ponytail: unscoped bootstrap listing; becomes auth-gated in Phase 9.
    return list(db.scalars(select(Tenant).order_by(Tenant.created_at.desc())))


@router.get("/{tenant_id}", response_model=TenantRead)
def get_tenant(tenant_id: UUID, db: Session = Depends(get_db)):
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return tenant
