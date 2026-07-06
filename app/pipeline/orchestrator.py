"""Runs the pipeline stages in order, stopping early if a stage sets ctx.stop (spec §4)."""

from sqlalchemy.orm import Session

from app.pipeline.context import PipelineContext
from app.pipeline.stages import deliver, generate, ingestion, language, media, memory, retrieval, rules

# rules runs before retrieval so a cheap keyword escalation (e.g. "discount") short-circuits
# before any paid embedding/LLM call (spec §4 lists retrieval→rules; order is behaviour-neutral
# here because the "can't-ground" escalation is handled by the model tool inside generate).
STAGES = (ingestion, media, language, memory, rules, retrieval, generate, deliver)


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    for stage in STAGES:
        ctx = await stage.run(ctx, db)
        if ctx.stop:
            break
    return ctx
