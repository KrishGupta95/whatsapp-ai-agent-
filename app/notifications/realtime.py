"""WebSocket fan-out so the (future) dashboard can ring on escalations (spec §7).

A tenant's dashboard connects to /ws/alerts/{tenant_id}; escalate() broadcasts an event to
every connected client for that tenant. FCM push is a later phase.
"""

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

log = logging.getLogger(__name__)


class WSManager:
    def __init__(self) -> None:
        self._clients: dict[str, set[WebSocket]] = {}

    async def connect(self, tenant_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.setdefault(tenant_id, set()).add(ws)

    def disconnect(self, tenant_id: str, ws: WebSocket) -> None:
        self._clients.get(tenant_id, set()).discard(ws)

    async def broadcast(self, tenant_id: str, event: dict) -> None:
        clients = list(self._clients.get(tenant_id, ()))
        for ws in clients:
            try:
                await ws.send_json(event)
            except Exception:  # noqa: BLE001 — drop dead sockets, keep going
                self.disconnect(tenant_id, ws)
        log.info("[WS broadcast] tenant=%s clients=%d event=%s", tenant_id, len(clients), event)


manager = WSManager()
router = APIRouter()


@router.websocket("/ws/alerts/{tenant_id}")
async def alerts_ws(ws: WebSocket, tenant_id: str) -> None:
    await manager.connect(tenant_id, ws)
    try:
        while True:
            await ws.receive_text()  # we only push; reads just keep the socket alive
    except WebSocketDisconnect:
        manager.disconnect(tenant_id, ws)
