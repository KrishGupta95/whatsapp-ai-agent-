"""Phase 3 verify. Makes REAL Gemini calls. Run with the project venv:

    ./.venv/bin/python tests/test_llm_language.py

Part A: proves the grounded assistant mirrors the customer's language (English, Hindi,
Hinglish). Part B: runs the full pipeline (ingestion→language→memory→generate→deliver)
end-to-end against a throwaway `aiwa_test` DB with the WhatsApp send stubbed out.
Exits non-zero on any failure.
"""

import asyncio
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root

import psycopg  # noqa: E402

with psycopg.connect("postgresql://localhost:5432/postgres", autocommit=True) as _c:
    if not _c.execute("SELECT 1 FROM pg_database WHERE datname='aiwa_test'").fetchone():
        _c.execute("CREATE DATABASE aiwa_test")

os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost:5432/aiwa_test"

from sqlalchemy import select, text  # noqa: E402

from app import models  # noqa: E402,F401
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.llm.factory import get_provider  # noqa: E402
from app.models import Message, Tenant  # noqa: E402
from app.pipeline import orchestrator  # noqa: E402
from app.pipeline.context import PipelineContext  # noqa: E402
from app.pipeline.stages import deliver  # noqa: E402
from app.prompts.system_prompt import build_system_prompt  # noqa: E402

with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)


def has_devanagari(s: str) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in s)


# Distinctive romanized-Hindi tokens — English loanwords (flat/budget/location) deliberately excluded.
HINGLISH_TOKENS = {
    "aap", "aapko", "aapke", "aapki", "aapka", "mujhe", "mera", "meri", "hai", "hain",
    "ghar", "chahiye", "kya", "kaise", "karenge", "kariye", "kijiye", "namaste",
    "dhanyavaad", "dhanyawad", "haan", "nahi", "batayein", "bataiye", "sakte", "sakta",
    "madad", "kripya", "kitne", "kitna", "aapse",
}


def directive(msg: str) -> str:
    if has_devanagari(msg):
        return ("The customer's latest message is in Hindi (Devanagari script). "
                "Reply in Hindi using Devanagari script.")
    return ("The customer's latest message is in Latin script. If it is English, reply in "
            "English. If it is Hinglish (Hindi written in Latin script), reply in natural "
            "Hinglish. Mirror the customer's exact language and script.")


CASES = [
    ("English", "Hi, I'm looking for a 2BHK apartment in Delhi. Can you help me?"),
    ("Hindi", "नमस्ते, मुझे दिल्ली में एक 2BHK फ्लैट चाहिए। क्या आप मेरी मदद कर सकते हैं?"),
    ("Hinglish", "Namaste, mujhe Delhi mein ek 2BHK flat chahiye. Aap meri madad kar sakte hain?"),
]


async def part_a() -> None:
    print("========== PART A: language mirroring (real Gemini calls) ==========")
    provider = get_provider()
    for label, msg in CASES:
        system = build_system_prompt("Acme Realty", "real_estate") + \
            "\n\nLANGUAGE FOR THIS MESSAGE:\n" + directive(msg)
        resp = await provider.generate(system=system, messages=[{"role": "user", "content": msg}])
        reply = (resp.text or "").strip()
        print(f"\n[{label}]\n  CUSTOMER: {msg}\n  AI:       {reply}")
        assert reply, f"{label}: empty reply"
        if label == "Hindi":
            assert has_devanagari(reply), "Hindi reply is not in Devanagari script"
        else:
            assert not has_devanagari(reply), f"{label} reply unexpectedly used Devanagari"
        if label == "Hinglish":
            tokens = set(re.findall(r"[a-z]+", reply.lower()))
            assert tokens & HINGLISH_TOKENS, f"Hinglish reply has no romanized-Hindi tokens: {reply!r}"
    print("\nPART A OK: English→English, Hindi→Hindi, Hinglish→Hinglish\n")


async def part_b() -> None:
    print("========== PART B: full pipeline end-to-end (WhatsApp send stubbed) ==========")
    sent = []

    async def fake_send(to, body):
        sent.append((to, body))

    deliver.send_text = fake_send  # don't hit the real WhatsApp API in the test

    db = SessionLocal()
    tenant = Tenant(name="Acme Realty", industry="real_estate", whatsapp_phone_number_id="PHONE_TEST")
    db.add(tenant)
    db.commit()

    ctx = PipelineContext(
        phone_number_id="PHONE_TEST",
        wa_from="919812345678",
        wa_message_id="wamid.TEST1",
        text="नमस्ते, क्या आपके पास दिल्ली में 2BHK फ्लैट है?",
    )
    await orchestrator.run(ctx, db)

    outbound = db.scalars(select(Message).where(Message.direction == "out")).all()
    inbound = db.scalars(select(Message).where(Message.direction == "in")).all()
    assert len(inbound) == 1, "inbound message not persisted"
    assert len(outbound) == 1 and outbound[0].content, "AI reply not persisted"
    assert has_devanagari(outbound[0].content), "AI reply to Hindi message is not in Hindi"
    assert sent and sent[0][0] == "919812345678", "reply not dispatched to the WhatsApp client"
    print(f"  inbound persisted, AI reply persisted + dispatched:\n  AI: {outbound[0].content[:140]}")
    print("\nPART B OK: pipeline resolved tenant/contact/conversation, generated + delivered a grounded reply\n")
    db.close()


async def embed_smoke() -> None:
    # Embeddings aren't used until Phase 5; this is informational only, never fatal.
    try:
        vecs = await get_provider().embed(["hello world"])
        print(f"(info) embedding path works: dim={len(vecs[0])}")
    except Exception as e:  # noqa: BLE001
        print(f"(info) embedding path not confirmed (Phase 5 concern): {repr(e)[:120]}")


async def main() -> None:
    await part_a()
    await part_b()
    await embed_smoke()
    print("PASS: Phase 3 verify — grounded AI replies with EN/Hindi/Hinglish mirroring")


if __name__ == "__main__":
    asyncio.run(main())
