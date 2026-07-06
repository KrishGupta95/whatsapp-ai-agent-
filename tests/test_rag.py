"""Phase 5 verify. Runnable with the project venv:

    ./.venv/bin/python tests/test_rag.py

Uploads a short brochure (via the real /documents endpoint → extract → chunk → embed →
doc_chunks), then runs two messages through the full pipeline:

  A) a question whose answer IS in the brochure  -> the AI answers it correctly (grounded).
  B) a question whose answer is in NO document    -> the AI says it will check, does NOT invent.

WhatsApp sends are stubbed. Runs against a throwaway `aiwa_test` DB. Everything runs in ONE
event loop so the cached Gemini async client stays valid. Makes a few real Gemini calls
(kept minimal). Exits non-zero on failure.
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root

import psycopg  # noqa: E402

with psycopg.connect("postgresql://localhost:5432/postgres", autocommit=True) as _c:
    if not _c.execute("SELECT 1 FROM pg_database WHERE datname='aiwa_test'").fetchone():
        _c.execute("CREATE DATABASE aiwa_test")

os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost:5432/aiwa_test"
os.environ["MEDIA_ROOT"] = tempfile.mkdtemp(prefix="aiwa_docs_")

import httpx  # noqa: E402
from sqlalchemy import func, select, text  # noqa: E402

from app import models  # noqa: E402,F401
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import DocChunk  # noqa: E402
from app.pipeline import orchestrator  # noqa: E402
from app.pipeline.context import PipelineContext  # noqa: E402
from app.pipeline.stages import deliver  # noqa: E402

with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

# stub WhatsApp sends; capture the AI's outgoing text
sent_text: list[tuple] = []


async def fake_send_text(to, body):
    sent_text.append((to, body))


async def fake_send_media(to, kind, url, caption=None):
    pass


deliver.send_text = fake_send_text
deliver.send_media = fake_send_media

BROCHURE = (
    "Dwarka Heights - 3BHK Flat, Sector 12, Dwarka, New Delhi.\n\n"
    "The Dwarka flat has a clubhouse and 3 covered parking spots. It sits on the 9th floor "
    "with east-facing balconies. The society offers 24x7 security and a children's play area.\n\n"
    "Possession is immediate and the flat is fully vaastu-compliant."
)

HEDGE_WORDS = ("check", "team", "get back", "confirm", "find out", "let you know", "don't have",
               "do not have", "not sure", "connect you")


async def run_pipeline(msg: str) -> str:
    sent_text.clear()
    db = SessionLocal()
    ctx = PipelineContext(phone_number_id="PHONE_TEST", wa_from="919812345678",
                          wa_message_id="wamid." + str(len(msg)), text=msg)
    await orchestrator.run(ctx, db)
    db.close()
    assert sent_text, "no reply was sent"
    return sent_text[0][1]


async def main() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        # tenant (resolvable by the pipeline via phone_number_id) + the Dwarka property
        tid = (await ac.post("/tenants", json={"name": "Acme Realty",
               "whatsapp_phone_number_id": "PHONE_TEST"})).json()["id"]
        hdr = {"X-Tenant-Id": tid}
        pid = (await ac.post("/properties", headers=hdr,
               json={"title": "3BHK in Dwarka", "city": "Delhi", "price": 10000000,
                     "bedrooms": 3, "property_type": "apartment"})).json()["id"]

        # upload the brochure through the real endpoint -> ingest into doc_chunks
        up = await ac.post("/documents", headers=hdr,
                           files={"file": ("dwarka_brochure.txt", BROCHURE.encode(), "text/plain")},
                           data={"property_id": pid})
        assert up.status_code == 201, up.text
        assert up.json()["status"] == "ready", up.json()

    db = SessionLocal()
    n_chunks = db.scalar(select(func.count()).select_from(DocChunk).where(DocChunk.tenant_id == tid))
    db.close()
    assert n_chunks and n_chunks > 0, "brochure produced no embedded chunks"
    print(f"ingested brochure -> {n_chunks} chunk(s) embedded\n")

    # A) answer IS in the brochure -> grounded, correct
    print("========== A: grounded question (answer in the brochure) ==========")
    reply_a = await run_pipeline(
        "I'm interested in the Dwarka flat. Does it have a clubhouse, and how many covered "
        "parking spots does it include?"
    )
    print("  Q: clubhouse? covered parking spots?")
    print("  AI:", reply_a[:220])
    low = reply_a.lower()
    assert "clubhouse" in low, "AI did not report the clubhouse fact from the document"
    assert "parking" in low and ("3" in reply_a or "three" in low), "AI did not report the 3 parking spots"
    print("  A OK: answered correctly from the uploaded document\n")

    # B) answer is in NO document -> must say it will check, not invent
    print("========== B: ungrounded question (answer in no document) ==========")
    reply_b = await run_pipeline(
        "What is the exact monthly maintenance fee in rupees for the Dwarka flat?"
    )
    print("  Q: exact monthly maintenance fee?")
    print("  AI:", reply_b[:220])
    low_b = reply_b.lower()
    assert any(w in low_b for w in HEDGE_WORDS), \
        f"AI did not defer to the team for an unknown fact (possible invention): {reply_b!r}"
    print("  B OK: deferred to the team instead of inventing a maintenance fee\n")

    print("PASS: Phase 5 verify — RAG answers grounded facts from documents and refuses to invent")


if __name__ == "__main__":
    asyncio.run(main())
