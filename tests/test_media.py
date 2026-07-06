"""Phase 8 verify. Runnable with the project venv (needs GEMINI_API_KEY set), on macOS:

    ./.venv/bin/python tests/test_media.py

Builds two tiny bits of test media with built-in macOS tools — a Hinglish voice note via `say`
and an image of a question rasterised via `qlmanage` — and runs each through the full pipeline
with the WhatsApp download stubbed. Confirms the media stage transcribes the audio (and language
mirroring keeps it Hinglish/Latin, not Devanagari), reads the image, and that both flow through
to a sensible reply. Real Gemini calls: 2 media (transcribe + read) plus each turn's generate.

Runs against a throwaway `aiwa_test` DB. Exits non-zero on failure.
"""

import asyncio
import os
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root

import psycopg  # noqa: E402

with psycopg.connect("postgresql://localhost:5432/postgres", autocommit=True) as _c:
    if not _c.execute("SELECT 1 FROM pg_database WHERE datname='aiwa_test'").fetchone():
        _c.execute("CREATE DATABASE aiwa_test")

os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost:5432/aiwa_test"

from sqlalchemy import select, text  # noqa: E402

from app import models  # noqa: E402,F401
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models import Message, Property, Tenant, User  # noqa: E402
from app.notifications import escalation  # noqa: E402
from app.pipeline import orchestrator  # noqa: E402
from app.pipeline.context import PipelineContext  # noqa: E402
from app.pipeline.stages import deliver, media  # noqa: E402
from app.rag import search as rag_search  # noqa: E402

with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

# --- stubs: capture WhatsApp sends, skip RAG embedding, and serve media bytes locally ---
sent: list[tuple] = []


async def fake_send_text(to, body):
    sent.append((to, body))


escalation.send_text = fake_send_text
deliver.send_text = fake_send_text


async def _no_docs(db, tenant_id, query, k=5):
    return []


rag_search.search = _no_docs

MEDIA: dict[str, bytes] = {}


async def fake_download(media_id):  # media stage imported download_media into its namespace
    return MEDIA[media_id]


media.download_media = fake_download


def _build_media() -> None:
    """Make a Hinglish voice note (WAV) and an image of a question (PNG) with macOS tools."""
    d = tempfile.mkdtemp()
    wav = pathlib.Path(d, "note.wav")
    subprocess.run(["say", "--data-format=LEI16@22050", "--file-format=WAVE", "-o", str(wav),
                    "Kya aapke paas Dwarka mein do BHK flat hai"], check=True)
    MEDIA["AUDIO"] = wav.read_bytes()

    txt = pathlib.Path(d, "q.txt")
    txt.write_text("Do you have a 2 BHK flat in Dwarka under 80 lakh?")
    subprocess.run(["qlmanage", "-t", "-s", "800", "-o", d, str(txt)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    MEDIA["IMAGE"] = pathlib.Path(d, "q.txt.png").read_bytes()


def _has_any(s: str, words) -> bool:
    low = (s or "").lower()
    return any(w.lower() in low for w in words)


def _has_devanagari(s: str) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in s or "")


async def main() -> None:
    _build_media()

    db = SessionLocal()
    tenant = Tenant(name="Acme Realty", industry="real_estate", whatsapp_phone_number_id="PHONE_TEST")
    db.add(tenant)
    db.flush()
    db.add(User(tenant_id=tenant.id, email="owner@acme.test", password_hash="x", role="owner"))
    db.add(Property(tenant_id=tenant.id, title="Dwarka Riverside 2BHK", city="Delhi",
                    locality="Dwarka", property_type="apartment", bedrooms=2, status="available"))
    db.commit()
    tenant_id = tenant.id
    db.close()

    # --- voice note (Hinglish) ---
    print("========== inbound audio: a Hinglish voice note ==========")
    db = SessionLocal()
    audio_ctx = PipelineContext(phone_number_id="PHONE_TEST", wa_from="919800000001",
                                wa_message_id="wamid.A", text="", msg_type="audio",
                                media_id="AUDIO", mime_type="audio/wav")
    await orchestrator.run(audio_ctx, db)
    db.close()

    assert _has_any(audio_ctx.text, ["dwarka", "bhk", "flat"]), \
        f"voice note was not transcribed sensibly: {audio_ctx.text!r}"
    assert not _has_devanagari(audio_ctx.text), f"Hinglish should stay Latin script: {audio_ctx.text!r}"
    assert "Latin script" in audio_ctx.language_directive, "language mirroring did not pick Latin/Hinglish"
    assert sent and sent[-1][0] == "919800000001" and sent[-1][1], "no reply sent for the voice note"
    assert not _has_devanagari(sent[-1][1]), "reply switched to Devanagari for a Hinglish note"
    print("  transcript:", audio_ctx.text[:80])
    print("  reply:", sent[-1][1][:80], "...")

    # --- image (a question rendered as a picture) ---
    print("========== inbound image: a question as a picture ==========")
    db = SessionLocal()
    image_ctx = PipelineContext(phone_number_id="PHONE_TEST", wa_from="919800000002",
                                wa_message_id="wamid.I", text="", msg_type="image",
                                media_id="IMAGE", mime_type="image/png")
    await orchestrator.run(image_ctx, db)
    db.close()

    assert _has_any(image_ctx.text, ["dwarka", "bhk", "flat", "lakh", "80"]), \
        f"image was not understood: {image_ctx.text!r}"
    assert sent and sent[-1][0] == "919800000002" and sent[-1][1], "no reply sent for the image"
    print("  image understood as:", image_ctx.text[:80])
    print("  reply:", sent[-1][1][:80], "...")

    # --- both media messages stored their extracted text as a transcript (for the dashboard) ---
    db = SessionLocal()
    media_msgs = db.scalars(select(Message).where(Message.tenant_id == tenant_id,
                                                  Message.direction == "in",
                                                  Message.type.in_(("audio", "image")))).all()
    assert len(media_msgs) == 2 and all(m.transcript for m in media_msgs), \
        "inbound media messages did not record a transcript"
    db.close()
    print("  transcripts persisted on both inbound media messages")

    print("\nPASS: Phase 8 verify — voice note transcribed (Hinglish preserved) and image understood, "
          "both flow through to a reply")


if __name__ == "__main__":
    asyncio.run(main())
