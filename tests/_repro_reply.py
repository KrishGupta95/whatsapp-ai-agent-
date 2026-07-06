"""FIX 1 verification: a WhatsApp send failure must NOT 500 the owner's reply,
and the reply must be saved as a sender='human' outbound message.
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
t = models.Tenant(name="Repro Realty"); db.add(t); db.flush()
u = models.User(tenant_id=t.id, email="o@x.com", password_hash=hash_password("pw"), role="owner")
db.add(u); db.flush()
ct = models.Contact(tenant_id=t.id, wa_phone="+919000000002", name="Cust")
db.add(ct); db.flush()
cv = models.Conversation(tenant_id=t.id, contact_id=ct.id, ai_enabled=False, status="human_active")
db.add(cv); db.commit()
uid, cid, cvid = str(u.id), str(cv.id), cv.id
db.close()

# Simulate WhatsApp rejecting the send (real token, unreachable/idle recipient).
async def boom(to, body):
    raise RuntimeError("WhatsApp API 400: recipient not in 24h window")
dashboard.send_text = boom

client = TestClient(app, raise_server_exceptions=False)
client.cookies.set(COOKIE_NAME, _sign(uid))
r = client.post(f"/chats/{cid}/reply", data={"body": "hello from owner"}, follow_redirects=False)
print("STATUS:", r.status_code, "(expect 303, not 500)")

d2 = SessionLocal()
msgs = d2.query(models.Message).filter_by(conversation_id=cvid).all()
rows = [(m.sender, m.direction, m.content) for m in msgs]
d2.close()
print("SAVED:", rows)

ok = r.status_code == 303 and ("human", "out", "hello from owner") in rows
print("RESULT:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
