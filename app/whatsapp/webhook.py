from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.pipeline import orchestrator
from app.pipeline.context import PipelineContext
from app.whatsapp.parser import parse_inbound

router = APIRouter(prefix="/webhook", tags=["whatsapp"])


@router.get("")
async def verify(request: Request):
    p = request.query_params
    if (
        p.get("hub.mode") == "subscribe"
        and p.get("hub.verify_token") == settings.whatsapp_verify_token
    ):
        return Response(content=p.get("hub.challenge", ""), media_type="text/plain")
    return Response(status_code=403)


@router.post("")
async def receive(request: Request, db: Session = Depends(get_db)):
    payload = await request.json()
    for m in parse_inbound(payload):
        ctx = PipelineContext(
            phone_number_id=m["phone_number_id"],
            wa_from=m["from"],
            wa_message_id=m["id"],
            text=m.get("text", ""),
            msg_type=m.get("type", "text"),
            media_id=m.get("media_id"),
            mime_type=m.get("mime_type"),
        )
        await orchestrator.run(ctx, db)
    return {"status": "received"}
