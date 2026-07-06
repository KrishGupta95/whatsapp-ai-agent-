"""Property media: upload to local disk, list, set hero, delete.

ponytail: files are stored on local disk and served by StaticFiles (see main.py).
Swap `_store_file` for an S3/R2 put when moving off a single box — nothing else changes.
"""

import os
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import crud
from app.config import settings
from app.database import get_db
from app.deps import get_tenant_id
from app.models import Property, PropertyMedia
from app.schemas import PropertyMediaRead

router = APIRouter(tags=["property_media"])


def get_media_for_tool(
    db: Session, tenant_id: UUID, property_id, kind: str | None = None, limit: int = 10
) -> list[PropertyMedia]:
    """Handler for the get_property_media tool (spec §6): tenant-scoped media for one
    property, hero first. Returns [] for a malformed/unknown id rather than raising."""
    try:
        pid = UUID(str(property_id))
    except (ValueError, TypeError):
        return []
    stmt = select(PropertyMedia).where(
        PropertyMedia.tenant_id == tenant_id, PropertyMedia.property_id == pid
    )
    if kind:
        stmt = stmt.where(PropertyMedia.kind == kind)
    return list(
        db.scalars(
            stmt.order_by(PropertyMedia.is_hero.desc(), PropertyMedia.created_at.asc()).limit(limit)
        )
    )


def _store_file(tenant_id: UUID, upload: UploadFile) -> str:
    """Write the upload under media_root/<tenant>/ and return its public URL."""
    ext = os.path.splitext(upload.filename or "")[1]
    fname = f"{uuid4().hex}{ext}"
    dest_dir = os.path.join(settings.media_root, str(tenant_id))
    os.makedirs(dest_dir, exist_ok=True)
    with open(os.path.join(dest_dir, fname), "wb") as f:
        f.write(upload.file.read())
    return f"{settings.public_base_url}/media/{tenant_id}/{fname}"


def _make_hero(db: Session, prop: Property, media: PropertyMedia) -> None:
    """Mark `media` as the property's hero and unset any previous hero."""
    db.execute(
        update(PropertyMedia)
        .where(PropertyMedia.property_id == prop.id, PropertyMedia.id != media.id)
        .values(is_hero=False)
    )
    media.is_hero = True
    prop.hero_image_url = media.url


@router.post("/properties/{property_id}/media", response_model=PropertyMediaRead, status_code=201)
def upload_media(
    property_id: UUID,
    file: UploadFile = File(...),
    kind: str = Form("image"),
    caption: str | None = Form(None),
    is_hero: bool = Form(False),
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    prop = crud.get_or_404(db, Property, tenant_id, property_id)
    media = PropertyMedia(
        tenant_id=tenant_id,
        property_id=property_id,
        kind=kind,
        url=_store_file(tenant_id, file),
        caption=caption,
    )
    db.add(media)
    db.flush()  # assign media.id before we compare against it in _make_hero
    if is_hero:
        _make_hero(db, prop, media)
    return crud.save(db, media)


@router.get("/properties/{property_id}/media", response_model=list[PropertyMediaRead])
def list_media(
    property_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    crud.get_or_404(db, Property, tenant_id, property_id)  # ownership check
    return crud.list_scoped(db, PropertyMedia, tenant_id, property_id=property_id)


@router.post("/property-media/{media_id}/hero", response_model=PropertyMediaRead)
def set_hero(
    media_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    media = crud.get_or_404(db, PropertyMedia, tenant_id, media_id)
    prop = crud.get_or_404(db, Property, tenant_id, media.property_id)
    _make_hero(db, prop, media)
    return crud.save(db, media)


@router.delete("/property-media/{media_id}", status_code=204)
def delete_media(
    media_id: UUID,
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    media = crud.get_or_404(db, PropertyMedia, tenant_id, media_id)
    if media.is_hero:
        prop = db.get(Property, media.property_id)
        if prop is not None:
            prop.hero_image_url = None
    crud.remove(db, media)
