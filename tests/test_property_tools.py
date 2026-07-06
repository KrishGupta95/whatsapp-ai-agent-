"""Phase 4 verify. Runnable with the project venv:

    ./.venv/bin/python tests/test_property_tools.py

Part A (ONE real Gemini exchange — kept minimal): sends "budget 1 crore, flat in Delhi"
through the full pipeline and asserts the model called search_properties and the deliver
stage queued exactly the matching Delhi in-budget properties' hero images (excluding the
over-budget Delhi villa and the Mumbai flat).

Part B (NO Gemini calls — stubbed provider): simulates the model calling get_property_media
and asserts the real tenant-scoped media query returns that property's extra photos/videos
and the deliver stage sends them.

WhatsApp sends are stubbed. Runs against a throwaway `aiwa_test` DB. Exits non-zero on failure.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root

import psycopg  # noqa: E402

with psycopg.connect("postgresql://localhost:5432/postgres", autocommit=True) as _c:
    if not _c.execute("SELECT 1 FROM pg_database WHERE datname='aiwa_test'").fetchone():
        _c.execute("CREATE DATABASE aiwa_test")

os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost:5432/aiwa_test"

from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402,F401
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.llm.base import LLMResponse, ToolCall  # noqa: E402
from app.models import Property, PropertyMedia, Tenant  # noqa: E402
from app.pipeline import orchestrator  # noqa: E402
from app.pipeline.context import PipelineContext  # noqa: E402
from app.pipeline.stages import deliver, generate  # noqa: E402

with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

# --- stub WhatsApp sends; record what would have gone out --------------------
sent_text: list[tuple] = []
sent_media: list[tuple] = []


async def fake_send_text(to, body):
    sent_text.append((to, body))


async def fake_send_media(to, kind, url, caption=None):
    sent_media.append((to, kind, url, caption))


deliver.send_text = fake_send_text
deliver.send_media = fake_send_media


# --- seed one tenant + inventory ---------------------------------------------
def seed():
    db = SessionLocal()
    tenant = Tenant(name="Acme Realty", industry="real_estate", whatsapp_phone_number_id="PHONE_TEST")
    db.add(tenant)
    db.flush()

    def prop(title, city, price, ptype, hero):
        p = Property(tenant_id=tenant.id, title=title, city=city, price=price, bedrooms=2,
                     property_type=ptype, status="available", hero_image_url=hero)
        db.add(p)
        db.flush()
        return p

    a = prop("2BHK in Saket", "Delhi", 9000000, "apartment", "http://x/saket_hero.png")     # ≤1cr ✓
    b = prop("3BHK in Dwarka", "Delhi", 10000000, "apartment", "http://x/dwarka_hero.png")   # =1cr ✓
    prop("Luxury Villa Vasant", "Delhi", 25000000, "villa", "http://x/villa_hero.png")       # >1cr ✗
    prop("2BHK in Andheri", "Mumbai", 8000000, "apartment", "http://x/andheri_hero.png")     # wrong city ✗

    # extra media on B for the get_property_media path
    db.add_all([
        PropertyMedia(tenant_id=tenant.id, property_id=b.id, kind="image",
                      url="http://x/dwarka_2.png", caption="Living room", is_hero=False),
        PropertyMedia(tenant_id=tenant.id, property_id=b.id, kind="video",
                      url="http://x/dwarka_tour.mp4", caption="Walkthrough", is_hero=False),
    ])
    db.commit()
    ids = {"tenant": tenant.id, "a": a.id, "b": b.id}
    db.close()
    return ids


IDS = seed()


async def part_a():
    print("========== PART A: 'budget 1cr in Delhi' → search_properties + hero images (real Gemini) ==========")
    sent_text.clear()
    sent_media.clear()
    db = SessionLocal()
    ctx = PipelineContext(
        phone_number_id="PHONE_TEST", wa_from="919812345678", wa_message_id="wamid.A1",
        text="Hi! My budget is 1 crore (10000000 rupees) maximum and I want a flat in Delhi. What do you have?",
    )
    await orchestrator.run(ctx, db)
    db.close()

    hero_urls = {m[2] for m in sent_media}
    print("  AI reply:", (sent_text[0][1][:160] if sent_text else "(none)"))
    print("  hero images sent:", hero_urls)

    assert sent_text and sent_text[0][1].strip(), "no text reply was sent"
    assert "http://x/saket_hero.png" in hero_urls, "in-budget Delhi flat (Saket) hero missing"
    assert "http://x/dwarka_hero.png" in hero_urls, "in-budget Delhi flat (Dwarka) hero missing"
    assert "http://x/villa_hero.png" not in hero_urls, "over-budget Delhi villa should be excluded"
    assert "http://x/andheri_hero.png" not in hero_urls, "Mumbai flat (wrong city) should be excluded"
    assert all(m[1] == "image" for m in sent_media), "hero media should be sent as images"
    print("  PART A OK: model searched, correct tenant-scoped matches returned with one hero image each\n")


class FakeMediaProvider:
    """Turn 1 (tools present): model asks for property B's media. Turn 2: writes the reply."""

    def __init__(self, property_id):
        self.property_id = property_id
        self.calls = 0

    async def generate(self, *, system, messages, tools=None):
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(text=None, finish_reason="tool_calls", tool_calls=[
                ToolCall(name="get_property_media", args={"property_id": str(self.property_id)})
            ])
        return LLMResponse(text="Sure! Here are more photos and a video of the Dwarka flat.")


async def part_b():
    print("========== PART B: 'send more photos' → get_property_media (stubbed provider, no Gemini) ==========")
    sent_text.clear()
    sent_media.clear()
    fake = FakeMediaProvider(IDS["b"])
    generate.get_provider = lambda: fake  # no real Gemini call in this part

    db = SessionLocal()
    ctx = PipelineContext(
        phone_number_id="PHONE_TEST", wa_from="919812345678", wa_message_id="wamid.B1",
        text="Can you send me more photos and a video of the Dwarka flat?",
    )
    await orchestrator.run(ctx, db)
    db.close()

    urls = {m[2] for m in sent_media}
    kinds = {m[1] for m in sent_media}
    print("  media sent:", sent_media)
    assert fake.calls == 2, "expected one tool round then a prose reply"
    assert urls == {"http://x/dwarka_2.png", "http://x/dwarka_tour.mp4"}, f"wrong media pulled: {urls}"
    assert kinds == {"image", "video"}, f"expected image+video, got {kinds}"
    assert sent_text and sent_text[0][1], "reply text not sent alongside media"
    print("  PART B OK: get_property_media pulled the property's photos+video and deliver sent them\n")


async def main():
    await part_a()
    await part_b()
    print("PASS: Phase 4 verify — property search + media tools return DB-grounded matches with images")


if __name__ == "__main__":
    asyncio.run(main())
