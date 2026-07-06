import os

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.auth import NotAuthenticated
from app.config import settings
from app.crm import conversations, documents, leads, media, meetings, properties, tenants
from app.dashboard import router as dashboard_router
from app.notifications import realtime
from app.whatsapp.webhook import router as whatsapp_router

app = FastAPI(title="WhatsApp AI Platform")


@app.exception_handler(NotAuthenticated)
async def _redirect_to_login(request: Request, exc: NotAuthenticated):
    return RedirectResponse("/login", status_code=303)


app.include_router(whatsapp_router)
app.include_router(tenants.router)
app.include_router(properties.router)
app.include_router(media.router)
app.include_router(leads.router)
app.include_router(conversations.router)
app.include_router(meetings.router)
app.include_router(documents.router)
app.include_router(realtime.router)  # /ws/alerts/{tenant_id} — dashboard escalation feed
app.include_router(dashboard_router)  # login + chat inbox (Phase 9, Part 1)

# Serve uploaded property media from local disk (see crm/media.py).
os.makedirs(settings.media_root, exist_ok=True)
app.mount("/media", StaticFiles(directory=settings.media_root), name="media")
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/health")
def health():
    return {"status": "ok"}


# Public privacy policy + data-deletion page (required by Meta to publish the app).
# ponytail: one inline HTML route — no template/dependency needed for a static legal page.
_PRIVACY_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Privacy Policy</title>
<style>body{max-width:760px;margin:40px auto;padding:0 20px;font:16px/1.6 system-ui,sans-serif;color:#111}
h1{margin-bottom:.2em}h2{margin-top:1.6em}.updated{color:#667781}code{background:#f0f2f5;padding:1px 5px;border-radius:4px}</style>
</head><body>
<h1>Privacy Policy</h1>
<p class="updated">Last updated: 6 July 2026</p>

<p>This WhatsApp assistant is operated by a real estate business (the &ldquo;Business&rdquo;)
to help you with property enquiries over WhatsApp. This policy explains what we collect,
why, who processes it, how long we keep it, and how to have it deleted.</p>

<h2>1. What we collect</h2>
<ul>
  <li>Your <strong>WhatsApp phone number</strong> and <strong>name</strong> (as shown on your WhatsApp profile).</li>
  <li>The <strong>messages</strong> you send to and receive from the assistant.</li>
  <li>Any <strong>voice notes, images, and PDF documents</strong> you send, including text transcribed from them.</li>
</ul>

<h2>2. Why we collect it</h2>
<p>Solely to answer your real-estate questions (availability, pricing, property details) and to
help you <strong>book property visits</strong> with the Business. We do not sell your data or use it for advertising.</p>

<h2>3. Who processes your data</h2>
<ul>
  <li><strong>Meta / WhatsApp</strong> delivers your messages to us through the WhatsApp Business Platform, under Meta&rsquo;s own privacy terms.</li>
  <li><strong>Google Gemini</strong> processes the content of your messages (and transcriptions of voice notes / documents) to generate the assistant&rsquo;s replies.</li>
</ul>
<p>These providers act only to deliver and generate responses for this service.</p>

<h2>4. How we store it and for how long</h2>
<p>Your messages, contact details, and uploaded media are stored in the Business&rsquo;s secured
database. We keep them for as long as needed to serve you and to follow up on your enquiry,
and no longer than <strong>24 months</strong> after your last activity, after which they are deleted &mdash;
unless you ask us to delete them sooner (see below).</p>

<h2>5. How to request deletion of your data</h2>
<p>You can have all of your data erased at any time. Choose either option:</p>
<ul>
  <li>Send the message <code>DELETE MY DATA</code> to the assistant on WhatsApp, or</li>
  <li>Email <a href="mailto:contact@example.com">contact@example.com</a> from any address, including
      the WhatsApp phone number you used.</li>
</ul>
<p>On receiving your request we will permanently delete your phone number, name, messages, and
uploaded media (voice notes, images, PDFs) from our database within <strong>30 days</strong> and confirm once done.</p>

<h2>6. Contact</h2>
<p>Questions or requests about this policy or your data:
<a href="mailto:contact@example.com">contact@example.com</a>.</p>
</body></html>"""


@app.get("/privacy", response_class=HTMLResponse)
def privacy():
    return _PRIVACY_HTML
