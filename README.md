# realtime-chat-engine

**Real-Time Chat & Presence Engine** — room-based messaging over WebSockets with online presence, typing indicators and read receipts.

## Features
- **Rooms** with join/leave and room-scoped message broadcast
- Real-time **messages** over WebSocket (Socket.io)
- **Presence**: online/offline user tracking per room
- **Typing indicators** (`typing` / `stop_typing` events)
- **Read receipts** per message
- Redis-backed presence/session state and pub/sub for horizontal scaling

## Tech Stack
- **Node.js + Express** — HTTP API + server (`server.js`)
- **Socket.io** — WebSocket real-time layer
- **Redis** — presence store and Socket.io adapter/pub-sub
- **React** — chat frontend

## API Endpoints & Socket Events
| Type | Name | Description |
|---|---|---|
| GET | `/health` | Health check |
| GET | `/api/rooms` | List rooms with member counts |
| GET | `/api/rooms/{room}/messages` | Message history for a room |
| Socket | `join_room` | Join a room (payload: room, username) |
| Socket | `send_message` | Send a message to a room |
| Socket | `typing` / `stop_typing` | Typing indicator |
| Socket | `mark_read` | Read receipt for a message |
| Socket | `presence` | Server broadcast of online users |

## Run Instructions
```bash
npm install express socket.io
node server.js
# Server on http://localhost:5000
```
For scaling, run Redis and attach the Socket.io Redis adapter; configure `REDIS_URL` via environment variable.

## Notes
`server.js` is a small runnable Express + Socket.io version with in-memory rooms/messages/presence. No passwords or personal data are included.

## Wired Frontend + Real Backend

The `index.html` frontend (vanilla JS) is wired to the real FastAPI backend in `backend/` (SQLite storage, WebSocket live chat with typing indicator). When the backend is reachable the UI shows a **LIVE BACKEND** badge; otherwise it falls back to simulated/demo data.

### Tech Stack (wired version)
- FastAPI + Uvicorn (Python) backend in `backend/` with WebSocket support
- SQLite database (`backend/database.py`)
- Vanilla JS frontend (`index.html`)
- Tests: `backend/test_api.py`

### Run Instructions
```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --port 8004
```
Then open `index.html` in your browser. The **LIVE BACKEND** badge confirms the frontend is talking to the backend on port 8004.

### Main Endpoints
- Rooms/messages REST API (`/api/rooms`, room message history)
- WebSocket live chat endpoint with typing indicator and presence
