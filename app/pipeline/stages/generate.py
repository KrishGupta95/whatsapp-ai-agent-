"""Call the LLM with the grounding prompt + history + property tools to produce a reply
(spec §4 step 7, §6).

The model calls search_properties / get_property_media; we run the real tenant-scoped
queries, queue any media (hero images, requested photos/videos) for the deliver stage, and
feed the rows back as CONTEXT so the model formats a grounded reply from database facts only.
"""

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crm.media import get_media_for_tool
from app.crm.meetings import create_meeting_from_tool
from app.crm.properties import search_available
from app.llm.factory import get_provider
from app.llm.tools import TOOL_SCHEMAS
from app.models import Message, Property, PropertyMedia
from app.notifications.escalation import escalate, normalize_reason, notify_booking
from app.pipeline.context import PipelineContext
from app.prompts.system_prompt import build_system_prompt


def _recent_shown_properties(db: Session, tenant_id, conversation_id, limit: int = 5) -> list[Property]:
    """Reconstruct the properties most recently shown in this conversation from the outbound
    media messages we persisted (deliver stage). Lets a follow-up like 'send photos' resolve
    WHICH property without the customer repeating it. Newest first, de-duplicated."""
    rows = db.scalars(
        select(Message).where(
            Message.conversation_id == conversation_id,
            Message.direction == "out",
            Message.media_url.isnot(None),
        ).order_by(Message.created_at.desc()).limit(20)
    ).all()
    seen, props = set(), []
    for m in rows:
        p = db.scalar(select(Property).where(
            Property.tenant_id == tenant_id, Property.hero_image_url == m.media_url))
        if p is None:
            pm = db.scalar(select(PropertyMedia).where(
                PropertyMedia.tenant_id == tenant_id, PropertyMedia.url == m.media_url))
            p = db.get(Property, pm.property_id) if pm else None
        if p and p.id not in seen:
            seen.add(p.id)
            props.append(p)
        if len(props) >= limit:
            break
    return props


def _property_row(p) -> dict:
    return {
        "id": str(p.id),
        "title": p.title,
        "city": p.city,
        "locality": p.locality,
        "price": float(p.price) if p.price is not None else None,
        "bedrooms": p.bedrooms,
        "bathrooms": p.bathrooms,
        "area_sqft": float(p.area_sqft) if p.area_sqft is not None else None,
        "property_type": p.property_type,
        "hero_image_url": p.hero_image_url,
    }


async def _run_tool(call, ctx: PipelineContext, db: Session) -> str:
    """Execute one tool call, queue its media on ctx, return a CONTEXT block for the model."""
    tid = ctx.tenant.id
    a = call.args or {}
    if call.name == "book_meeting":
        meeting = create_meeting_from_tool(db, tid, ctx.contact.id, a)
        if meeting is None:  # datetime unclear -> have the model ask, don't guess (spec §7)
            return ("book_meeting -> NOT booked: the requested date/time was unclear. Ask the "
                    "customer to confirm a specific day and time for the visit; do not assume one.")
        await notify_booking(db, ctx.tenant, meeting, customer=ctx.wa_from)
        return (f"book_meeting -> booked: visit scheduled for {meeting.scheduled_at.isoformat()} "
                "(status requested). Warmly confirm this exact date and time to the customer.")
    if call.name == "search_properties":
        props = search_available(
            db, tid,
            city=a.get("city"), budget_min=a.get("budget_min"), budget_max=a.get("budget_max"),
            bedrooms=a.get("bedrooms"), property_type=a.get("property_type"),
        )
        for p in props:  # one hero image per matched property (spec §6)
            if p.hero_image_url:
                ctx.media_to_send.append({"kind": "image", "url": p.hero_image_url, "caption": p.title})
        return "search_properties -> " + json.dumps([_property_row(p) for p in props])
    if call.name == "get_property_media":
        media = get_media_for_tool(db, tid, a.get("property_id"), a.get("kind"))
        for m in media:
            ctx.media_to_send.append({"kind": m.kind, "url": m.url, "caption": m.caption})
        return "get_property_media -> " + json.dumps(
            [{"kind": m.kind, "url": m.url, "caption": m.caption} for m in media]
        )
    return f"{call.name} -> unsupported"


async def run(ctx: PipelineContext, db: Session) -> PipelineContext:
    system = build_system_prompt(ctx.tenant.name, ctx.tenant.industry)
    # so the model can resolve relative booking times ("tomorrow evening") to a concrete datetime
    system += "\n\nCURRENT DATE & TIME: " + datetime.now().isoformat(timespec="minutes")
    if ctx.language_directive:
        system += "\n\nLANGUAGE FOR THIS MESSAGE:\n" + ctx.language_directive
    if ctx.contact.summary:
        system += "\n\nWHAT WE KNOW ABOUT THIS CUSTOMER:\n" + ctx.contact.summary

    shown = _recent_shown_properties(db, ctx.tenant.id, ctx.conversation.id)
    if shown:  # so 'send photos'/'video' resolves to the right property without re-asking
        system += (
            "\n\nRECENTLY SHOWN PROPERTIES (already presented to this customer). Use these to "
            "resolve media follow-ups like 'send photos', 'more pics', 'koi aur photo', 'video' "
            "by calling get_property_media with the matching id — if exactly one, use it "
            "automatically; if several, ask which one:\n"
            + "\n".join(f"- {p.title} (id: {p.id})" for p in shown))

    messages = list(ctx.history)
    if ctx.rag_chunks:  # grounded facts from uploaded documents (spec §4 step 5)
        messages.append({
            "role": "user",
            "content": (
                "CONTEXT — verified facts from our documents. Answer using ONLY these facts "
                "(and any tool results). Do not add, guess, or infer anything not stated here:\n"
                + "\n\n".join(c["chunk_text"] for c in ctx.rag_chunks)
            ),
        })
    else:  # nothing matched — must not invent details (spec §7 grounding)
        system += (
            "\n\nNO DOCUMENTS matched this question. Do NOT state or guess any specific "
            "property detail, amenity, spec, or policy that a tool does not return. If the "
            "customer asks for such a detail, tell them you'll check with the team."
        )

    provider = get_provider()
    resp = await provider.generate(system=system, messages=messages, tools=TOOL_SCHEMAS)

    esc = next((c for c in resp.tool_calls if c.name == "escalate_to_human"), None)
    if esc:  # model couldn't ground it / high-stakes -> hand to a human, no AI answer
        await escalate(ctx, db, normalize_reason((esc.args or {}).get("reason")))
        return ctx

    if resp.tool_calls:
        blocks = [await _run_tool(call, ctx, db) for call in resp.tool_calls]
        messages.append({
            "role": "user",
            "content": (
                "CONTEXT — results from our database. State ONLY these facts; do not invent "
                "any property, price, or detail. If the list is empty, say nothing matched and "
                "offer to adjust the criteria.\n" + "\n\n".join(blocks)
            ),
        })
        # ponytail: one tool round, then prose. No multi-hop tool chaining — add a loop here if
        # a flow ever needs the model to call a second tool based on the first tool's result.
        resp = await provider.generate(system=system, messages=messages)

    ctx.reply_text = (resp.text or "").strip()
    return ctx
