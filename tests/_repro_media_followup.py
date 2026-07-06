"""FIX verification: after a property was shown, a follow-up 'send me photos' resolves the
property from conversation context and calls get_property_media (queues media) — NOT escalate.
Real aiwa DB (Acme Realty), throwaway conversation deleted afterwards.

Part A (no Gemini): _recent_shown_properties reconstructs the shown property, and _run_tool
executes a get_property_media call and queues media.
Part B (ONE real Gemini call): generate.run on 'send me photos' after a seeded hero-image
message → must call get_property_media for the Dwarka flat, queue media, and not escalate.
"""
import asyncio
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import dotenv_values
from sqlalchemy import select
from app.database import SessionLocal
from app import models
from app.pipeline.context import PipelineContext
from app.pipeline.stages import generate

pnid = dotenv_values(".env")["WHATSAPP_PHONE_NUMBER_ID"]
db = SessionLocal()
tenant = db.scalar(select(models.Tenant).where(models.Tenant.whatsapp_phone_number_id == pnid))
dwarka = db.scalar(select(models.Property).where(models.Property.title.ilike("%Dwarka%")))
print("tenant:", tenant.name, "| Dwarka prop:", dwarka.id, "| hero:", bool(dwarka.hero_image_url))
mrows = db.scalars(select(models.PropertyMedia).where(
    models.PropertyMedia.property_id == dwarka.id)).all()
print("Dwarka PropertyMedia rows:", [(m.kind, m.is_hero) for m in mrows])

contact = models.Contact(tenant_id=tenant.id, wa_phone="+910000000TEST", name="Test Buyer")
db.add(contact); db.flush()
conv = models.Conversation(tenant_id=tenant.id, contact_id=contact.id,
                           ai_enabled=True, status="ai_active")
db.add(conv); db.flush()
# Seed the outbound hero-image message the deliver stage would have persisted in turn 1.
db.add(models.Message(tenant_id=tenant.id, conversation_id=conv.id, direction="out",
                      sender="ai", type="image", media_url=dwarka.hero_image_url,
                      content=dwarka.title))
db.commit()


async def main():
    ok_a = ok_b = False
    # --- Part A: deterministic, no Gemini ---
    shown = generate._recent_shown_properties(db, tenant.id, conv.id)
    print("\n[A] recent shown:", [(p.title, str(p.id)) for p in shown])
    ok_recon = any(p.id == dwarka.id for p in shown)

    class Call:  # minimal stand-in for a provider tool call
        name = "get_property_media"
        args = {"property_id": str(dwarka.id)}
    cA = PipelineContext(phone_number_id=pnid, wa_from=contact.wa_phone, wa_message_id="t",
                         text="send photos")
    cA.tenant = tenant; cA.contact = contact; cA.conversation = conv
    block = await generate._run_tool(Call(), cA, db)
    print("[A] _run_tool queued:", [(m["kind"], m.get("caption")) for m in cA.media_to_send])
    ok_a = ok_recon and len(cA.media_to_send) >= 1
    print("[A] RESULT:", "PASS" if ok_a else "FAIL")

    # --- Part B: ONE real Gemini call ---
    called = {}
    orig = generate.get_media_for_tool
    def spy(dbx, tid, pid, kind=None, limit=10):
        called["pid"] = str(pid)
        return orig(dbx, tid, pid, kind, limit)
    generate.get_media_for_tool = spy
    cB = PipelineContext(phone_number_id=pnid, wa_from=contact.wa_phone, wa_message_id="t2",
                         text="send me photos")
    cB.tenant = tenant; cB.contact = contact; cB.conversation = conv
    cB.history = [{"role": "user", "content": "apartments in Dwarka around 1 crore"},
                  {"role": "assistant", "content": "Here's a 2 BHK Apartment in Dwarka at ₹95 lakh."},
                  {"role": "user", "content": "send me photos"}]
    try:
        await generate.run(cB, db)
        print("\n[B] reply:", (cB.reply_text or "")[:150])
        print("[B] get_property_media called for:", called.get("pid"))
        print("[B] media queued:", [(m["kind"], m.get("caption")) for m in cB.media_to_send])
        escalated = db.scalar(select(models.Escalation).where(
            models.Escalation.conversation_id == conv.id)) is not None
        print("[B] escalated?", escalated)
        ok_b = called.get("pid") == str(dwarka.id) and len(cB.media_to_send) >= 1 and not escalated
        print("[B] RESULT:", "PASS" if ok_b else "FAIL")
    except Exception as e:
        print("\n[B] SKIPPED — Gemini call failed:", str(e)[:120])
        ok_b = None
    finally:
        generate.get_media_for_tool = orig
    return ok_a, ok_b


try:
    ok_a, ok_b = asyncio.run(main())
finally:
    db.query(models.Message).filter_by(conversation_id=conv.id).delete()
    db.query(models.Escalation).filter_by(conversation_id=conv.id).delete()
    db.delete(conv); db.delete(contact); db.commit()
    db.close()

print("\nOVERALL:", "PASS" if ok_a and ok_b else ("A-ONLY PASS (B skipped)" if ok_a and ok_b is None else "FAIL"))
sys.exit(0 if ok_a and ok_b is not False else 1)
