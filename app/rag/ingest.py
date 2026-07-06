"""Turn an uploaded document into embedded chunks in doc_chunks (spec §12 Phase 5).

Extract text (plain text or PDF) → split into chunks → embed with the configured provider
(768 dims) → store, tenant-scoped and optionally tied to a property.

ponytail: ingestion runs synchronously in the request. Fine for the short brochures we
handle now; move to Celery/Redis (spec §1) when documents get large or uploads get frequent.
"""

import io
import re

from sqlalchemy.orm import Session

from app.llm.factory import get_provider
from app.models import DocChunk, Document


def extract_text(filename: str, data: bytes) -> str:
    if filename.lower().endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    return data.decode("utf-8", errors="ignore")


def chunk_text(text: str, max_chars: int = 800) -> list[str]:
    """Pack paragraphs into chunks up to max_chars; hard-split any oversized paragraph."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    packed: list[str] = []
    cur = ""
    for p in paras:
        if cur and len(cur) + len(p) + 2 > max_chars:
            packed.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        packed.append(cur)

    chunks: list[str] = []
    for c in packed:
        if len(c) <= max_chars:
            chunks.append(c)
        else:
            chunks.extend(c[i : i + max_chars] for i in range(0, len(c), max_chars))
    return chunks


async def ingest_document(db: Session, doc: Document, data: bytes) -> int:
    """Extract, chunk, embed, and store. Sets doc.status and returns the chunk count."""
    chunks = chunk_text(extract_text(doc.filename, data))
    if not chunks:
        doc.status = "failed"
        db.commit()
        return 0

    vectors = await get_provider().embed(chunks)
    for chunk, vec in zip(chunks, vectors):
        db.add(DocChunk(
            tenant_id=doc.tenant_id,
            document_id=doc.id,
            property_id=doc.property_id,
            chunk_text=chunk,
            embedding=vec,
        ))
    doc.status = "ready"
    db.commit()
    return len(chunks)
