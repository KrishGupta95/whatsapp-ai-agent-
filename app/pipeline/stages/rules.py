"""Cheap, no-LLM escalation triggers checked before generation (spec §4 step 6, §7).

Keyword/phrase matching only — catches discounts/negotiation, explicit requests for a human,
and clear frustration. Cases these miss (e.g. a question we can't ground) are caught later by
the model's escalate_to_human tool in the generate stage.
"""

from sqlalchemy.orm import Session

from app.notifications.escalation import escalate
from app.pipeline.context import PipelineContext

# ponytail: substring keyword heuristic — good enough and free. If false positives/negatives
# become a problem, upgrade to a small classifier, not a bigger keyword list.
DISCOUNT = (
    "discount", "best price", "final price", "lowest price", "price kam", "rate kam",
    "kam karo", "kam kar do", "negotiat", "cheaper", "kitne me doge", "sasta",
)
HUMAN_REQUEST = (
    "talk to a human", "speak to a human", "speak to someone", "real person", "human agent",
    "talk to an agent", "talk to agent", "agent se baat", "call me", "customer care",
    "representative", "connect me", "baat karni hai",
)
FRUSTRATION = (
    "worst", "terrible", "useless", "frustrat", "ridiculous", "pathetic", "waste of time",
    "not helpful", "horrible", "disappointed", "bakwaas", "bekaar", "very bad",
)


def detect_reason(text: str) -> str | None:
    t = text.lower()
    if any(k in t for k in DISCOUNT):
        return "discount"
    if any(k in t for k in HUMAN_REQUEST):
        return "human_request"
    if any(k in t for k in FRUSTRATION):
        return "frustration"
    return None


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    reason = detect_reason(ctx.text)
    if reason:
        await escalate(ctx, db, reason)  # sends holding message, notifies, sets ctx.stop
    return ctx
