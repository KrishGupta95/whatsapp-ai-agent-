"""Retrieve grounding context from uploaded documents (spec §4 step 5).

Vector-search the tenant's doc_chunks for the customer's message and keep only chunks at or
above RAG_MIN_SIMILARITY. These become CONTEXT for generate; property inventory is handled
separately by the search_properties tool. If nothing clears the bar, ctx.rag_chunks stays
empty and generate refuses to invent (spec §7 grounding).
"""

from sqlalchemy.orm import Session

from app.config import settings
from app.pipeline.context import PipelineContext
from app.rag import search as rag_search


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    hits = await rag_search.search(db, ctx.tenant.id, ctx.text, k=5)
    ctx.rag_chunks = [h for h in hits if h["similarity"] >= settings.rag_min_similarity]
    return ctx
