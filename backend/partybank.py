"""PARTY GAMES prompt bank: what Hive Mind and Read the Room play tonight.

docs/PARTY_GAMES.md §2.6. Three sources feed one pool:

  * **The built-in deck**, a JSON file per game (`backend/data/<game>_deck.json`):
    a list of prompts, each a dict with a "tag" of "family" or "spicy"
    (PARTY_DECK_TAGS). A built-in prompt counts as Mid ground
    (PARTY_DEFAULT_TAG) unless the host retags it, and the spicy ones are
    left out unless the host lets them in tonight (`set_spicy`).
  * **The host's own**, typed in the lobby. They start at Mid ground too:
    writing one is reviewing it.
  * **The players' own, optional**: up to `per_seat` each. They are the best
    prompts, because they are about the group, and the only ones the host
    must review: an untagged player prompt is never played.

What a prompt *is* differs per game (a category for Hive Mind; a question
with two sides or two ends for Read the Room), so the bank never looks
inside one. It stores a JSON dict, and the game passes `validate`, which
returns the cleaned dict or raises `Refused`. The same function checks the
author writing, the host tidying and the deck loading, so a built-in prompt
can never be one a player would have been refused.

**The host reviews blind**, as in Bullshit Quiz (bsroster.review). `review()`
carries no seat, no name, no slot and no timestamp. Written prompts have
random ids and are listed by them, so neither the order nor the payload says
who wrote which. Whether a prompt came from a player, the host or the deck is
shown: it tells the host which ones still need reading, and nothing about
which player.

**An author always sees the current wording** (`mine`), the host's tidying
included, because it is their prompt on the screen. An author who changes a
reviewed prompt sends it back to review: whatever the host tagged, they
tagged the old wording. Saving it unchanged keeps the tag. What the host
thought of a prompt is never shown to its author.

Whether writing and reviewing are still open is the server's call (lobby
only, backend/partyserver.py). The bank keeps its tables in the seat store's
file, so a seat removed takes its prompts with it and a new game night clears
the lot.
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence
from uuid import uuid4

from backend import config
from backend.partyseats import Refused, SeatStore

DATA_DIR = Path(__file__).resolve().parent / "data"

PLAYER, HOST, DECK = "player", "host", "deck"
SPICY = "spicy"

# A row per written prompt (a player's or the host's). Built-in prompts live
# in the deck file; only what the host changed about one is stored, in
# `deck_note`, so a fixed typo in the file reaches every game.
SCHEMA = """
CREATE TABLE IF NOT EXISTS prompt (
  id           TEXT PRIMARY KEY,
  seat_id      TEXT REFERENCES seat(id) ON DELETE CASCADE,
  slot         INTEGER,
  payload      TEXT NOT NULL,
  tag          TEXT,
  host_edited  INTEGER NOT NULL DEFAULT 0,
  updated_at   TEXT NOT NULL,
  UNIQUE (seat_id, slot)
);
CREATE TABLE IF NOT EXISTS deck_note (
  id       TEXT PRIMARY KEY,
  tag      TEXT,
  payload  TEXT
);
"""

Validator = Callable[[dict[str, Any]], dict[str, Any]]


def _clear(db: sqlite3.Connection) -> None:
    """A new game night: every written prompt and every retag goes."""
    db.execute("DELETE FROM prompt")
    db.execute("DELETE FROM deck_note")


@dataclass(frozen=True)
class Prompt:
    """One prompt as the room plays it. `author` is the seat that wrote it,
    for the room alone to decide who may learn; None for the host's own and
    the deck's."""
    id: str
    payload: dict[str, Any]
    tag: str                  # one of PARTY_TAGS; "" while a player's waits for review
    source: str               # PLAYER, HOST or DECK
    author: str | None = None
    spicy: bool = False


@dataclass(frozen=True)
class Mine:
    """One of a player's own prompts, as their page shows it."""
    slot: int
    payload: dict[str, Any]
    edited: bool              # the host tidied it


@dataclass(frozen=True)
class _Card:
    """A built-in prompt as the file has it."""
    id: str
    payload: str              # JSON, so every reader gets its own copy
    spicy: bool


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    """Random, so sorting by it says nothing about who wrote what, or when."""
    return f"p_{uuid4().hex[:12]}"


def _deck_id(payload: dict[str, Any]) -> str:
    """Stable across restarts and reorderings of the file, so the host's
    retags stay on the prompt they were made for."""
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f"d_{hashlib.sha1(canon.encode('utf-8')).hexdigest()[:12]}"


def _dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True)


# --- which prompts are played ---------------------------------------------

def plan_rounds(prompts: Sequence[Prompt], rounds: int,
                rng: random.Random) -> list[Prompt]:
    """Tonight's prompts, in the order they are played. Bullshit Quiz's draw
    (bsquiz.plan_rounds), for prompts:

      * Better prompts are likelier. Each pick is a weighted draw: the tag's
        weight (PARTY_TAG_WEIGHTS) times a falling weight for a player already
        picked (PARTY_REPEAT_WEIGHTS), so a great writer gets more rounds but
        nobody runs away with the night. Built-in and host prompts have no
        player behind them and never fall. "out" and untagged are never drawn.
      * An arc: the last round, which counts double in both games, gets one
        of the strongest prompts, the opener another, and bland ones are
        spread out between them rather than bunched.

    Fewer than `rounds` when the pool runs out.
    """
    weights = config.PARTY_TAG_WEIGHTS
    repeat = config.PARTY_REPEAT_WEIGHTS
    pool = [p for p in prompts if p.tag in weights]
    picked: list[Prompt] = []
    per_author: dict[str, int] = {}
    while pool and len(picked) < rounds:
        odds = [weights[p.tag] * (repeat[min(per_author.get(p.author, 0), len(repeat) - 1)]
                                  if p.author else 1.0)
                for p in pool]
        choice = pool.pop(rng.choices(range(len(pool)), weights=odds)[0])
        picked.append(choice)
        if choice.author:
            per_author[choice.author] = per_author.get(choice.author, 0) + 1
    return _arc(picked, rng)


def _rank(prompt: Prompt) -> int:
    """0 for the best tag, then 1, 2: PARTY_TAG_WEIGHTS is listed best first."""
    return list(config.PARTY_TAG_WEIGHTS).index(prompt.tag)


def _arc(picked: list[Prompt], rng: random.Random) -> list[Prompt]:
    if len(picked) < 2:
        return list(picked)
    rest = list(picked)
    rng.shuffle(rest)                  # so every tie below is broken at random
    finale = min(rest, key=_rank)
    rest.remove(finale)
    opener = min(rest, key=_rank)
    rest.remove(opener)
    bland = [p for p in rest if p.tag == "bland"]
    middle = [p for p in rest if p.tag != "bland"]
    others = len(middle)
    for i, p in enumerate(bland):
        # Evenly through the others, counting the ones already placed.
        middle.insert((i + 1) * (others + 1) // (len(bland) + 1) + i, p)
    return [opener] + middle + [finale]


# --- the bank -------------------------------------------------------------

class PromptBank:
    """One game's prompts: the deck, the host's and the players'."""

    def __init__(self, store: SeatStore, *, per_seat: int, validate: Validator,
                 deck: Path | Sequence[dict[str, Any]] | None = None) -> None:
        self.store = store
        self.per_seat = per_seat
        self.validate = validate
        self._deck_source = deck
        self._cards: list[_Card] | None = None
        store.extend(SCHEMA, _clear)

    # --- the deck ---------------------------------------------------------

    def _load(self) -> list[_Card]:
        """The deck file, checked once. A bad entry is a bug in the data, so
        it fails loudly, naming the entry, rather than quietly dropping it."""
        if self._cards is not None:
            return self._cards
        source = self._deck_source
        where = str(source) if isinstance(source, Path) else "deck"
        entries = (json.loads(source.read_text(encoding="utf-8"))
                   if isinstance(source, Path) else list(source or []))
        if not isinstance(entries, list):
            raise ValueError(f"{where}: expected a list of prompts")
        cards: list[_Card] = []
        seen: set[str] = set()
        for i, entry in enumerate(entries):
            if not isinstance(entry, dict) or entry.get("tag") not in config.PARTY_DECK_TAGS:
                raise ValueError(f"{where}, entry {i}: needs a tag, one of {config.PARTY_DECK_TAGS}")
            raw = {k: v for k, v in entry.items() if k != "tag"}
            try:
                payload = self._validated(raw)
            except Refused as exc:
                raise ValueError(f"{where}, entry {i}: {exc}") from exc
            card = _Card(_deck_id(payload), _dumps(payload), entry["tag"] == SPICY)
            if card.id not in seen:
                seen.add(card.id)
                cards.append(card)
        self._cards = cards
        return cards

    def _notes(self) -> dict[str, sqlite3.Row]:
        return {row["id"]: row for row in self.store.conn().execute("SELECT * FROM deck_note")}

    def deck(self) -> list[Prompt]:
        """The built-in prompts, in file order, with the host's changes."""
        notes = self._notes()
        out = []
        for card in self._load():
            note = notes.get(card.id)
            out.append(Prompt(
                id=card.id,
                payload=json.loads(note["payload"] if note and note["payload"] else card.payload),
                tag=(note["tag"] if note and note["tag"] else config.PARTY_DEFAULT_TAG),
                source=DECK, spicy=card.spicy))
        return out

    # --- shared checks ----------------------------------------------------

    def _validated(self, payload: object) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise Refused("That isn't a prompt.")
        cleaned = self.validate(payload)
        if not isinstance(cleaned, dict):
            raise TypeError("a prompt validator must return a dict")
        return cleaned

    def _slot(self, slot: object) -> int:
        if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot < self.per_seat:
            raise Refused("That isn't one of your prompts.")
        return slot

    def _seat_id(self, seat_id: str) -> str:
        if self.store.by_id(seat_id) is None:
            raise Refused("You are not in this game.")
        return seat_id

    @staticmethod
    def _written(row: sqlite3.Row) -> Prompt:
        return Prompt(id=row["id"], payload=json.loads(row["payload"]), tag=row["tag"] or "",
                      source=PLAYER if row["seat_id"] else HOST, author=row["seat_id"])

    # --- players ----------------------------------------------------------

    def write(self, seat_id: str, slot: object, payload: object) -> None:
        """Store or replace one of this player's prompts. A change sends it
        back for review; saving it unchanged keeps its tag."""
        seat_id = self._seat_id(seat_id)
        slot = self._slot(slot)
        cleaned = self._validated(payload)
        db = self.store.conn()
        with self.store.lock:
            row = db.execute("SELECT * FROM prompt WHERE seat_id = ? AND slot = ?",
                             (seat_id, slot)).fetchone()
            if row is None:
                db.execute("INSERT INTO prompt (id, seat_id, slot, payload, updated_at)"
                           " VALUES (?,?,?,?,?)",
                           (_new_id(), seat_id, slot, _dumps(cleaned), _now()))
            elif json.loads(row["payload"]) != cleaned:
                db.execute("UPDATE prompt SET payload = ?, tag = NULL, host_edited = 0,"
                           " updated_at = ? WHERE id = ?",
                           (_dumps(cleaned), _now(), row["id"]))
            db.commit()

    def withdraw(self, seat_id: str, slot: object) -> None:
        """Take one of their own prompts back out. They are optional."""
        seat_id = self._seat_id(seat_id)
        slot = self._slot(slot)
        db = self.store.conn()
        with self.store.lock:
            db.execute("DELETE FROM prompt WHERE seat_id = ? AND slot = ?", (seat_id, slot))
            db.commit()

    def mine(self, seat_id: str) -> dict[int, Mine]:
        """This player's prompts by slot, as they stand now. Never the tag."""
        rows = self.store.conn().execute("SELECT * FROM prompt WHERE seat_id = ?", (seat_id,))
        return {row["slot"]: Mine(row["slot"], json.loads(row["payload"]), bool(row["host_edited"]))
                for row in rows}

    # --- the host ---------------------------------------------------------

    def add(self, payload: object, tag: str | None = config.PARTY_DEFAULT_TAG) -> str:
        """One of the host's own. Returns its id."""
        cleaned = self._validated(payload)
        self._check_tag(tag)
        prompt_id = _new_id()
        db = self.store.conn()
        with self.store.lock:
            db.execute("INSERT INTO prompt (id, payload, tag, updated_at) VALUES (?,?,?,?)",
                       (prompt_id, _dumps(cleaned), tag, _now()))
            db.commit()
        return prompt_id

    def delete(self, prompt_id: object) -> None:
        """Delete one of the host's own. Anything else is tagged Leave out
        instead: a player's prompt is theirs, and the deck is a file."""
        source, row = self._find(prompt_id)
        if source != HOST:
            raise Refused("Only your own prompts can be deleted. Tag this one Leave out.")
        db = self.store.conn()
        with self.store.lock:
            db.execute("DELETE FROM prompt WHERE id = ?", (row["id"],))
            db.commit()

    def _find(self, prompt_id: object) -> tuple[str, Any]:
        """(source, the row or the card) for any prompt in the bank."""
        if isinstance(prompt_id, str):
            row = self.store.conn().execute("SELECT * FROM prompt WHERE id = ?",
                                            (prompt_id,)).fetchone()
            if row is not None:
                return (PLAYER if row["seat_id"] else HOST), row
            card = next((c for c in self._load() if c.id == prompt_id), None)
            if card is not None:
                return DECK, card
        raise Refused("That prompt isn't in the bank any more.")

    def review(self) -> list[dict[str, Any]]:
        """Every prompt for the host to read, tag and tidy: players' first,
        then the host's, by their random ids, then the deck in file order.
        No author, no slot, no timestamps. Host only, and only in the lobby
        (backend/partyserver.py)."""
        rows = self.store.conn().execute(
            "SELECT * FROM prompt ORDER BY seat_id IS NULL, id").fetchall()
        items = [{"id": row["id"], "payload": json.loads(row["payload"]), "tag": row["tag"],
                  "edited": bool(row["host_edited"]),
                  "source": PLAYER if row["seat_id"] else HOST, "spicy": False}
                 for row in rows]
        notes = self._notes()
        for prompt in self.deck():
            note = notes.get(prompt.id)
            items.append({"id": prompt.id, "payload": prompt.payload, "tag": prompt.tag,
                          "edited": bool(note and note["payload"]),
                          "source": DECK, "spicy": prompt.spicy})
        return items

    def host_edit(self, prompt_id: object, payload: object) -> None:
        """The host tidies a prompt: the same rules as writing it. The tag
        stands, since the host is the one who set it. A player's author sees
        the new wording on their page."""
        source, found = self._find(prompt_id)
        cleaned = self._validated(payload)
        db = self.store.conn()
        with self.store.lock:
            if source == DECK:
                original = json.loads(found.payload)
                db.execute("INSERT INTO deck_note (id, payload) VALUES (?, ?)"
                           " ON CONFLICT(id) DO UPDATE SET payload = excluded.payload",
                           (found.id, None if cleaned == original else _dumps(cleaned)))
            elif json.loads(found["payload"]) != cleaned:
                db.execute("UPDATE prompt SET payload = ?, host_edited = 1, updated_at = ?"
                           " WHERE id = ?", (_dumps(cleaned), _now(), found["id"]))
            db.commit()

    @staticmethod
    def _check_tag(tag: object) -> None:
        if tag is not None and tag not in config.PARTY_TAGS:
            raise Refused("That isn't a tag.")

    def set_tag(self, prompt_id: object, tag: object) -> None:
        """One of PARTY_TAGS, or None: back to "to review" for a written
        prompt, back to Mid ground for a built-in one."""
        self._check_tag(tag)
        source, found = self._find(prompt_id)
        db = self.store.conn()
        with self.store.lock:
            if source == DECK:
                db.execute("INSERT INTO deck_note (id, tag) VALUES (?, ?)"
                           " ON CONFLICT(id) DO UPDATE SET tag = excluded.tag", (found.id, tag))
            else:
                db.execute("UPDATE prompt SET tag = ? WHERE id = ?", (tag, found["id"]))
            db.commit()

    def spicy(self) -> bool:
        """Whether spicy built-in prompts are in tonight."""
        return bool(self.store.setting(SPICY, config.PARTY_SPICY_DEFAULT))

    def set_spicy(self, on: object) -> None:
        if not isinstance(on, bool):
            raise Refused("Spicy prompts are either in or out.")
        self.store.set_setting(SPICY, on)

    # --- the game ---------------------------------------------------------

    def pool(self) -> list[Prompt]:
        """Every prompt that may be played tonight: tagged and not "out",
        and no spicy built-in ones unless the host allowed them."""
        weights = config.PARTY_TAG_WEIGHTS
        allow_spicy = self.spicy()
        rows = self.store.conn().execute("SELECT * FROM prompt ORDER BY id")
        written = [p for p in map(self._written, rows) if p.tag in weights]
        built_in = [p for p in self.deck() if p.tag in weights and (allow_spicy or not p.spicy)]
        return written + built_in

    def draw(self, rounds: int, rng: random.Random) -> list[Prompt]:
        """Tonight's prompts, in order (`plan_rounds` over `pool`)."""
        return plan_rounds(self.pool(), rounds, rng)
