"""Seed the dev DB for the dashboard (Phase 9, Part 1). No Gemini/WhatsApp calls.

    ./.venv/bin/python -m app.seed

Ensures the schema exists, creates (or resets) the first owner user and prints working
login credentials, and adds a couple of sample conversations if the tenant has none.
"""

import secrets

from sqlalchemy import select, text

from app import crud
from app.auth import hash_password
from app.database import Base, SessionLocal, engine
from app.models import Contact, Conversation, Message, Property, Tenant, User

OWNER_EMAIL = "owner@demo.local"

_HERO = "https://images.unsplash.com/photo-{}?w=1000&q=80&auto=format&fit=crop"

# 10 realistic demo listings (Delhi/Gurgaon/Noida/Mumbai). hero = Unsplash photo id.
DEMO_PROPERTIES = [
    dict(title="2 BHK Apartment in Dwarka", city="Delhi", locality="Sector 19, Dwarka",
         property_type="apartment", status="available", price=9500000, bedrooms=2,
         bathrooms=2, area_sqft=1150, hero="1512917774080-9991f1c4c750",
         description="Bright 2 BHK in a gated society with clubhouse, covered parking and metro connectivity."),
    dict(title="3 BHK in DLF Phase 5", city="Gurgaon", locality="Golf Course Road",
         property_type="apartment", status="available", price=24000000, bedrooms=3,
         bathrooms=3, area_sqft=1850, hero="1600596542815-ffad4c1539a9",
         description="Spacious 3 BHK with modular kitchen, two balconies and premium amenities on Golf Course Road."),
    dict(title="Luxury Villa on Golf Course Road", city="Gurgaon", locality="Sector 42",
         property_type="villa", status="available", price=50000000, bedrooms=5,
         bathrooms=6, area_sqft=4200, hero="1600585154340-be6161a56a0c",
         description="Independent 5 BHK villa with private lawn, home theatre and staff quarters in a premium enclave."),
    dict(title="Studio Apartment in Sector 62", city="Noida", locality="Sector 62",
         property_type="apartment", status="available", price=4200000, bedrooms=1,
         bathrooms=1, area_sqft=620, hero="1502672260266-1c1ef2d93688",
         description="Compact, well-lit studio ideal for a first home or rental investment, close to the IT park."),
    dict(title="4 BHK Penthouse in Sector 150", city="Noida", locality="Sector 150",
         property_type="apartment", status="hold", price=31000000, bedrooms=4,
         bathrooms=4, area_sqft=2600, hero="1600607687939-ce8a6c25118c",
         description="Duplex penthouse with a private terrace, overlooking a sports city and green belt."),
    dict(title="Sea-View 3 BHK in Bandra West", city="Mumbai", locality="Bandra West",
         property_type="apartment", status="available", price=47500000, bedrooms=3,
         bathrooms=3, area_sqft=1500, hero="1580216643062-cf460548a66a",
         description="Sea-facing 3 BHK on a high floor with wraparound windows, minutes from Bandstand."),
    dict(title="2 BHK in Powai", city="Mumbai", locality="Hiranandani Gardens, Powai",
         property_type="apartment", status="sold", price=18500000, bedrooms=2,
         bathrooms=2, area_sqft=980, hero="1512918728675-ed5a9ecdebfd",
         description="Lake-view 2 BHK in a well-known township with schools, malls and lush surroundings."),
    dict(title="Independent Villa on Sohna Road", city="Gurgaon", locality="Sohna Road",
         property_type="villa", status="available", price=38000000, bedrooms=4,
         bathrooms=5, area_sqft=3200, hero="1600047509807-ba8f99d2cdde",
         description="Corner 4 BHK villa with double-height living room, private garden and 3-car parking."),
    dict(title="Residential Plot on Yamuna Expressway", city="Noida", locality="Sector 22D",
         property_type="plot", status="available", price=6500000, bedrooms=None,
         bathrooms=None, area_sqft=1800, hero="1500382017468-9049fed747ef",
         description="Freehold 200 sq-yd plot in an approved township near the upcoming Jewar airport."),
    dict(title="Chattarpur Farmhouse", city="Delhi", locality="Chattarpur",
         property_type="villa", status="available", price=45000000, bedrooms=4,
         bathrooms=4, area_sqft=5000, hero="1580587771525-78b9dba3b914",
         description="Sprawling farmhouse with landscaped gardens, a pool and banquet lawn for events."),
]


def _demo_properties(db, tenant_id) -> int:
    """Add the demo listings this tenant doesn't already have (idempotent by title)."""
    have = {p.title for p in db.scalars(select(Property).where(Property.tenant_id == tenant_id))}
    added = 0
    for d in DEMO_PROPERTIES:
        if d["title"] in have:
            continue
        fields = {k: v for k, v in d.items() if k != "hero"}
        crud.save(db, Property(tenant_id=tenant_id, hero_image_url=_HERO.format(d["hero"]), **fields))
        added += 1
    return added


def _ensure_schema() -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)  # idempotent; no-op if alembic already built it


def _sample_chats(db, tenant_id) -> None:
    # (name, phone, ai_enabled, [(direction, sender, text), ...])
    demos = [
        ("Aisha Khan", "+919000000001", True, [
            ("in", "customer", "Hi, is the 2BHK in Bandra still available?"),
            ("out", "ai", "Yes, it's available. Would you like to see photos and pricing?"),
            ("in", "customer", "Yes please."),
        ]),
        ("Rohan Mehta", "+919000000002", False, [
            ("in", "customer", "I'd like to speak to a human agent about a discount."),
            ("out", "ai", "Sure — connecting you to one of our agents now."),
        ]),
    ]
    for name, phone, ai_on, msgs in demos:
        contact = crud.save(db, Contact(tenant_id=tenant_id, wa_phone=phone, name=name))
        conv = crud.save(db, Conversation(
            tenant_id=tenant_id, contact_id=contact.id, ai_enabled=ai_on,
            status="ai_active" if ai_on else "human_active"))
        for direction, sender, body in msgs:
            crud.save(db, Message(tenant_id=tenant_id, conversation_id=conv.id,
                                  direction=direction, sender=sender, type="text", content=body))


def main() -> None:
    _ensure_schema()
    db = SessionLocal()
    try:
        tenant = db.scalar(select(Tenant).order_by(Tenant.created_at.asc()))
        if tenant is None:
            tenant = crud.save(db, Tenant(name="Demo Realty"))

        password = secrets.token_urlsafe(9)  # fresh each run so creds always work
        user = db.scalar(select(User).where(User.email == OWNER_EMAIL))
        if user is None:
            user = User(tenant_id=tenant.id, email=OWNER_EMAIL, role="owner",
                        password_hash=hash_password(password))
        else:
            user.password_hash = hash_password(password)
        crud.save(db, user)

        if db.scalar(select(Conversation).where(Conversation.tenant_id == tenant.id)) is None:
            _sample_chats(db, tenant.id)

        added = _demo_properties(db, tenant.id)
        print(f"\nDemo properties: +{added} added "
              f"({len(DEMO_PROPERTIES)} total defined; existing ones skipped).")

        print("\n=== Dashboard login ===")
        print("URL:      http://localhost:8000/login")
        print(f"Email:    {OWNER_EMAIL}")
        print(f"Password: {password}")
        print("=======================\n")
    finally:
        db.close()


if __name__ == "__main__":
    main()
