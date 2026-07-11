import json

from fastapi import WebSocket, WebSocketDisconnect

from gonefleek.schemas import MarketEvent
from gonefleek.services.event_bus import event_bus


def _serialize_event(event: MarketEvent) -> str:
    return json.dumps(event.model_dump(mode="json"), default=str)


async def handle_global_feed(websocket: WebSocket) -> None:
    await websocket.accept()

    async def on_event(event: MarketEvent) -> None:
        await websocket.send_text(_serialize_event(event))

    await event_bus.subscribe_global(on_event)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await event_bus.unsubscribe_global(on_event)


async def handle_lot_feed(websocket: WebSocket, lot_id: int) -> None:
    await websocket.accept()

    async def on_event(event: MarketEvent) -> None:
        if event.lot_id == lot_id:
            await websocket.send_text(_serialize_event(event))

    await event_bus.subscribe_lot(lot_id, on_event)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await event_bus.unsubscribe_lot(lot_id, on_event)
