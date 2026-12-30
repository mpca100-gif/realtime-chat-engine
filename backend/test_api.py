"""
Tests for the Real-Time Chat backend.

Run from this backend folder:
    python -m pytest test_api.py -q

Important: we point APP_DB_PATH at a temporary file BEFORE
importing main, so tests use a fresh throwaway database and
never touch the real app.db.
"""

import os
import tempfile

# Must happen before `import main` — database.py reads this path.
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["APP_DB_PATH"] = _tmp_db.name

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402


def test_health():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "realtime-chat"}


def test_seeded_rooms_exist_with_message_counts():
    with TestClient(app) as client:
        response = client.get("/api/rooms")
    assert response.status_code == 200
    rooms = response.json()
    names = [room["name"] for room in rooms]
    assert "general" in names
    assert "engineering" in names
    for room in rooms:
        assert "message_count" in room
        assert isinstance(room["message_count"], int)


def test_create_room_and_duplicate_conflict():
    with TestClient(app) as client:
        created = client.post("/api/rooms", json={"name": "random"})
        assert created.status_code == 201
        room = created.json()
        assert room["name"] == "random"
        assert room["message_count"] == 0
        assert room["id"] > 0

        # Same name again -> 409 Conflict (names are unique).
        duplicate = client.post("/api/rooms", json={"name": "random"})
        assert duplicate.status_code == 409


def test_post_and_read_messages_oldest_first():
    with TestClient(app) as client:
        room = client.post("/api/rooms", json={"name": "history-room"}).json()
        room_id = room["id"]

        first = client.post(
            f"/api/rooms/{room_id}/messages",
            json={"sender": "Asha", "text": "first message"},
        )
        assert first.status_code == 201
        assert first.json()["text"] == "first message"
        assert first.json()["room_id"] == room_id

        second = client.post(
            f"/api/rooms/{room_id}/messages",
            json={"sender": "Ravi", "text": "second message"},
        )
        assert second.status_code == 201

        history = client.get(f"/api/rooms/{room_id}/messages")
        assert history.status_code == 200
        texts = [m["text"] for m in history.json()]
        assert texts == ["first message", "second message"]

        # Message count on the room list reflects the two posts.
        rooms = client.get("/api/rooms").json()
        this_room = next(r for r in rooms if r["id"] == room_id)
        assert this_room["message_count"] == 2


def test_missing_room_returns_404():
    with TestClient(app) as client:
        assert client.get("/api/rooms/999999/messages").status_code == 404
        response = client.post(
            "/api/rooms/999999/messages",
            json={"sender": "Asha", "text": "hello?"},
        )
        assert response.status_code == 404


def test_websocket_history_message_typing_and_join():
    with TestClient(app) as client:
        room = client.post("/api/rooms", json={"name": "ws-room"}).json()
        room_id = room["id"]
        # One REST message first, so history has something in it.
        client.post(
            f"/api/rooms/{room_id}/messages",
            json={"sender": "Asha", "text": "before websocket"},
        )

        with client.websocket_connect(f"/ws/{room_id}") as ws:
            # On connect the server sends the last 20 messages.
            history_event = ws.receive_json()
            assert history_event["type"] == "history"
            assert [m["text"] for m in history_event["messages"]] == [
                "before websocket"
            ]

            # Join (presence) event is broadcast back to the room.
            ws.send_json({"type": "join", "sender": "Siddharth"})
            join_event = ws.receive_json()
            assert join_event == {"type": "join", "sender": "Siddharth"}

            # Typing event is broadcast, not persisted.
            ws.send_json({"type": "typing", "sender": "Siddharth"})
            typing_event = ws.receive_json()
            assert typing_event == {"type": "typing", "sender": "Siddharth"}

            # Chat message is persisted and broadcast with its id.
            ws.send_json(
                {"type": "message", "sender": "Siddharth", "text": "hello live"}
            )
            message_event = ws.receive_json()
            assert message_event["type"] == "message"
            assert message_event["sender"] == "Siddharth"
            assert message_event["text"] == "hello live"
            assert message_event["room_id"] == room_id
            assert message_event["id"] > 0

        # The WebSocket message was saved; typing/join were not.
        history = client.get(f"/api/rooms/{room_id}/messages").json()
        assert [m["text"] for m in history] == [
            "before websocket",
            "hello live",
        ]


def test_websocket_broadcasts_to_other_clients_and_rest_posts():
    with TestClient(app) as client:
        room = client.post("/api/rooms", json={"name": "broadcast-room"}).json()
        room_id = room["id"]

        with client.websocket_connect(f"/ws/{room_id}") as ws_a, \
                client.websocket_connect(f"/ws/{room_id}") as ws_b:
            # Drain the history event each client gets on connect.
            assert ws_a.receive_json()["type"] == "history"
            assert ws_b.receive_json()["type"] == "history"

            # A message from A reaches B (and A itself).
            ws_a.send_json(
                {"type": "message", "sender": "Asha", "text": "hi from A"}
            )
            assert ws_a.receive_json()["text"] == "hi from A"
            event_b = ws_b.receive_json()
            assert event_b["type"] == "message"
            assert event_b["text"] == "hi from A"

            # A REST post is also pushed to connected WebSocket clients.
            client.post(
                f"/api/rooms/{room_id}/messages",
                json={"sender": "Ravi", "text": "posted via REST"},
            )
            assert ws_a.receive_json()["text"] == "posted via REST"
            assert ws_b.receive_json()["text"] == "posted via REST"
