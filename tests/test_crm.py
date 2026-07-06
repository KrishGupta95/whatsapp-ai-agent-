"""Phase 2 self-check. Runnable with the project venv:

    ./.venv/bin/python tests/test_crm.py

Exercises the CRM end-to-end against a throwaway `aiwa_test` database (never touches
dev data) and asserts the property+media flow and tenant isolation. Exits non-zero on
any failure. No test framework — just asserts, per the project's minimal-code rule.
"""

import base64
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root

import psycopg

# Point the app at a throwaway DB + temp media dir BEFORE importing anything under app.
# (env vars take priority over .env in pydantic-settings.)
with psycopg.connect("postgresql://localhost:5432/postgres", autocommit=True) as _c:
    if not _c.execute("SELECT 1 FROM pg_database WHERE datname='aiwa_test'").fetchone():
        _c.execute("CREATE DATABASE aiwa_test")

os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost:5432/aiwa_test"
os.environ["MEDIA_ROOT"] = tempfile.mkdtemp(prefix="aiwa_media_")

from sqlalchemy import text  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402,F401  (registers tables on Base.metadata)
from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

# Fresh schema on the test DB.
with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

client = TestClient(app)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def main() -> None:
    # tenant + tenant-scoped header
    tid = client.post("/tenants", json={"name": "Test Realty"}).json()["id"]
    hdr = {"X-Tenant-Id": tid}

    # unknown tenant is rejected
    assert client.get("/properties", headers={"X-Tenant-Id": tid[:-1] + "0"}).status_code == 404

    # create property — no hero yet
    prop = client.post(
        "/properties",
        headers=hdr,
        json={"title": "2BHK", "city": "Delhi", "price": 9500000, "bedrooms": 2,
              "property_type": "apartment"},
    ).json()
    pid = prop["id"]
    assert prop["hero_image_url"] is None

    # upload two images; the first is the hero
    m1 = client.post(f"/properties/{pid}/media", headers=hdr,
                     files={"file": ("hero.png", PNG, "image/png")},
                     data={"kind": "image", "is_hero": "true"}).json()
    client.post(f"/properties/{pid}/media", headers=hdr,
                files={"file": ("2.png", PNG, "image/png")}, data={"kind": "image"})

    # uploading a hero set the property's hero_image_url
    assert m1["is_hero"] is True
    assert client.get(f"/properties/{pid}", headers=hdr).json()["hero_image_url"] == m1["url"]
    assert len(client.get(f"/properties/{pid}/media", headers=hdr).json()) == 2

    # query filters
    hit = client.get("/properties?city=Delhi&min_price=9000000&max_price=10000000", headers=hdr)
    assert len(hit.json()) == 1
    assert client.get("/properties?city=Mumbai", headers=hdr).json() == []

    # moving the hero updates both media flags and the property
    m2_id = [m["id"] for m in client.get(f"/properties/{pid}/media", headers=hdr).json()
             if not m["is_hero"]][0]
    moved = client.post(f"/property-media/{m2_id}/hero", headers=hdr).json()
    assert client.get(f"/properties/{pid}", headers=hdr).json()["hero_image_url"] == moved["url"]

    # tenant isolation: a second tenant cannot see the first tenant's property
    tid2 = client.post("/tenants", json={"name": "Other"}).json()["id"]
    hdr2 = {"X-Tenant-Id": tid2}
    assert client.get(f"/properties/{pid}", headers=hdr2).status_code == 404
    assert client.get("/properties", headers=hdr2).json() == []

    print("PASS: Phase 2 CRM flow + tenant isolation")


if __name__ == "__main__":
    main()
