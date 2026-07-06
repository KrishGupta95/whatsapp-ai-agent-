"""Admin dashboard (Phase 9, Part 1): login + chat inbox, server-rendered with Jinja2.

Every page except /login is gated by get_current_user; all queries are scoped to the logged-in
owner's tenant. Live updates: the browser polls the open thread and listens on the existing
/ws/alerts feed for the escalation banner (see templates/base.html).
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import crud
from app.auth import clear_session, get_current_user, set_session, verify_password
from app.crm.documents import _store_doc
from app.crm.media import _make_hero, _store_file
from app.database import get_db
from app.models import Contact, Conversation, Document, Message, Property, PropertyMedia, User
from app.rag import ingest
from app.whatsapp.client import send_text

log = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def rupees(price) -> str:
    """Indian price formatting: crores/lakhs. 50000000 -> '₹5 Cr', 4000000 -> '₹40 L'."""
    if price is None:
        return "Price on request"
    p = float(price)
    if p >= 1e7:
        return f"₹{p / 1e7:.2f}".rstrip("0").rstrip(".") + " Cr"
    if p >= 1e5:
        return f"₹{p / 1e5:.2f}".rstrip("0").rstrip(".") + " L"
    return f"₹{p:,.0f}"


templates.env.filters["rupees"] = rupees


def _num(s):
    """Parse an optional numeric form field; blank/garbage -> None (form inputs are type=number)."""
    s = (s or "").strip()
    try:
        return float(s) if s else None
    except ValueError:
        return None

# (key, label, url). Non-Chats pages are placeholders under /p/ so they don't shadow the
# CRM JSON routers that already own /properties, /leads, /meetings.
NAV = [("chats", "Chats", "/chats"), ("properties", "Properties", "/p/properties"),
       ("leads", "Leads", "/p/leads"), ("meetings", "Meetings", "/p/meetings"),
       ("escalations", "Escalations", "/p/escalations")]


def _page(request: Request, user: User, name: str, active: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(
        request, name, {"user": user, "tenant_id": str(user.tenant_id),
                        "nav": NAV, "active": active, **ctx})


def _inbox(db: Session, tenant_id: UUID) -> list[dict]:
    """Conversations for the tenant with their contact + last message, newest activity first.
    ponytail: one small query per conversation for the last message — fine for an inbox;
    swap for a window-function join if a tenant ever has thousands of open chats."""
    convs = db.scalars(select(Conversation).where(Conversation.tenant_id == tenant_id)).all()
    rows = []
    for c in convs:
        last = db.scalar(select(Message).where(Message.conversation_id == c.id)
                         .order_by(Message.created_at.desc()))
        rows.append({"conv": c, "contact": db.get(Contact, c.contact_id), "last": last})
    rows.sort(key=lambda r: (r["last"].created_at if r["last"] else r["conv"].created_at), reverse=True)
    return rows


def _thread(db: Session, tenant_id: UUID, conversation_id: UUID):
    conv = crud.get_or_404(db, Conversation, tenant_id, conversation_id)
    contact = db.get(Contact, conv.contact_id)
    msgs = db.scalars(select(Message).where(Message.conversation_id == conv.id)
                      .order_by(Message.created_at.asc())).all()
    return conv, contact, msgs


# --- auth ---
@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...),
          db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(request, "login.html",
                                          {"error": "Invalid email or password."})
    resp = RedirectResponse("/chats", status_code=303)
    set_session(resp, user)
    return resp


@router.post("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    clear_session(resp)
    return resp


@router.get("/")
def home(user: User = Depends(get_current_user)):
    return RedirectResponse("/chats", status_code=303)


# --- chats ---
@router.get("/chats", response_class=HTMLResponse)
def chats(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _page(request, user, "chats.html", "chats",
                 inbox=_inbox(db, user.tenant_id), conv=None, contact=None, messages=[])


@router.get("/chats/{conversation_id}", response_class=HTMLResponse)
def chat_view(conversation_id: UUID, request: Request, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    conv, contact, messages = _thread(db, user.tenant_id, conversation_id)
    return _page(request, user, "chats.html", "chats",
                 inbox=_inbox(db, user.tenant_id), conv=conv, contact=contact, messages=messages)


@router.get("/chats/{conversation_id}/thread", response_class=HTMLResponse)
def chat_thread(conversation_id: UUID, request: Request, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    conv, contact, messages = _thread(db, user.tenant_id, conversation_id)
    return templates.TemplateResponse(request, "_thread.html",
                                      {"conv": conv, "messages": messages})


@router.post("/chats/{conversation_id}/toggle-ai")
def toggle_ai(conversation_id: UUID, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    conv = crud.get_or_404(db, Conversation, user.tenant_id, conversation_id)
    conv.ai_enabled = not conv.ai_enabled
    conv.status = "ai_active" if conv.ai_enabled else "human_active"
    crud.save(db, conv)
    return RedirectResponse(f"/chats/{conversation_id}", status_code=303)


@router.post("/chats/{conversation_id}/reply")
async def reply(conversation_id: UUID, body: str = Form(...), db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    conv = crud.get_or_404(db, Conversation, user.tenant_id, conversation_id)
    contact = db.get(Contact, conv.contact_id)
    crud.save(db, Message(tenant_id=user.tenant_id, conversation_id=conv.id, direction="out",
                          sender="human", type="text", content=body))
    try:  # reply is already saved+shown; a WhatsApp delivery failure must not 500 the owner
        await send_text(contact.wa_phone, body)
    except Exception:
        log.exception("WhatsApp delivery failed for conversation %s", conversation_id)
    return RedirectResponse(f"/chats/{conversation_id}", status_code=303)


# --- properties ---
def _prop_ctx(db: Session, tenant_id: UUID, prop: Property | None) -> dict:
    """Media + documents for a property's detail/edit page (hero-first images, then videos)."""
    if prop is None:
        return {"prop": None, "images": [], "videos": [], "documents": []}
    media = crud.list_scoped(db, PropertyMedia, tenant_id, property_id=prop.id)
    media.sort(key=lambda m: (not m.is_hero, m.created_at))
    return {
        "prop": prop,
        "images": [m for m in media if m.kind == "image"],
        "videos": [m for m in media if m.kind == "video"],
        "documents": crud.list_scoped(db, Document, tenant_id, property_id=prop.id),
    }


@router.get("/p/properties", response_class=HTMLResponse)
def properties(request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    props = crud.list_scoped(db, Property, user.tenant_id)
    return _page(request, user, "properties.html", "properties", props=props)


@router.get("/p/properties/new", response_class=HTMLResponse)
def property_new(request: Request, user: User = Depends(get_current_user)):
    return _page(request, user, "property_form.html", "properties",
                 prop=None, images=[], videos=[], documents=[])


_VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v", ".avi", ".mkv")


async def _store_uploads(db: Session, tenant_id: UUID, prop: Property,
                         files: list[UploadFile]) -> None:
    """Route each uploaded file by type: images/videos → property_media, PDFs → documents +
    RAG ingestion. Skips empty parts (an unselected file input still posts a blank part)."""
    for f in files:
        name = (f.filename or "").lower()
        if not name:
            continue
        ctype = f.content_type or ""
        if name.endswith(".pdf") or ctype == "application/pdf":
            data = await f.read()
            doc = Document(tenant_id=tenant_id, property_id=prop.id, filename=f.filename,
                           source_type="pdf",
                           storage_url=_store_doc(tenant_id, f.filename, data), status="processing")
            db.add(doc)
            db.flush()
            await ingest.ingest_document(db, doc, data)  # sets status ready/failed
        else:
            kind = "video" if ctype.startswith("video/") or name.endswith(_VIDEO_EXT) else "image"
            crud.save(db, PropertyMedia(tenant_id=tenant_id, property_id=prop.id, kind=kind,
                                        url=_store_file(tenant_id, f)))


@router.post("/p/properties")
async def property_create(title: str = Form(...), city: str = Form(...),
                          property_type: str = Form(...), status: str = Form("available"),
                          locality: str = Form(""), description: str = Form(""),
                          price: str = Form(""), bedrooms: str = Form(""),
                          bathrooms: str = Form(""), area_sqft: str = Form(""),
                          files: list[UploadFile] = File([]),
                          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    beds, baths = _num(bedrooms), _num(bathrooms)
    prop = crud.save(db, Property(
        tenant_id=user.tenant_id, title=title, city=city, property_type=property_type,
        status=status, locality=locality or None, description=description or None,
        price=_num(price), area_sqft=_num(area_sqft),
        bedrooms=int(beds) if beds is not None else None,
        bathrooms=int(baths) if baths is not None else None))
    await _store_uploads(db, user.tenant_id, prop, files)
    return RedirectResponse(f"/p/properties/{prop.id}", status_code=303)


@router.get("/p/properties/{property_id}", response_class=HTMLResponse)
def property_detail(property_id: UUID, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    prop = crud.get_or_404(db, Property, user.tenant_id, property_id)
    return _page(request, user, "property_form.html", "properties",
                 **_prop_ctx(db, user.tenant_id, prop))


@router.post("/p/properties/{property_id}")
def property_update(property_id: UUID, title: str = Form(...), city: str = Form(...),
                    property_type: str = Form(...), status: str = Form("available"),
                    locality: str = Form(""), description: str = Form(""),
                    price: str = Form(""), bedrooms: str = Form(""),
                    bathrooms: str = Form(""), area_sqft: str = Form(""),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    prop = crud.get_or_404(db, Property, user.tenant_id, property_id)
    beds, baths = _num(bedrooms), _num(bathrooms)
    crud.apply_update(prop, {
        "title": title, "city": city, "property_type": property_type, "status": status,
        "locality": locality or None, "description": description or None,
        "price": _num(price), "area_sqft": _num(area_sqft),
        "bedrooms": int(beds) if beds is not None else None,
        "bathrooms": int(baths) if baths is not None else None})
    crud.save(db, prop)
    return RedirectResponse(f"/p/properties/{property_id}", status_code=303)


@router.post("/p/properties/{property_id}/status")
def property_status(property_id: UUID, status: str = Form(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    prop = crud.get_or_404(db, Property, user.tenant_id, property_id)
    prop.status = status
    crud.save(db, prop)
    return RedirectResponse(f"/p/properties/{property_id}", status_code=303)


@router.post("/p/properties/{property_id}/delete")
def property_delete(property_id: UUID, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    crud.remove(db, crud.get_or_404(db, Property, user.tenant_id, property_id))
    return RedirectResponse("/p/properties", status_code=303)


@router.post("/p/properties/{property_id}/media")
def property_media_upload(property_id: UUID, file: UploadFile = File(...),
                          kind: str = Form("image"), hero: str = Form(""),
                          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    prop = crud.get_or_404(db, Property, user.tenant_id, property_id)
    media = PropertyMedia(tenant_id=user.tenant_id, property_id=prop.id, kind=kind,
                          url=_store_file(user.tenant_id, file))
    db.add(media)
    db.flush()
    if hero and kind == "image":
        _make_hero(db, prop, media)
    crud.save(db, media)
    return RedirectResponse(f"/p/properties/{property_id}", status_code=303)


@router.post("/p/properties/{property_id}/files")
async def property_files_upload(property_id: UUID, files: list[UploadFile] = File(...),
                                db: Session = Depends(get_db),
                                user: User = Depends(get_current_user)):
    """Batch upload: mixed images/videos/PDFs in one request (see _store_uploads)."""
    prop = crud.get_or_404(db, Property, user.tenant_id, property_id)
    await _store_uploads(db, user.tenant_id, prop, files)
    return RedirectResponse(f"/p/properties/{property_id}", status_code=303)


@router.post("/p/media/{media_id}/hero")
def property_media_hero(media_id: UUID, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    media = crud.get_or_404(db, PropertyMedia, user.tenant_id, media_id)
    prop = crud.get_or_404(db, Property, user.tenant_id, media.property_id)
    _make_hero(db, prop, media)
    crud.save(db, media)
    return RedirectResponse(f"/p/properties/{media.property_id}", status_code=303)


@router.post("/p/media/{media_id}/delete")
def property_media_delete(media_id: UUID, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    media = crud.get_or_404(db, PropertyMedia, user.tenant_id, media_id)
    pid = media.property_id
    if media.is_hero:
        prop = db.get(Property, pid)
        if prop is not None:
            prop.hero_image_url = None
    crud.remove(db, media)
    return RedirectResponse(f"/p/properties/{pid}", status_code=303)


@router.post("/p/properties/{property_id}/document")
async def property_document_upload(property_id: UUID, file: UploadFile = File(...),
                                   db: Session = Depends(get_db),
                                   user: User = Depends(get_current_user)):
    """Brochure/PDF upload → feeds the existing RAG ingestion so the AI can use it."""
    prop = crud.get_or_404(db, Property, user.tenant_id, property_id)
    data = await file.read()
    filename = file.filename or "brochure.pdf"
    doc = Document(tenant_id=user.tenant_id, property_id=prop.id, filename=filename,
                   source_type="pdf" if filename.lower().endswith(".pdf") else "text",
                   storage_url=_store_doc(user.tenant_id, filename, data), status="processing")
    db.add(doc)
    db.flush()
    await ingest.ingest_document(db, doc, data)  # sets status ready/failed
    return RedirectResponse(f"/p/properties/{property_id}", status_code=303)


# --- placeholders (built in later Part(s)) ---
@router.get("/p/{page}", response_class=HTMLResponse)
def placeholder(page: str, request: Request, user: User = Depends(get_current_user)):
    label = next((lbl for key, lbl, _ in NAV if key == page), None)
    if label is None:
        return RedirectResponse("/chats", status_code=303)
    return _page(request, user, "placeholder.html", page, title=label)
