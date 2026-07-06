"""Phase 7 verify. Runnable with the project venv (needs GEMINI_API_KEY set):

    ./.venv/bin/python tests/test_booking.py

Seeds a Dwarka property that the AI already presented (with its id) in the chat history, then
sends "I'd like to book a visit to the Dwarka flat tomorrow evening." through the full pipeline
and confirms the model books it: a meetings row is created (right contact/property, a near-future
time), the owner booking notification fires (email + urgent alert + websocket — logged because
SMTP is unconfigured), the meeting shows via the CRM /meetings endpoint, and the customer gets a
warm confirmation. AI stays enabled (a booking is not an escalation).

This is the ONE real Gemini exchange (the generate stage). Everything else is stubbed: WhatsApp
sends are captured and RAG retrieval is short-circuited (no documents), so no embedding call.
Runs against a throwaway `aiwa_test` DB. Exits non-zero on failure.
"""

import asyncio
import logging
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root

import psycopg  # noqa: E402

with psycopg.connect("postgresql://localhost:5432/postgres", autocommit=True) as _c:
    if not _c.execute("SELECT 1 FROM pg_database WHERE datname='aiwa_test'").fetchone():
        _c.execute("CREATE DATABASE aiwa_test")

os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost:5432/aiwa_test"

import httpx  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app import models  # noqa: E402,F401
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Contact, Conversation, Escalation, Meeting, Message, Property, Tenant, User  # noqa: E402
from app.notifications import escalation  # noqa: E402
from app.notifications.escalation import HOLDING_MESSAGE  # noqa: E402
from app.pipeline import orchestrator  # noqa: E402
from app.pipeline.context import PipelineContext  # noqa: E402
from app.pipeline.stages import deliver  # noqa: E402
from app.rag import search as rag_search  # noqa: E402

with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

# capture WhatsApp sends instead of hitting Meta
sent: list[tuple] = []


async def fake_send_text(to, body):
    sent.append((to, body))


escalation.send_text = fake_send_text
deliver.send_text = fake_send_text

# no uploaded documents -> skip the RAG embedding call, keeping this to one real Gemini exchange
async def _no_docs(db, tenant_id, query, k=5):
    return []


rag_search.search = _no_docs

# capture notification logs (email fallback + urgent alert + ws broadcast)
LOGS: list[str] = []


class _Cap(logging.Handler):
    def emit(self, record):
        LOGS.append(record.getMessage())


_h = _Cap()
_h.setLevel(logging.INFO)
_nl = logging.getLogger("app.notifications")
_nl.setLevel(logging.INFO)
_nl.addHandler(_h)


async def main() -> None:
    # tenant + owner + a Dwarka property the AI already showed (with its id) in the chat history
    db = SessionLocal()
    tenant = Tenant(name="Acme Realty", industry="real_estate", whatsapp_phone_number_id="PHONE_TEST")
    db.add(tenant)
    db.flush()
    db.add(User(tenant_id=tenant.id, email="owner@acme.test", password_hash="x", role="owner"))
    prop = Property(tenant_id=tenant.id, title="Dwarka Riverside 3BHK", city="Delhi",
                    locality="Dwarka", property_type="apartment", bedrooms=3, status="available")
    db.add(prop)
    db.flush()
    contact = Contact(tenant_id=tenant.id, wa_phone="919812345678")
    db.add(contact)
    db.flush()
    conv = Conversation(tenant_id=tenant.id, contact_id=contact.id)
    db.add(conv)
    db.flush()
    db.add(Message(tenant_id=tenant.id, conversation_id=conv.id, direction="in", sender="customer",
                   type="text", content="Do you have a 3BHK flat in Dwarka?"))
    db.add(Message(tenant_id=tenant.id, conversation_id=conv.id, direction="out", sender="ai",
                   type="text",
                   content=(f"Yes! We have {prop.title} (property id: {prop.id}) — a 3BHK apartment "
                            "in Dwarka, Delhi. Would you like to book a visit to see it?")))
    db.commit()
    tenant_id, prop_id, contact_id = tenant.id, prop.id, contact.id
    db.close()

    # inbound booking request -> the model should call book_meeting for tomorrow evening
    print("========== inbound: 'I'd like to book a visit to the Dwarka flat tomorrow evening.' ==========")
    db = SessionLocal()
    ctx = PipelineContext(phone_number_id="PHONE_TEST", wa_from="919812345678",
                          wa_message_id="wamid.BOOK",
                          text="I'd like to book a visit to the Dwarka flat tomorrow evening.")
    await orchestrator.run(ctx, db)
    db.close()

    # 1) a meetings row was created for the right contact/property, at a near-future time
    db = SessionLocal()
    meeting = db.scalar(select(Meeting).where(Meeting.tenant_id == tenant_id))
    assert meeting is not None, "no meeting was booked — the model did not call book_meeting"
    now = datetime.now(timezone.utc)
    assert meeting.contact_id == contact_id, "meeting linked to the wrong contact"
    assert meeting.property_id == prop_id, f"meeting linked to the wrong property: {meeting.property_id}"
    assert meeting.status == "requested", f"unexpected status: {meeting.status}"
    assert now < meeting.scheduled_at < now + timedelta(days=3), \
        f"scheduled_at is not a near-future (tomorrow) time: {meeting.scheduled_at}"
    meeting_id = meeting.id
    print(f"  meeting row: property={meeting.property_id} status={meeting.status} "
          f"scheduled_at={meeting.scheduled_at.isoformat()}")

    # 2) booking is NOT an escalation: AI stays enabled, no holding message, no escalation row
    conv = db.scalar(select(Conversation).where(Conversation.tenant_id == tenant_id))
    assert conv.ai_enabled is True and conv.status == "ai_active", "booking wrongly disabled the AI"
    assert db.scalar(select(Escalation).where(Escalation.tenant_id == tenant_id)) is None, \
        "booking wrongly created an escalation"
    db.close()

    # 3) the customer got a warm confirmation over WhatsApp (not the holding message)
    assert sent, "no reply was sent to the customer"
    reply = sent[-1][1]
    assert sent[-1][0] == "919812345678" and reply and reply != HOLDING_MESSAGE, \
        f"customer did not get a booking confirmation: {sent}"
    print("  confirmation sent:", reply[:90], "...")

    # 4) owner notification fired (logged because SMTP is unconfigured)
    joined = "\n".join(LOGS)
    assert "[Booking]" in joined and "owner@acme.test" in joined, "owner booking email not logged"
    assert "URGENT-ALERT" in joined and "booking" in joined.lower(), "urgent booking alert not logged"
    assert "WS broadcast" in joined and "booking" in joined, "dashboard websocket booking broadcast not logged"
    print("  notifications fired: owner email (logged), URGENT-ALERT (logged), WS broadcast (logged)")

    # 5) the meeting is visible via the CRM /meetings endpoint
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.get("/meetings", headers={"X-Tenant-Id": str(tenant_id)})
    assert r.status_code == 200, r.text
    assert any(m["id"] == str(meeting_id) for m in r.json()), "meeting not returned by CRM /meetings"
    print("  CRM /meetings shows the booking")

    print("\nPASS: Phase 7 verify — booking creates a CRM meeting, notifies the owner, "
          "and confirms warmly to the customer")


if __name__ == "__main__":
    asyncio.run(main())
