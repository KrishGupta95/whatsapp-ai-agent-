"""Phase 6 verify. Runnable with the project venv:

    ./.venv/bin/python tests/test_escalation.py

Sends "Can I get a discount on the Dwarka flat?" through the full pipeline and confirms the
AI does NOT answer normally: it sends the holding message, records an escalation, disables AI
for that chat, and fires the owner notifications (email + urgent alert + websocket — logged
because SMTP is unconfigured). Then the re-enable endpoint turns AI back on.

The discount trigger is caught by the keyword rules stage, so this makes ZERO Gemini calls.
Runs against a throwaway `aiwa_test` DB. Exits non-zero on failure.
"""

import asyncio
import logging
import os
import sys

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
from app.models import Conversation, Escalation, Message, Tenant, User  # noqa: E402
from app.notifications import escalation  # noqa: E402
from app.notifications.escalation import HOLDING_MESSAGE  # noqa: E402
from app.pipeline import orchestrator  # noqa: E402
from app.pipeline.context import PipelineContext  # noqa: E402
from app.pipeline.stages import deliver  # noqa: E402

with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

# capture the holding message instead of hitting WhatsApp
sent: list[tuple] = []


async def fake_send_text(to, body):
    sent.append((to, body))


escalation.send_text = fake_send_text  # escalate() sends the holding message via this
deliver.send_text = fake_send_text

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
    # tenant (resolvable via phone_number_id) + an owner to email
    db = SessionLocal()
    tenant = Tenant(name="Acme Realty", industry="real_estate", whatsapp_phone_number_id="PHONE_TEST")
    db.add(tenant)
    db.flush()
    db.add(User(tenant_id=tenant.id, email="owner@acme.test", password_hash="x", role="owner"))
    db.commit()
    tenant_id = tenant.id
    db.close()

    # inbound discount question -> should escalate, not answer
    print("========== inbound: 'Can I get a discount on the Dwarka flat?' ==========")
    db = SessionLocal()
    ctx = PipelineContext(phone_number_id="PHONE_TEST", wa_from="919812345678",
                          wa_message_id="wamid.DISC",
                          text="Can I get a discount on the Dwarka flat?")
    await orchestrator.run(ctx, db)
    db.close()

    # 1) holding message sent to the customer (and nothing else)
    assert sent == [("919812345678", HOLDING_MESSAGE)], f"holding message not sent as expected: {sent}"
    print("  holding message sent:", sent[0][1][:80], "...")

    # 2) escalation recorded, AI disabled for this chat
    db = SessionLocal()
    conv = db.scalar(select(Conversation).where(Conversation.tenant_id == tenant_id))
    esc = db.scalar(select(Escalation).where(Escalation.tenant_id == tenant_id))
    outbound = db.scalars(select(Message).where(Message.tenant_id == tenant_id,
                                                Message.direction == "out")).all()
    inbound = db.scalars(select(Message).where(Message.tenant_id == tenant_id,
                                               Message.direction == "in")).all()
    conv_id = conv.id
    assert esc is not None and esc.reason == "discount" and esc.status == "open", "escalation row wrong"
    assert esc.conversation_id == conv.id, "escalation not linked to the conversation"
    assert conv.ai_enabled is False and conv.status == "human_active", "AI not disabled for the chat"
    assert len(inbound) == 1, "inbound question not persisted"
    assert len(outbound) == 1 and outbound[0].content == HOLDING_MESSAGE, \
        "AI answered normally instead of only sending the holding message"
    db.close()
    print(f"  escalation row: reason={esc.reason} status={esc.status}; conv ai_enabled=False status=human_active")

    # 3) notifications fired (logged because SMTP is unconfigured)
    joined = "\n".join(LOGS)
    assert "owner@acme.test" in joined and "discount" in joined.lower() and "Dwarka" in joined, \
        "owner email (recipient + reason + question) was not logged"
    assert "URGENT-ALERT" in joined, "urgent/ringing alert not logged"
    assert "WS broadcast" in joined, "dashboard websocket broadcast not logged"
    print("  notifications fired: owner email (logged), URGENT-ALERT (logged), WS broadcast (logged)")

    # 4) owner re-enables AI on the chat -> AI resumes
    print("========== owner re-enables AI on the chat ==========")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.post(f"/conversations/{conv_id}/enable-ai",
                          headers={"X-Tenant-Id": str(tenant_id)})
    assert r.status_code == 200, r.text
    assert r.json()["ai_enabled"] is True and r.json()["status"] == "ai_active", r.json()

    db = SessionLocal()
    conv = db.get(Conversation, conv_id)
    assert conv.ai_enabled is True and conv.status == "ai_active", "re-enable did not turn AI back on"
    db.close()
    print("  re-enabled: conv ai_enabled=True status=ai_active\n")

    print("PASS: Phase 6 verify — discount escalates (holding + row + AI off + notifications), re-enable resumes AI")


if __name__ == "__main__":
    asyncio.run(main())
