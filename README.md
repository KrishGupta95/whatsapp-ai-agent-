# WhatsApp AI Real-Estate Platform

Multi-tenant, agentic WhatsApp AI platform. This repo currently contains **Phase 0 – Phase 3**
(a runnable FastAPI app, the full database schema + CRM CRUD APIs, and a grounded AI reply
pipeline that mirrors the customer's language). All later phases are described in `BUILD_SPEC.md`
and should be built one at a time by the coding agent.

## What's here now
```
app/
  main.py              # FastAPI app + /health + router registration + /media static mount
  config.py            # env settings (WhatsApp + database + media + LLM)
  database.py          # SQLAlchemy engine/session/Base
  models.py            # all 11 tables (spec §3)
  schemas.py           # Pydantic request/response models
  crud.py              # tenant-scoped query helpers (multi-tenancy backbone)
  deps.py              # X-Tenant-Id resolution dependency
  crm/                 # CRUD routers: tenants, properties, media, leads, conversations, meetings
  llm/                 # swappable provider: base (interfaces) + gemini + factory
  prompts/             # grounding system prompt (spec §9)
  pipeline/            # orchestrator + context + stages (ingestion→language→memory→generate→deliver)
  whatsapp/            # webhook verify/receive (calls the pipeline) + Cloud API client + parser
alembic/               # migrations (initial schema in versions/)
tests/test_crm.py      # Phase 2 self-check (plain python)
tests/test_llm_language.py  # Phase 3 self-check: EN/Hindi/Hinglish mirroring (makes real Gemini calls)
requirements.txt
.env.example
BUILD_SPEC.md          # full design + phased roadmap (source of truth)
CLAUDE.md              # standing rules for the coding agent
```

## Run it (Phase 0 + Phase 1)

1. Create a virtual env and install deps:
   ```
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Copy env and fill in your Meta WhatsApp values:
   ```
   cp .env.example .env
   # set WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_VERIFY_TOKEN
   ```
3. Start the server:
   ```
   uvicorn app.main:app --reload --port 8000
   ```
4. Check it's alive: open http://localhost:8000/health → `{"status":"ok"}`.

## Database + CRM (Phase 2)

The app uses **PostgreSQL + pgvector**. On a Mac with Homebrew this is a one-time setup:

```
brew install postgresql@17 pgvector      # install server + vector extension
brew services start postgresql@17         # run it in the background (starts on login)
createdb aiwa                             # create the database
psql -d aiwa -c "CREATE EXTENSION IF NOT EXISTS vector;"   # (also done by the migration)
```

`DATABASE_URL` in `.env` defaults to the local server (`postgresql+psycopg://localhost:5432/aiwa`).
Create the tables by running the migration:

```
./.venv/bin/alembic upgrade head
```

Then start the app (`uvicorn app.main:app --reload --port 8000`) and use the CRM API. Every
tenant-scoped request needs an `X-Tenant-Id` header. Bootstrap a tenant, then create a property
with an image:

```
# 1. create a tenant, note its id
curl -s -X POST localhost:8000/tenants -H 'content-type: application/json' \
     -d '{"name":"Acme Realty","industry":"real_estate"}'

# 2. create a property (use the tenant id from step 1)
curl -s -X POST localhost:8000/properties -H "X-Tenant-Id: <TENANT_ID>" \
     -H 'content-type: application/json' \
     -d '{"title":"2BHK in Saket","city":"Delhi","price":9500000,"bedrooms":2,"property_type":"apartment"}'

# 3. upload a hero image (multipart form)
curl -s -X POST localhost:8000/properties/<PROPERTY_ID>/media -H "X-Tenant-Id: <TENANT_ID>" \
     -F "file=@/path/to/photo.jpg" -F "kind=image" -F "is_hero=true"

# 4. list / query
curl -s "localhost:8000/properties?city=Delhi&min_price=9000000&max_price=10000000" \
     -H "X-Tenant-Id: <TENANT_ID>"
```

Full interactive API docs (every endpoint: properties, property media, contacts/leads,
conversations, messages, meetings) are at http://localhost:8000/docs. Uploaded media is stored
under `media/` and served at `/media/...`.

**Self-check** (spins up a throwaway `aiwa_test` DB, verifies the flow + tenant isolation):

```
./.venv/bin/python tests/test_crm.py     # prints "PASS: ..." and exits 0
```

## AI replies (Phase 3)

The AI is behind a swappable provider interface (`app/llm/`); only that folder imports a model
SDK. It currently uses **Gemini** via the `google-genai` SDK. Set your key in `.env`:

```
LLM_PROVIDER=gemini
GEMINI_API_KEY=<your key>
GEMINI_MODEL=gemini-2.5-flash          # gemini-1.5-* are retired
GEMINI_EMBED_MODEL=gemini-embedding-001
```

An inbound WhatsApp message now runs the pipeline
`ingestion → language → memory → generate → deliver`: it resolves the tenant (by
`phone_number_id`), finds/creates the contact + conversation, generates a **grounded** reply that
**mirrors the customer's language** (English→English, Hindi→Hindi, Hinglish→Hinglish), stores it,
and sends it back. To route messages to a tenant, set that tenant's `whatsapp_phone_number_id`
(via the DB or a future admin screen).

**Self-check** (makes real Gemini calls — needs `GEMINI_API_KEY`):

```
./.venv/bin/python tests/test_llm_language.py   # prints the 3 replies + "PASS: Phase 3 verify"
```

## Connect WhatsApp (to test the echo)

1. Expose your local server publicly (Meta needs an HTTPS URL):
   ```
   ngrok http 8000
   ```
2. In the Meta app dashboard → WhatsApp → Configuration → Webhook:
   - Callback URL: `https://<your-ngrok-domain>/webhook`
   - Verify token: the same value as `WHATSAPP_VERIFY_TOKEN` in `.env`
   - Subscribe to the `messages` field.
3. Send a WhatsApp message to your test number. You should get `Echo: <your text>` back.

If verification fails, the token in Meta and in `.env` don't match. If you get no echo,
check `WHATSAPP_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID`, and watch the uvicorn logs.

## Building the rest with Claude Code

1. Open this folder in Claude Code. It auto-loads `CLAUDE.md` (the standing rules) every prompt.
2. Install the ponytail minimal-code skill once (two separate prompts):
   ```
   /plugin marketplace add DietrichGebert/ponytail
   /plugin install ponytail@ponytail
   ```
   (Node.js must be on your PATH. On the desktop app, install via Customize → personal
   plugins → Create plugin and add marketplace → Add from repository → paste the repo URL.)
3. Then prompt one phase at a time, e.g.:
   > "Read BUILD_SPEC.md. Build Phase 2 only. Stop when its verify step passes."

   Do not let it skip ahead. Finish and verify each phase before the next.
