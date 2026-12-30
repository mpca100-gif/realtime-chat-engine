"""
Database layer for the Real-Time Chat backend.

We use only the Python standard library module ``sqlite3`` here.
No extra database package is needed, which keeps the demo simple.

The database file path comes from the environment variable
``APP_DB_PATH``. If that variable is not set, we use ``app.db``
in this backend folder. Tests set ``APP_DB_PATH`` to a temporary
file so they never touch the real demo database.

Tables
------
rooms:
    id         - integer primary key
    name       - unique room name, for example "general"
    created_at - ISO timestamp string

messages:
    id         - integer primary key
    room_id    - which room the message belongs to
    sender     - display name of the person who sent it
    text       - the message text
    created_at - ISO timestamp string
"""

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# Default database file: app.db next to this file.
_DEFAULT_DB_PATH = Path(__file__).resolve().parent / "app.db"


def get_db_path() -> str:
    """Return the database path (env var wins, else the default)."""
    return os.environ.get("APP_DB_PATH", str(_DEFAULT_DB_PATH))


def _now() -> str:
    """Return the current UTC time as an ISO string."""
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    """Open a new SQLite connection.

    A fresh connection per call is simple and safe for this demo.
    ``row_factory`` lets us read rows like dictionaries.
    """
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create tables if needed and seed sample rooms.

    This runs on app startup. It is safe to run many times:
    tables are created only if missing, and sample rooms are
    inserted only when the rooms table is empty.
    """
    conn = _connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL REFERENCES rooms(id),
                sender TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        # Seed two sample rooms only on a fresh database.
        count = conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        if count == 0:
            for name in ("general", "engineering"):
                conn.execute(
                    "INSERT INTO rooms (name, created_at) VALUES (?, ?)",
                    (name, _now()),
                )
        conn.commit()
    finally:
        conn.close()


def _room_to_dict(row: sqlite3.Row, message_count: int | None = None) -> dict:
    """Convert a room row to a plain dictionary for JSON output."""
    room = {
        "id": row["id"],
        "name": row["name"],
        "created_at": row["created_at"],
    }
    if message_count is not None:
        room["message_count"] = message_count
    return room


def _message_to_dict(row: sqlite3.Row) -> dict:
    """Convert a message row to a plain dictionary for JSON output."""
    return {
        "id": row["id"],
        "room_id": row["room_id"],
        "sender": row["sender"],
        "text": row["text"],
        "created_at": row["created_at"],
    }


def create_room(name: str) -> dict:
    """Create a new room and return it.

    Raises sqlite3.IntegrityError if the name already exists,
    because room names are unique.
    """
    conn = _connect()
    try:
        cursor = conn.execute(
            "INSERT INTO rooms (name, created_at) VALUES (?, ?)",
            (name, _now()),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM rooms WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _room_to_dict(row, message_count=0)
    finally:
        conn.close()


def list_rooms() -> list[dict]:
    """Return all rooms, oldest first, each with its message count."""
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT r.*, COUNT(m.id) AS message_count
            FROM rooms r
            LEFT JOIN messages m ON m.room_id = r.id
            GROUP BY r.id
            ORDER BY r.id ASC
            """
        ).fetchall()
        return [_room_to_dict(row, message_count=row["message_count"]) for row in rows]
    finally:
        conn.close()


def get_room(room_id: int) -> dict | None:
    """Return one room by id, or None if it does not exist."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM rooms WHERE id = ?", (room_id,)
        ).fetchone()
        return _room_to_dict(row) if row else None
    finally:
        conn.close()


def list_messages(room_id: int, limit: int | None = None) -> list[dict]:
    """Return messages for a room, oldest first.

    If ``limit`` is given, return only the last ``limit`` messages,
    still in oldest-first order. The WebSocket history uses this
    to send the last 20 messages when a client connects.
    """
    conn = _connect()
    try:
        if limit is None:
            rows = conn.execute(
                "SELECT * FROM messages WHERE room_id = ? ORDER BY id ASC",
                (room_id,),
            ).fetchall()
        else:
            # Take the newest N rows, then reverse to oldest first.
            rows = conn.execute(
                "SELECT * FROM messages WHERE room_id = ? ORDER BY id DESC LIMIT ?",
                (room_id, limit),
            ).fetchall()
            rows = list(reversed(rows))
        return [_message_to_dict(row) for row in rows]
    finally:
        conn.close()


def create_message(room_id: int, sender: str, text: str) -> dict:
    """Store a new message in a room and return the stored message."""
    conn = _connect()
    try:
        cursor = conn.execute(
            "INSERT INTO messages (room_id, sender, text, created_at) VALUES (?, ?, ?, ?)",
            (room_id, sender, text, _now()),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM messages WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _message_to_dict(row)
    finally:
        conn.close()
