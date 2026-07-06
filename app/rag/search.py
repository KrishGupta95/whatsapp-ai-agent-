"""Tenant-scoped vector similarity search over doc_chunks for grounding (spec §4 step 5).

Returns the top matching chunks with a cosine similarity score (1.0 = identical). The
caller (retrieval stage) decides what clears RAG_MIN_SIMILARITY.
"""

from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.llm.factory import get_provider
from app.models import DocChunk


async def search(
    db: Session, tenant_id: UUID, query: str, *, k: int = 5
) -> list[dict]:
    if not query.strip():
        return []
    vector = (await get_provider().embed([query]))[0]

    # ponytail: probe every list so recall is exact at this data size. When doc_chunks grows
    # large, lower this (e.g. ~sqrt(lists)) and trade a little recall for speed.
    db.execute(text("SET LOCAL ivfflat.probes = 100"))

    distance = DocChunk.embedding.cosine_distance(vector)
    rows = db.execute(
        select(DocChunk.chunk_text, distance.label("distance"))
        .where(DocChunk.tenant_id == tenant_id)
        .order_by(distance)
        .limit(k)
    ).all()
    return [{"chunk_text": r.chunk_text, "similarity": 1.0 - float(r.distance)} for r in rows]
