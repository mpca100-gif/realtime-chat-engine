"""
Real-Time Chat backend — a real FastAPI application.

What this app does
------------------
- REST endpoints to create rooms, list rooms, read message
  history, and post a message over HTTP.
- A WebSocket endpoint per room for live chat. Clients in the
  same room see each other's messages, typing events, and join
  (presence) events in real time.
- Messages are saved in SQLite (see database.py), so history
  survives a server restart.

Run it with:
    uvicorn main:app --reload --port 8004

Then open http://127.0.0.1:8004/docs for interactive API docs.
"""

import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import database


# ---------------------------------------------------------------------------
# Pydantic models (request / response shapes for the REST API)
# ---------------------------------------------------------------------------

class RoomCreate(BaseModel):
    """Body for POST /api/rooms."""

    name: str = Field(..., min_length=1, examples=["general"])


class RoomOut(BaseModel):
    """A chat room returned by the API."""

    id: int
    name: str
    created_at: str
    message_count: int = 0


class MessageCreate(BaseModel):
    """Body for POST /api/rooms/{id}/messages."""

    sender: str = Field(..., min_length=1, examples=["Siddharth"])
    text: str = Field(..., min_length=1, examples=["Hello everyone!"])


class MessageOut(BaseModel):
    """A stored chat message returned by the API."""

    id: int
    room_id: int
    sender: str
    text: str
    created_at: str


# ---------------------------------------------------------------------------
# WebSocket connection manager
# ---------------------------------------------------------------------------

class ConnectionManager:
    """Keep track of live WebSocket connections, grouped by room.

    ``rooms`` maps a room id to the list of WebSockets currently
    connected to that room. ``broadcast`` sends one JSON event to
    every client in a room. Dead connections (for example a closed
    browser tab) are removed quietly so one bad client cannot
    break the broadcast for everyone else.
    """

    def __init__(self) -> None:
        self.rooms: dict[int, list[WebSocket]] = {}

    async def connect(self, room_id: int, websocket: WebSocket) -> None:
        """Accept a new WebSocket and remember it under its room."""
        await websocket.accept()
        self.rooms.setdefault(room_id, []).append(websocket)

    def disconnect(self, room_id: int, websocket: WebSocket) -> None:
        """Forget a WebSocket. Safe to call even if already removed."""
        connections = self.rooms.get(room_id, [])
        if websocket in connections:
            connections.remove(websocket)
        if not connections:
            self.rooms.pop(room_id, None)

    async def broadcast(self, room_id: int, event: dict) -> None:
        """Send a JSON event to every client connected to a room."""
        dead: list[WebSocket] = []
        for websocket in list(self.rooms.get(room_id, [])):
            try:
                await websocket.send_json(event)
            except Exception:
                # Client is gone; mark it for removal and continue.
                dead.append(websocket)
        for websocket in dead:
            self.disconnect(room_id, websocket)

    def connection_count(self, room_id: int) -> int:
        """How many clients are currently connected to a room."""
        return len(self.rooms.get(room_id, []))


# One shared manager for the whole app.
manager = ConnectionManager()


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run once on startup: create tables and seed sample rooms."""
    database.init_db()
    yield


app = FastAPI(
    title="Real-Time Chat API",
    description="Rooms, message history, and live chat over WebSockets.",
    version="1.0.0",
    lifespan=lifespan,
)

# Allow any frontend origin to call this API (demo-friendly CORS).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# REST endpoints
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    """Simple health check: is the service up?"""
    return {"status": "ok", "service": "realtime-chat"}


@app.post("/api/rooms", response_model=RoomOut, status_code=201)
def create_room(payload: RoomCreate):
    """Create a new chat room. Room names must be unique."""
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Room name must not be empty")
    try:
        return database.create_room(name)
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409, detail=f"Room '{name}' already exists"
        )


@app.get("/api/rooms", response_model=list[RoomOut])
def list_rooms():
    """List all rooms, each with its total message count."""
    return database.list_rooms()


@app.get("/api/rooms/{room_id}/messages", response_model=list[MessageOut])
def get_messages(room_id: int):
    """Return the full message history of a room, oldest first."""
    if database.get_room(room_id) is None:
        raise HTTPException(status_code=404, detail="Room not found")
    return database.list_messages(room_id)


@app.post(
    "/api/rooms/{room_id}/messages",
    response_model=MessageOut,
    status_code=201,
)
async def post_message(room_id: int, payload: MessageCreate):
    """Store a message via REST and push it to live WebSocket clients.

    This lets a normal HTTP client post into a room and still have
    everyone watching over WebSocket see the message instantly.
    """
    if database.get_room(room_id) is None:
        raise HTTPException(status_code=404, detail="Room not found")
    message = database.create_message(room_id, payload.sender, payload.text)
    # Broadcast the same event shape the WebSocket path uses.
    await manager.broadcast(room_id, {"type": "message", **message})
    return message


# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------

@app.websocket("/ws/{room_id}")
async def websocket_room(websocket: WebSocket, room_id: int):
    """Live chat for one room.

    Protocol (all messages are JSON):

    Server -> client, right after connect:
        {"type": "history", "messages": [...last 20 messages...]}

    Client -> server:
        {"type": "message", "sender": "Siddharth", "text": "Hi!"}
            Saved to SQLite, then broadcast to the whole room as
            {"type": "message", "id": ..., "room_id": ...,
             "sender": ..., "text": ..., "created_at": ...}
        {"type": "typing", "sender": "Siddharth"}
            Broadcast as-is to the room. Not saved.
        {"type": "join", "sender": "Siddharth"}
            Broadcast as a presence event to the room. Not saved.

    If the room does not exist, the socket is closed with code 4404.
    """
    if database.get_room(room_id) is None:
        # Accept first so the client gets a clean close code.
        await websocket.accept()
        await websocket.close(code=4404)
        return

    await manager.connect(room_id, websocket)
    try:
        # Send recent history so a new client can catch up.
        history = database.list_messages(room_id, limit=20)
        await websocket.send_json({"type": "history", "messages": history})

        while True:
            data = await websocket.receive_json()
            event_type = data.get("type")
            sender = data.get("sender", "anonymous")

            if event_type == "message":
                text = (data.get("text") or "").strip()
                if not text:
                    continue  # Ignore empty messages.
                # Persist first, then broadcast the stored message
                # (with its real id and timestamp) to everyone.
                message = database.create_message(room_id, sender, text)
                await manager.broadcast(
                    room_id, {"type": "message", **message}
                )
            elif event_type == "typing":
                # Typing is a live-only signal; never stored.
                await manager.broadcast(
                    room_id, {"type": "typing", "sender": sender}
                )
            elif event_type == "join":
                # Presence event so others see who arrived.
                await manager.broadcast(
                    room_id, {"type": "join", "sender": sender}
                )
            # Unknown event types are ignored on purpose.
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(room_id, websocket)
