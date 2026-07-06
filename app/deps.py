"""Shared FastAPI dependencies. Tenant resolution before auth exists (Phase 9)."""

from uuid import UUID

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Tenant


def get_tenant_id(
    x_tenant_id: UUID = Header(..., alias="X-Tenant-Id"),
    db: Session = Depends(get_db),
) -> UUID:
    """Every tenant-scoped route depends on this. Until auth lands, the caller
    identifies the tenant with an `X-Tenant-Id` header; we verify it exists."""
    if db.get(Tenant, x_tenant_id) is None:
        raise HTTPException(status_code=404, detail="Unknown tenant; create one via POST /tenants")
    return x_tenant_id
