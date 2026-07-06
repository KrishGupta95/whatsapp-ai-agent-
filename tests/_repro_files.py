"""FIX 2 verification: one request can create a property AND attach several mixed files
(images/videos → property_media, PDFs → documents + ingestion); the edit page can batch-upload
mixed files too; and a batch-uploaded image can be made hero.
Gemini is NOT called — ingest is stubbed to just store+queue the PDF (no embedding cost).
Runs against a throwaway aiwa_test DB (never touches dev data)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psycopg
with psycopg.connect("postgresql://localhost:5432/postgres", autocommit=True) as _c:
    if not _c.execute("SELECT 1 FROM pg_database WHERE datname='aiwa_test'").fetchone():
        _c.execute("CREATE DATABASE aiwa_test")
os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost:5432/aiwa_test"
os.environ["MEDIA_ROOT"] = tempfile.mkdtemp(prefix="aiwa_media_")

from sqlalchemy import text
from fastapi.testclient import TestClient
from app import models
from app.database import Base, engine, SessionLocal
import app.dashboard as dashboard
from app.main import app
from app.auth import hash_password, _sign, COOKIE_NAME

with engine.begin() as conn:
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

db = SessionLocal()
t = models.Tenant(name="Files Realty"); db.add(t); db.flush()
u = models.User(tenant_id=t.id, email="o@x.com", password_hash=hash_password("pw"), role="owner")
db.add(u); db.commit()
uid = str(u.id)
db.close()

# Store + queue the PDF without calling Gemini (mirrors real ingest's commit, skips embedding).
async def fake_ingest(db, doc, data):
    doc.status = "processing"; db.commit(); return 0
dashboard.ingest.ingest_document = fake_ingest

client = TestClient(app, raise_server_exceptions=False)
client.cookies.set(COOKIE_NAME, _sign(uid))


def counts(db, pid):
    m = db.query(models.PropertyMedia).filter_by(property_id=pid).all()
    docs = db.query(models.Document).filter_by(property_id=pid).all()
    return ([x for x in m if x.kind == "image"], [x for x in m if x.kind == "video"], docs)


# --- 1) Create property with several mixed files in ONE request ---
r = client.post("/p/properties",
    data={"title": "Sea View 3BHK", "city": "Mumbai", "property_type": "apartment"},
    files=[("files", ("front.jpg", b"\xff\xd8img1", "image/jpeg")),
           ("files", ("plan.png", b"\x89PNGimg2", "image/png")),
           ("files", ("tour.mp4", b"vid-bytes", "video/mp4")),
           ("files", ("brochure.pdf", b"%PDF-1.4 fake", "application/pdf"))],
    follow_redirects=False)
pid = r.headers["location"].rsplit("/", 1)[-1]

db = SessionLocal()
imgs, vids, docs = counts(db, pid)
create_ok = (r.status_code == 303 and len(imgs) == 2 and len(vids) == 1 and len(docs) == 1
             and docs[0].source_type == "pdf")
print(f"CREATE  status={r.status_code} images={len(imgs)} videos={len(vids)} docs={len(docs)} "
      f"doc(src={docs[0].source_type},status={docs[0].status}) -> expect 303/2/1/1/pdf")

# --- 2) Batch upload MORE mixed files on the edit page (one more image + one more PDF) ---
r2 = client.post(f"/p/properties/{pid}/files",
    files=[("files", ("balcony.jpg", b"\xff\xd8img3", "image/jpeg")),
           ("files", ("floorplan.pdf", b"%PDF-1.4 more", "application/pdf"))],
    follow_redirects=False)
db.expire_all()
imgs, vids, docs = counts(db, pid)
batch_ok = (r2.status_code == 303 and len(imgs) == 3 and len(vids) == 1 and len(docs) == 2)
print(f"BATCH   status={r2.status_code} images={len(imgs)} videos={len(vids)} docs={len(docs)} "
      f"-> expect 303/3/1/2")

# --- 3) Set a different (batch-uploaded) image as hero ---
target = next(m for m in imgs if not m.is_hero)  # nothing is hero until now
r3 = client.post(f"/p/media/{target.id}/hero", follow_redirects=False)
db.expire_all()
imgs, _, _ = counts(db, pid)
prop = db.get(models.Property, pid)
heroes = [m for m in imgs if m.is_hero]
hero_ok = (r3.status_code == 303 and len(heroes) == 1 and heroes[0].id == target.id
           and prop.hero_image_url == target.url)
print(f"HERO    status={r3.status_code} num_heroes={len(heroes)} is_target={bool(heroes) and heroes[0].id==target.id} "
      f"prop.hero_url_matches={prop.hero_image_url == target.url}")
db.close()

ok = create_ok and batch_ok and hero_ok
print("RESULT:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
