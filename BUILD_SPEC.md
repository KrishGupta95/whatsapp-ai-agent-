# WhatsApp AI Real-Estate Platform — Build Blueprint

> **Purpose of this document.** This is the single source of truth a coding agent
> follows to build the system from scratch, correctly, in phases. Each phase ends
> in something that *runs and is testable*. Do not skip ahead: finish and verify a
> phase before starting the next.

---

## 0. Product summary

An agentic AI platform that lets a real-estate business automate customer
conversations over WhatsApp. The AI:

- Replies in a **friendly, professional, sales-oriented** tone and tries to convert leads.
- **Mirrors the customer's language**: English → English, Hindi → Hindi, Hinglish → Hinglish.
- Is **strictly grounded**: it only states facts that come from owner-provided data
  (property database + uploaded brochures/PDFs/text/images/videos). It never invents
  prices, availability, or property details. If it doesn't know, it escalates.
- **Matches properties from the database**: when a lead gives budget + location, the AI
  runs a structured query and presents matching properties with one hero image each,
  and can send more images/videos on request.
- **Escalates to a human** for discounts, negotiation, explicit "talk to a human"
  requests, low confidence, or frustration — firing a dashboard alert, a ringing/urgent
  push, and an email.
- **Books meetings** that appear in the CRM.
- Is **multi-tenant** from day one (same codebase serves many businesses/industries via config).

**Design principle:** We do not promise "zero mistakes." We make errors invisible by
(1) grounding tightly in owner data and (2) escalating to a human whenever anything is
uncertain or high-stakes. Reliability comes from the architecture, not from trusting the model.

---

## 1. Tech stack (fixed decisions)

| Concern | Choice |
|---|---|
| Language / framework | **Python 3.11+, FastAPI** |
| Async server | Uvicorn |
| Database | **PostgreSQL** + **pgvector** extension (relational data + embeddings in one DB) |
| ORM / migrations | SQLAlchemy 2.x + Alembic |
| Object storage (media) | S3-compatible (AWS S3 / Cloudflare R2 / MinIO for local dev) |
| Background jobs / queue | Celery + Redis (transcription, embedding, notifications) |
| WhatsApp | **Meta WhatsApp Cloud API** (official) |
| LLM | **Gemini** now, behind a provider interface (swappable) |
| Embeddings | Gemini `text-embedding-004` (swappable behind same interface) |
| Realtime alerts to dashboard | WebSocket (FastAPI) + push (FCM later) |
| Email | SMTP / a provider (Resend/SendGrid) |
| Dashboard (later phase) | React (or plain server-rendered admin first) |

**Model-provider rule:** No file outside `app/llm/` may import Gemini directly. Everything
talks to the abstract `LLMProvider` / `EmbeddingProvider` interfaces. Swapping to OpenAI/Claude/
Llama later = adding one file + one env var.

---

## 2. Repository structure

```
app/
  main.py                 # FastAPI app, router registration, startup
  config.py               # Settings loaded from env (pydantic-settings)
  database.py             # engine, session, Base
  models.py               # SQLAlchemy models (all tables)
  schemas.py              # Pydantic request/response models

  whatsapp/
    webhook.py            # GET verify + POST receive endpoints
    client.py             # send text/media/template via Cloud API
    parser.py             # normalize inbound webhook -> internal Message

  llm/
    base.py               # LLMProvider + EmbeddingProvider abstract interfaces
    gemini.py             # Gemini implementation of both
    factory.py            # returns provider based on config
    tools.py              # tool/function schemas (search_properties, etc.)

  pipeline/
    orchestrator.py       # runs stages in order, returns a reply
    context.py            # PipelineContext dataclass passed between stages
    stages/
      ingestion.py
      media.py            # transcribe voice, OCR/extract images & PDFs
      language.py         # detect language/script
      memory.py           # load history + lead summary
      retrieval.py        # RAG + property search
      rules.py            # escalation & safety checks (pre-generation)
      generate.py         # call LLM (with tools) -> reply
      deliver.py          # send via WhatsApp, persist

  rag/
    ingest.py             # chunk + embed uploaded docs
    search.py             # vector similarity search (grounding)

  crm/
    properties.py         # CRUD + structured property search
    leads.py              # contact/lead management, lead scoring
    meetings.py           # booking
    media.py              # upload/attach media to properties

  notifications/
    escalation.py         # trigger dashboard + push + email
    email.py
    realtime.py           # websocket manager

  prompts/
    system_prompt.py      # the grounding system prompt (see §9)

alembic/                  # migrations
tests/
.env.example
requirements.txt
docker-compose.yml        # postgres+pgvector, redis, minio for local dev
README.md
```

---

## 3. Data model

Every table carries `tenant_id` (except `tenants`). Every query filters by `tenant_id`.
This is the multi-tenancy backbone — enforce it in a shared base query helper so it can't be forgotten.

**tenants** — one row per business.
`id, name, industry, config (JSONB: tone, languages, business rules), whatsapp_phone_number_id, created_at`

**users** — dashboard/admin users belonging to a tenant.
`id, tenant_id, email, password_hash, role (owner/agent), created_at`

**contacts** (leads) — one row per WhatsApp customer.
`id, tenant_id, wa_phone, name, preferred_language, status (new/engaged/qualified/needs_human/booked/lost), lead_score, budget_min, budget_max, location_pref, property_type_pref, summary (running text), created_at, last_active_at`

**conversations** — a thread with a contact.
`id, tenant_id, contact_id, status (ai_active/human_active/closed), ai_enabled (bool, default true), assigned_user_id (nullable), created_at`
> `ai_enabled` is the per-chat AI on/off switch the owner controls from the dashboard. When
> false, the AI never auto-replies to this conversation (the owner handles it manually).
> Escalations also set it false; re-enabling it from the dashboard sets it true.

**messages**
`id, tenant_id, conversation_id, direction (in/out), sender (customer/ai/human), type (text/image/audio/video/document), content (text), media_url, transcript (nullable), created_at`

**properties**
`id, tenant_id, title, description, city, locality, price, bedrooms, bathrooms, area_sqft, property_type (apartment/villa/plot/commercial), status (available/sold/hold), hero_image_url, attributes (JSONB), created_at`

**property_media** — many per property.
`id, tenant_id, property_id, kind (image/video/document), url, caption, is_hero (bool), created_at`

**documents** — uploaded knowledge (brochures, PDFs, text) for RAG.
`id, tenant_id, property_id (nullable = general knowledge), filename, source_type, storage_url, status (processing/ready/failed), created_at`

**doc_chunks** — embedded chunks for retrieval.
`id, tenant_id, document_id, property_id (nullable), chunk_text, embedding VECTOR(768), created_at`
> Index: `ivfflat` on `embedding`. Always filter by `tenant_id` (and `property_id` when scoped) before/along with vector search.

**meetings**
`id, tenant_id, contact_id, property_id (nullable), scheduled_at, status (requested/confirmed/completed/cancelled), notes, created_at`

**escalations**
`id, tenant_id, conversation_id, reason (discount/human_request/low_confidence/frustration/booking), status (open/handled), created_at, handled_by, handled_at`

---

## 4. The message pipeline

Inbound WhatsApp message → `orchestrator.run(context)` → runs stages in this exact order.
A `PipelineContext` object is passed through and mutated by each stage.

0. **AI-enabled gate** — after ingestion resolves the conversation, if `conversation.ai_enabled`
   is false (owner disabled AI for this chat, or an escalation is open), STOP the pipeline
   here: persist the inbound message so it shows in the dashboard, but generate NO AI reply.
   The owner replies manually. This is the per-chat "disable AI" switch.
1. **ingestion** — resolve tenant (from `phone_number_id`), find/create contact & conversation, persist inbound message.
2. **media** — if audio: transcribe → `transcript`. If image/PDF: extract text (vision/OCR). Result becomes usable text.
3. **language** — detect language + script; set `contact.preferred_language`; add a response-language directive.
4. **memory** — load last N messages + `contact.summary` (budget, location, prefs captured so far).
5. **retrieval** — two sources:
   - **RAG** (`rag/search.py`): semantic search over `doc_chunks` for descriptive knowledge, scoped to tenant (+ property if in context). Returns chunks **with a confidence/similarity score**.
   - **Property search** is *not* done here blindly — it's exposed to the model as a **tool** (§6) so the model calls it with extracted `{budget, location, type}`.
6. **rules** — escalation & safety checks BEFORE generation. If a trigger fires (see §7), short-circuit: set conversation to `human_active`, create escalation, fire notifications, send a holding message, and STOP (no AI answer).
7. **generate** — call the LLM with: system prompt (§9), conversation history, retrieved RAG context, and tool schemas. The model either answers **only from provided context** or calls a tool. Enforce: if RAG confidence is low and no tool applies, the model must say it will check and trigger escalation rather than guess.
8. **deliver** — send reply (text and/or media) via WhatsApp client; persist outbound message(s); update lead summary/score.

Each stage is a function `async def run(ctx: PipelineContext) -> PipelineContext`. Stages are independent and individually testable.

---

## 5. LLM provider abstraction (swappability)

`app/llm/base.py` defines:

```python
from abc import ABC, abstractmethod

class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, *, system: str, messages: list[dict],
                       tools: list[dict] | None = None) -> "LLMResponse": ...

class EmbeddingProvider(ABC):
    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
```

`LLMResponse` = `{ text: str | None, tool_calls: list[ToolCall], finish_reason: str }`.

`app/llm/gemini.py` implements both using the Gemini API. `app/llm/factory.py` reads
`LLM_PROVIDER` env var and returns the right instance. To add OpenAI/Claude later: create
`openai.py`, register it in the factory. Nothing else changes.

---

## 6. Property search as a tool (structured, not hallucinated)

Facts/inventory come from the **database via tools**, never from the model's imagination.

Tool schema `search_properties`:
```
name: search_properties
params: { city: str, budget_min?: number, budget_max?: number,
          bedrooms?: int, property_type?: str }
```
Handler runs a real SQL query on `properties` (tenant-scoped, status=available), returns
structured rows. The model then formats a reply and the deliver stage sends **one hero image
per property** (`hero_image_url`).

Tool `get_property_media`:
```
name: get_property_media
params: { property_id: str, kind?: "image"|"video" }
```
Returns media URLs from `property_media`; deliver stage sends them. This is what powers
"send me more photos/videos" — pulled live from the CRM, so owner updates appear instantly.

Tool `book_meeting`:
```
name: book_meeting
params: { property_id?: str, preferred_datetime: str, notes?: str }
```
Creates a `meetings` row (status=requested) → shows in CRM → fires a notification.

Tool `escalate_to_human`:
```
name: escalate_to_human
params: { reason: str }
```
The model can call this proactively; rules stage can also trigger it.

---

## 7. Escalation triggers & notifications

Trigger escalation when ANY of:
- Message matches discount/negotiation intent ("discount", "best price", "kam karo", "final price").
- Explicit human request ("talk to a human", "agent", "call me").
- The AI cannot answer an important question from the property data or uploaded context
  (RAG confidence below threshold AND no tool matched). It must escalate instead of guessing.
- Frustration/anger detected.
- A booking is confirmed (owner should know).

On trigger: set `conversation.status = human_active` and `conversation.ai_enabled = false`
(this disables AI **for that one chat only**, not for other conversations), insert an
`escalations` row, send the customer a professional holding message, e.g.:

> "Thank you for your question. I want to make sure you get an accurate answer, so I'm
> checking this with our senior team member now — please bear with us and we'll get back
> to you shortly."

Then fire three notifications via `notifications/`:
1. **Dashboard** — WebSocket event to the tenant's connected clients.
2. **Ringing/urgent push (call notification)** — high-priority alert (FCM in a later phase; log + websocket for now).
3. **Email** — to the tenant owner/agents, including the customer's question and the reason.

While `ai_enabled` is false the AI never auto-replies to that chat; the owner answers from
the inbox. The owner can **re-enable AI for that chat anytime** from the dashboard (sets
`ai_enabled = true`, `status = ai_active`) and the AI resumes handling it.

---

## 8. WhatsApp Cloud API integration notes (get these right)

- **Webhook verify (GET):** echo `hub.challenge` when `hub.verify_token` matches `WHATSAPP_VERIFY_TOKEN`.
- **Webhook receive (POST):** parse `entry[].changes[].value.messages[]`; resolve tenant via `metadata.phone_number_id`. Ignore status callbacks for now.
- **Sending:** POST to `https://graph.facebook.com/v20.0/{phone_number_id}/messages` with `Authorization: Bearer {WHATSAPP_TOKEN}`. Support `text`, `image`, `video`, `document` message types (link-based media using the S3/R2 URL).
- **24-hour window:** outside 24h since the customer's last message you may only send **pre-approved template** messages. Reminders/re-engagement must use templates. Build a `send_template()` path.
- **Idempotency:** dedupe on WhatsApp message `id` (webhooks can retry).
- Never use unofficial WhatsApp libraries — they get numbers banned.

---

## 9. The grounding system prompt (use verbatim as the base)

```
You are the AI assistant for {business_name}, a {industry} business. You talk to
customers on WhatsApp. Your goal is to help customers warmly and professionally and
to move genuine leads toward booking a visit or meeting.

LANGUAGE:
- Always reply in the SAME language and script the customer used in their latest message.
- If they wrote English, reply in English. If Hindi (Devanagari), reply in Hindi.
- If Hinglish (Hindi written in Latin script), reply in natural Hinglish.

GROUNDING — THIS IS YOUR MOST IMPORTANT RULE:
- You may ONLY state facts (prices, availability, features, locations, specs, policies)
  that appear in the CONTEXT provided to you or that a tool returns.
- You must NEVER invent, guess, estimate, or assume any property detail or price.
- If the customer asks something not covered by the context or tools, do NOT make
  something up. Say you'll check with the team, and call escalate_to_human.
- To find properties, ALWAYS call search_properties with the customer's criteria.
  Never recall properties from memory.

TOOLS:
- search_properties: find matching properties by city/budget/type.
- get_property_media: fetch more images/videos of a property on request.
- book_meeting: when the customer wants to visit or meet.
- escalate_to_human: for discounts/negotiation, explicit human requests, or anything
  you cannot answer from context.

ESCALATE (call escalate_to_human) when the customer:
- asks for a discount or wants to negotiate price,
- asks to speak to a person,
- expresses frustration,
- asks something you cannot ground in context.

STYLE: friendly, concise, professional, helpful. Ask one clarifying question at a time
(e.g., budget, preferred location) to qualify the lead. Never pushy. Never over-promise.
```

Interpolate `{business_name}` and `{industry}` per tenant. Retrieved RAG chunks and tool
results are injected as CONTEXT in the user turn, not baked into this prompt.

---

## 10. Multi-tenancy

- Single database, `tenant_id` on every row, every query filtered by it (enforce via a base repository/helper).
- Tenant resolved on inbound webhook via `phone_number_id`; on dashboard via the logged-in user's tenant.
- Per-tenant behavior (tone, allowed languages, business rules, industry) lives in `tenants.config` JSONB — so real estate vs. salon vs. clinic differ by config + data, not code.

---

## 11. Environment variables (`.env.example`)

```
APP_ENV=dev
DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/aiwa
REDIS_URL=redis://localhost:6379/0

LLM_PROVIDER=gemini
GEMINI_API_KEY=
GEMINI_MODEL=gemini-1.5-pro
GEMINI_EMBED_MODEL=text-embedding-004

WHATSAPP_TOKEN=
WHATSAPP_VERIFY_TOKEN=choose-a-secret
WHATSAPP_API_VERSION=v20.0

S3_ENDPOINT=
S3_BUCKET=
S3_ACCESS_KEY=
S3_SECRET_KEY=

SMTP_HOST=
SMTP_USER=
SMTP_PASS=
ALERT_EMAIL_TO=
RAG_MIN_SIMILARITY=0.72
```

---

## 12. Phased build roadmap (the coding agent executes these in order)

**Phase 0 — Foundation (runnable skeleton)**
- Scaffold repo per §2, `docker-compose.yml` (postgres+pgvector, redis, minio).
- FastAPI app boots; `/health` returns ok. Settings load from env. Alembic set up.
- ✅ Verify: `docker compose up`, hit `/health`.

**Phase 1 — WhatsApp echo loop**
- Implement webhook verify + receive + `client.send_text`.
- Reply to any inbound message with a fixed echo (no AI yet).
- ✅ Verify: send a WhatsApp message, receive the echo.

**Phase 2 — Data model + CRM core (API)**
- All tables + migrations. CRUD APIs for properties, property_media, contacts, meetings.
- Media upload to S3/MinIO; set hero image.
- ✅ Verify: create a property with images via API; list/query it.

**Phase 3 — LLM provider + grounded generation**
- `llm/base.py`, `llm/gemini.py`, `llm/factory.py`, system prompt.
- Orchestrator with stages: ingestion → language → memory → generate → deliver.
- No RAG yet; grounding rule active (model must not invent).
- ✅ Verify: real AI reply, correct language mirroring (EN/Hindi/Hinglish).

**Phase 4 — Property search tool**
- Implement `search_properties` + `get_property_media` tools + handlers.
- Budget/location → structured query → present with hero image → send more media on request.
- ✅ Verify: "budget 1cr in Delhi" returns matching properties + hero images.

**Phase 5 — RAG grounding**
- `rag/ingest.py` (chunk + embed on document upload, via Celery), `rag/search.py`.
- retrieval stage injects grounded context; low-confidence → escalate instead of guess.
- ✅ Verify: ask about a detail only in an uploaded brochure → correct grounded answer; ask something absent → escalates, does not invent.

**Phase 6 — Escalation + notifications**
- rules stage triggers; `escalate_to_human` tool; dashboard websocket + email + urgent alert.
- ✅ Verify: "can I get a discount?" → AI stops, human alerted (dashboard + email), holding message sent.

**Phase 7 — Meetings + booking**
- `book_meeting` tool + `meetings` CRM view + notification.
- ✅ Verify: booking a visit shows in CRM and notifies owner.

**Phase 8 — Media input (voice/image/PDF)**
- media stage: transcribe voice notes, extract text from images/PDFs.
- ✅ Verify: a voice note in Hinglish is understood and answered.

**Phase 9 — Admin dashboard**
- Auth, properties manager, leads, meetings, escalations, analytics.
- **Chat inbox:** list every conversation for the tenant; open any chat to read the full
  message history (customer + AI + human) in real time (WebSocket).
- **Per-chat AI toggle:** a switch on each conversation that flips `ai_enabled`
  (enable/disable AI for that specific chat). `PATCH /conversations/{id}` sets it. When off,
  the owner types replies directly from the inbox and the app sends them via WhatsApp as a
  `human` message. When on, the AI resumes handling that chat.
- ✅ Verify: disable AI on a chat → incoming messages stop getting AI replies and appear in
  the inbox; owner replies manually; re-enable → AI resumes.

**Phase 10 — Hardening**
- Multi-tenant isolation tests, rate limiting, retries/idempotency, logging/observability, template messages for out-of-window sends.

---

## 13. Definition of done per phase
A phase is done only when: it runs, its ✅ verify step passes, and it doesn't break earlier phases.
Write at least one test per new module. Never move on with a failing verify step.
