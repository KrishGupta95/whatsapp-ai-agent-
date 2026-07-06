"""Document upload for RAG (spec §12 Phase 5): store the file, then extract → chunk →
embed → store in doc_chunks so the AI can answer from it. Optionally tied to a property.
"""

import os
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_tenant_id
from app.models import Document
from app.rag import ingest
from app.schemas import DocumentRead

router = APIRouter(tags=["documents"])


def _store_doc(tenant_id: UUID, filename: str, data: bytes) -> str:
    ext = os.path.splitext(filename)[1]
    fname = f"{uuid4().hex}{ext}"
    dest_dir = os.path.join(settings.media_root, str(tenant_id), "docs")
    os.makedirs(dest_dir, exist_ok=True)
    with open(os.path.join(dest_dir, fname), "wb") as f:
        f.write(data)
    return f"{settings.public_base_url}/media/{tenant_id}/docs/{fname}"


@router.post("/documents", response_model=DocumentRead, status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    property_id: UUID | None = Form(None),
    db: Session = Depends(get_db),
    tenant_id: UUID = Depends(get_tenant_id),
):
    data = await file.read()
    filename = file.filename or "upload"
    doc = Document(
        tenant_id=tenant_id,
        property_id=property_id,
        filename=filename,
        source_type="pdf" if filename.lower().endswith(".pdf") else "text",
        storage_url=_store_doc(tenant_id, filename, data),
        status="processing",
    )
    db.add(doc)
    db.flush()
    await ingest.ingest_document(db, doc, data)  # sets status ready/failed
    db.refresh(doc)
    return doc
