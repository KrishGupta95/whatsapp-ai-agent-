import logging

import httpx

from app.config import settings

log = logging.getLogger(__name__)


async def _post(payload: dict) -> None:
    if not settings.whatsapp_token:  # not connected yet (e.g. local dashboard) -> log, don't crash
        log.warning("[WhatsApp not sent — token unconfigured] %s", payload)
        return
    url = (
        f"https://graph.facebook.com/{settings.whatsapp_api_version}"
        f"/{settings.whatsapp_phone_number_id}/messages"
    )
    headers = {"Authorization": f"Bearer {settings.whatsapp_token}"}
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(url, json={"messaging_product": "whatsapp", **payload}, headers=headers)
        r.raise_for_status()


async def download_media(media_id: str) -> bytes:
    """WhatsApp media id -> resolve its temporary URL -> download the bytes (spec §8).
    Tests stub this since WhatsApp isn't connected yet."""
    headers = {"Authorization": f"Bearer {settings.whatsapp_token}"}
    base = f"https://graph.facebook.com/{settings.whatsapp_api_version}"
    async with httpx.AsyncClient(timeout=30) as client:
        meta = await client.get(f"{base}/{media_id}", headers=headers)
        meta.raise_for_status()
        r = await client.get(meta.json()["url"], headers=headers)
        r.raise_for_status()
        return r.content


async def send_text(to: str, body: str) -> None:
    await _post({"to": to, "type": "text", "text": {"body": body}})


async def send_media(to: str, kind: str, url: str, caption: str | None = None) -> None:
    """Send link-based media (spec §8). kind is image/video/document."""
    obj = {"link": url}
    if caption:
        obj["caption"] = caption
    await _post({"to": to, "type": kind, kind: obj})
