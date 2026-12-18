"""PARTY GAMES seats: who joined tonight's game, and what the host saved.

Hive Mind, Read the Room and Short Fuse seat people exactly the way Bullshit
Quiz does (backend/bsroster.py, docs/PARTY_GAMES.md §2.2), so this is that
module's seat half, written once instead of copied three times. Each game
makes its own `SeatStore`, which keeps its own small database beside the
accounts one.

People join through the site like any other web game: they sign up or sign
in (backend/accounts.py), open the game with the host's join code, and that
account gets a seat. A seat is keyed by the account, so a player resumes
from any device by signing in. There is no roster file, no email address and
no invitation link anywhere in this module, and nothing here can send mail
(tests/test_party_guards.py checks it never imports the mailer).

Whether a join is allowed (the code is right, the lobby is still open, there
is room) is the server's call in backend/partyserver.py; this module only
stores.

**Settings survive a restart**: the join code and a small JSON dict of the
game's own settings (rounds tonight, spicy prompts, lives). The host shares
the link a day ahead, and a deploy overnight must not change the code under
it. Only `new_game_night` makes a new code, and it keeps the settings: the
host who likes twelve rounds still likes twelve rounds next week.

**Where the file lives**: `var/<slug>.db`, or wherever `RELAY_<SLUG>_DB` says.
The variable is read when the store connects, not at import, so a test suite
that sets it to ":memory:" survives a `close()` and never falls back to the
file (the reasoning in tests/conftest.py).

The prompt bank (backend/partybank.py) keeps its tables in the same file and
registers them here with `extend`, so a new game night clears both at once.
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from backend import config

REPO = Path(__file__).resolve().parent.parent

# Read off a phone in a group chat and typed on another: no 0/O or 1/I.
# The same alphabet as Bullshit Quiz's codes (backend/bsroom.py).
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

CODE = "join_code"
SETTINGS = "settings"

SCHEMA = """
CREATE TABLE IF NOT EXISTS seat (
  id            TEXT PRIMARY KEY,
  user_id       TEXT NOT NULL UNIQUE,
  display_name  TEXT NOT NULL,
  joined_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS setting (
  key    TEXT PRIMARY KEY,
  value  TEXT NOT NULL
);
"""


class Refused(ValueError):
    """Something a player (or the host) sent that cannot be accepted. The
    message is for them to read. The party server turns it into an error on
    the socket or a 400, so a room raises it (or a subclass of it) too."""


@dataclass(frozen=True)
class Seat:
    """One account's place in tonight's game."""
    id: str
    user_id: str
    name: str

    def card(self) -> dict[str, Any]:
        """What any viewer may know about this person at any phase."""
        return {"id": self.id, "name": self.name}


# --- small pure helpers ---------------------------------------------------

def new_code(length: int) -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def normalise_code(text: object) -> str:
    """What a player typed, as codes are stored: no spaces, upper case."""
    return "".join(str(text or "").split()).upper()


def clean(text: object) -> str:
    """One line, single-spaced: how every typed string is stored."""
    return " ".join(str(text or "").split())


def name_for(first_name: str, last_name: str, username: str,
             taken: set[str]) -> str:
    """The name the game shows: what people on the call know them by.

    First name; with a last initial if somebody already has that first name;
    the username as the last resort. `taken` is lower-cased names in use.
    The same rule as Bullshit Quiz (bsroster.name_for), so a player is called
    the same thing in every game of the evening.
    """
    first = clean(first_name)[:config.PARTY_NAME_MAX]
    initial = (last_name or "").strip()[:1].upper()
    for candidate in (first, f"{first} {initial}." if initial else "", username):
        candidate = candidate[:config.PARTY_NAME_MAX]
        if candidate and candidate.lower() not in taken:
            return candidate
    return username[:config.PARTY_NAME_MAX]


def checked_int(value: object, low: int, high: int, message: str) -> int:
    """A whole number from a host's message, in [low, high], or Refused with
    `message`. JSON true is not 1 here, though Python says it is."""
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise Refused(message)
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- the store ------------------------------------------------------------

class SeatStore:
    """One game's seats, join code and settings, in `var/<slug>.db`."""

    def __init__(self, slug: str, code_length: int) -> None:
        self.slug = slug
        self.code_length = code_length
        self.env = f"RELAY_{slug.upper()}_DB"
        self.default_path = REPO / "var" / f"{slug}.db"
        self._lock = threading.RLock()
        self._db: sqlite3.Connection | None = None
        self._schemas: list[str] = [SCHEMA]
        self._on_clear: list[Callable[[sqlite3.Connection], None]] = []

    # --- storage ----------------------------------------------------------

    def connect(self, path: str | Path | None = None) -> sqlite3.Connection:
        with self._lock:
            if self._db is not None:
                return self._db
            target = str(path or os.environ.get(self.env) or self.default_path)
            if target != ":memory:":
                Path(target).parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(target, check_same_thread=False)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            for schema in self._schemas:
                db.executescript(schema)
            db.commit()
            self._db = db
            return db

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def conn(self) -> sqlite3.Connection:
        """The open connection, opened on first use."""
        return self._db if self._db is not None else self.connect()

    @property
    def lock(self) -> threading.RLock:
        """Held around every write, by this store and by the bank beside it."""
        return self._lock

    def extend(self, schema: str, on_clear: Callable[[sqlite3.Connection], None]) -> None:
        """More tables in this file (the prompt bank's), and how a new game
        night empties them. Safe to call before or after connecting, and
        more than once with the same arguments."""
        with self._lock:
            if schema not in self._schemas:
                self._schemas.append(schema)
                if self._db is not None:
                    self._db.executescript(schema)
                    self._db.commit()
            if on_clear not in self._on_clear:
                self._on_clear.append(on_clear)

    # --- the people -------------------------------------------------------

    @staticmethod
    def _seat(row: sqlite3.Row) -> Seat:
        return Seat(id=row["id"], user_id=row["user_id"], name=row["display_name"])

    def all_seats(self) -> list[Seat]:
        """Everybody seated, in the order they joined."""
        rows = self.conn().execute("SELECT * FROM seat ORDER BY rowid")
        return [self._seat(row) for row in rows]

    def by_id(self, seat_id: object) -> Seat | None:
        if not isinstance(seat_id, str):
            return None
        row = self.conn().execute("SELECT * FROM seat WHERE id = ?", (seat_id,)).fetchone()
        return self._seat(row) if row else None

    def by_user(self, user_id: str | None) -> Seat | None:
        """The seat this account holds, if any."""
        if not user_id:
            return None
        row = self.conn().execute("SELECT * FROM seat WHERE user_id = ?", (user_id,)).fetchone()
        return self._seat(row) if row else None

    def join(self, user_id: str, first_name: str, last_name: str, username: str) -> Seat:
        """Give this account a seat, or hand back the one it already has.
        The name is fixed here, so it never changes under somebody mid-game."""
        existing = self.by_user(user_id)
        if existing is not None:
            return existing
        db = self.conn()
        with self._lock:
            taken = {row["display_name"].lower()
                     for row in db.execute("SELECT display_name FROM seat")}
            try:
                db.execute("INSERT INTO seat (id, user_id, display_name, joined_at)"
                           " VALUES (?,?,?,?)",
                           (f"s_{uuid4().hex[:10]}", user_id,
                            name_for(first_name, last_name, username, taken), _now()))
                db.commit()
            except sqlite3.IntegrityError:
                pass        # a double tap raced us; the seat exists either way
        return self.by_user(user_id)

    def remove(self, seat_id: str) -> None:
        """Take a seat away, e.g. somebody who joined by mistake. Anything
        they wrote goes with it (the bank's rows cascade). Their account can
        join again with the code."""
        db = self.conn()
        with self._lock:
            db.execute("DELETE FROM seat WHERE id = ?", (seat_id,))
            db.commit()

    # --- the code and the settings ----------------------------------------

    def _raw(self, key: str) -> str | None:
        row = self.conn().execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def _put(self, db: sqlite3.Connection, key: str, value: str) -> None:
        db.execute("INSERT INTO setting (key, value) VALUES (?, ?)"
                   " ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    def code(self) -> str:
        """Tonight's join code, made and saved the first time it is needed."""
        saved = self._raw(CODE)
        if saved:
            return saved
        db = self.conn()
        with self._lock:
            saved = self._raw(CODE)       # somebody else may have just made it
            if saved:
                return saved
            code = new_code(self.code_length)
            self._put(db, CODE, code)
            db.commit()
            return code

    def set_code(self, code: str) -> None:
        """Pin the code, e.g. to a known one in a test."""
        db = self.conn()
        with self._lock:
            self._put(db, CODE, normalise_code(code))
            db.commit()

    def settings(self) -> dict[str, Any]:
        """The game's saved settings, as the host left them."""
        raw = self._raw(SETTINGS)
        return json.loads(raw) if raw else {}

    def setting(self, key: str, default: Any = None) -> Any:
        return self.settings().get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        """Save one setting. The game checks the value first (`checked_int`);
        this only refuses what JSON cannot hold."""
        db = self.conn()
        with self._lock:
            current = self.settings()
            current[key] = value
            self._put(db, SETTINGS, json.dumps(current))
            db.commit()

    def new_game_night(self) -> str:
        """Every seat and everything they (or the host) wrote goes, and a new
        code, so last week's link stops letting people in. The settings stay.
        Not undoable. Returns the new code."""
        db = self.conn()
        with self._lock:
            for empty in self._on_clear:
                empty(db)
            db.execute("DELETE FROM seat")
            code = new_code(self.code_length)
            self._put(db, CODE, code)
            db.commit()
            return code
