"""READ THE ROOM: one room, one non-playing host, up to R rounds.

A room is deliberately not a Match, for the reasons `backend/bsroom.py`
gives: no teams, no levels, no currency. The rules live in
`backend/rrrules.py`; this file is the state machine around them and the one
place that decides what each viewer may see. The design is
`docs/READ_THE_ROOM.md`, and the section numbers below refer to it.

The phases (§8):

    lobby      players join and may write prompts; the host reviews and starts
    prompt     a prompt is up; nothing can be answered yet
    answering  the clock runs; players answer, predict and lock. When every
               online player has locked, or the clock runs out, or the host
               presses Close now, the round *closes*: it stays in this phase,
               `closed`, until the host presses Reveal the room
    room       the real answers are shown; predictions are not
    guesses    every prediction, every badge, every score
    final      no rounds left: the standings and the winner(s)
    waiting    fewer than RR_MIN_PLAYERS online; the host retries

The host presses every step. The answer clock is the only thing that moves
on its own, and the room keeps no clock: everything time-based takes `now`
from the caller, and the server calls `tick(now)` a couple of times a second.

**m and n.** `m` is fixed when the host presses Open: the players online at
that moment, the cells on the bar everybody predicts on. `n` is how many
locked in by the close. They differ only when somebody was there at Open and
never locked, or came back mid-round and did (§12); the rules compare shares,
so both cases stay fair.

**A lock is final** (§5), and a Double is checked and spent at the lock
(§6). The rules list the Doubles a scored round used (`RoundResult.spent`);
a lock is the only way to spend one and a void round has none, so the two
always agree and a void round never costs anybody a Double.

**Points land once**, when the host presses Show the guesses. Until then the
totals on the leaderboard are last round's, because a total that moved at
the reveal of the room would say how well somebody guessed.

**Leaving never stalls the game** (PARTY_GAMES.md §2.4, §12 here). A dropped
socket only marks the seat reconnecting (`on_drop`); the server calls
`on_disconnect` after the grace period or when the host presses Mark gone.
Then:

  * a player who locked still counts, in the room and in the scores;
  * a player who had not locked is not waited on, and is not in `n`: if
    everybody still online has locked, the round closes at once;
  * a player who comes back before the close can still lock, on the same
    bar of `m` cells as everybody else;
  * nobody's seat or score goes anywhere. Before Open, the round simply
    counts whoever is online when the host presses it.

**`public()` is the security boundary** (§9). What it must never send:

  * anybody's answer before the room phase, or anybody's prediction or
    Double before the guesses phase, to any viewer, the host included. While
    the clock runs a snapshot says only *who* has locked: no running split,
    no counts, nothing derived from what anybody chose;
  * on a Hide names prompt, anything that pairs a name or a seat id with an
    answer, in any phase. `rrrules.Score` carries `player` and `answer`
    together, so a score is projected here field by field and its answer is
    never copied out; the reveal sends counts only.

A player's own entry is theirs: their snapshot carries it once they have
locked (§10.2's "Locked in" screen shows it back), and no other snapshot
does. The host's shared screen gets no more than a player who has not
locked. tests/test_rr_snapshot_leaks.py drives a room through every phase
and checks all of this, on every key, for every viewer.
"""

from __future__ import annotations

import random
import secrets
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Sequence

from backend import config, partybank, rrrules
from backend.partyseats import Refused
from backend.partyseats import Seat as SeatRecord

PHASES = ("lobby", "prompt", "answering", "room", "guesses", "final", "waiting")
IN_ROUND = ("prompt", "answering", "room", "guesses")
AFTER_OPEN = ("answering", "room", "guesses")
REVEALED = ("room", "guesses")

# The numbers the pages need to draw their controls, sent with every
# snapshot so neither page keeps its own copy of backend/config.py.
RULES = {
    "min_players": config.RR_MIN_PLAYERS,
    "max_players": config.RR_MAX_PLAYERS,
    "prompt_max": config.RR_PROMPT_MAX,
    "side_max": config.RR_SIDE_MAX,
    "prompts_per_player": config.RR_PROMPTS_PER_PLAYER,
    "answer_seconds": config.RR_ANSWER_SECONDS,
    "extend_seconds": config.RR_EXTEND_SECONDS,
    "rounds_default": config.RR_ROUNDS_DEFAULT,
    "rounds_max": config.RR_ROUNDS_MAX,
    "doubles": config.RR_DOUBLES,
    "final_multiplier": config.RR_FINAL_MULTIPLIER,
    "undo_seconds": config.RR_UNDO_SECONDS,
}


@dataclass
class Seat:
    """One player in tonight's game, as the room sees them."""
    record: SeatRecord
    connected: bool = False
    reconnecting: bool = False        # socket dropped, inside the grace period
    total: int = 0
    doubles: int = config.RR_DOUBLES  # unspent, for the whole game
    entry: rrrules.Entry | None = None    # this round's lock, once made

    @property
    def id(self) -> str:
        return self.record.id

    @property
    def name(self) -> str:
        return self.record.name


def _as_prompt(prompt: partybank.Prompt | rrrules.Prompt) -> rrrules.Prompt:
    """A bank prompt as the rules play it. The bank's payload already went
    through rrrules.make_prompt when it was written (backend/rrserver.py), so
    this only rebuilds the dataclass, keyed by the bank's id. Hide names
    travels in the payload."""
    if isinstance(prompt, rrrules.Prompt):
        return prompt
    return rrrules.make_prompt({**prompt.payload, "id": prompt.id})


def _number(value: int | Fraction) -> int | float:
    """A prediction or an average for JSON: a Split's count stays whole; a
    Scale's tenths become a float, for drawing only. The exact value and the
    rounded text both stay with the rules."""
    return value if isinstance(value, int) else float(value)


def _prompt_view(prompt: rrrules.Prompt) -> dict[str, Any]:
    """What anybody may know about the prompt up: everything but its id and
    deck tag, which say nothing the room needs."""
    view: dict[str, Any] = {"kind": prompt.kind, "text": prompt.text,
                            "hide_names": prompt.hide_names}
    if prompt.kind == rrrules.SPLIT:
        view.update(a=prompt.a, b=prompt.b)
    else:
        view.update(low=prompt.low, high=prompt.high)
    return view


class ReadRoom:
    """Read the Room's state machine. Satisfies partyserver.PartyRoom."""

    def __init__(self, seats: Sequence[SeatRecord], rng: random.Random | None = None) -> None:
        self.phase = "lobby"
        self.seats: dict[str, Seat] = {}
        self.plan: list[rrrules.Prompt] = []      # tonight's prompts, in order
        self.played = 0                            # rounds finished
        self.prompt: rrrules.Prompt | None = None  # the one up, in a round
        self.m = 0                                 # fixed at Open
        self.closes_at = 0.0
        self.closed = False
        self.result: rrrules.RoundResult | None = None   # scored at the close
        self.rng = rng or random.Random(secrets.randbits(64))
        self.refresh(list(seats))

    # --- queries ------------------------------------------------------------

    def online(self) -> list[Seat]:
        """Connected, including a phone inside its grace period: a locked
        screen is not leaving."""
        return [s for s in self.seats.values() if s.connected]

    def locked(self) -> list[Seat]:
        return [s for s in self.seats.values() if s.entry is not None]

    def awaited(self) -> list[Seat]:
        """Who the lock-in meter counts: everybody online, and anybody who
        locked and then went away (they still count, §12)."""
        return [s for s in self.seats.values() if s.connected or s.entry is not None]

    def is_final(self) -> bool:
        """The round up is tonight's last, which counts double."""
        return bool(self.plan) and self.played == len(self.plan) - 1

    def round_number(self) -> int:
        return self.played + (1 if self.phase in IN_ROUND else 0)

    def standings(self) -> list[Seat]:
        return sorted(self.seats.values(), key=lambda s: (-s.total, s.name.lower()))

    def _seat(self, seat_id: str) -> Seat:
        seat = self.seats.get(seat_id)
        if seat is None:
            raise Refused("You are not in this game.")
        return seat

    # --- the PartyRoom protocol ---------------------------------------------

    def refresh(self, seats: list[SeatRecord]) -> None:
        """Who holds a seat. Lobby only: the roster freezes at the start."""
        if self.phase != "lobby":
            return
        present = {record.id for record in seats}
        for gone in [sid for sid in self.seats if sid not in present]:
            del self.seats[gone]
        for record in seats:
            seat = self.seats.get(record.id)
            if seat is None:
                self.seats[record.id] = Seat(record=record)
            else:
                seat.record = record

    def on_connect(self, seat_id: str) -> None:
        seat = self.seats.get(seat_id)
        if seat is not None:
            seat.connected = True
            seat.reconnecting = False

    def on_drop(self, seat_id: str) -> None:
        """Display only: still online as far as the round is concerned."""
        seat = self.seats.get(seat_id)
        if seat is not None and seat.connected:
            seat.reconnecting = True

    def on_disconnect(self, seat_id: str) -> None:
        """Gone: nobody waits on them now. A lock they made stands."""
        seat = self.seats.get(seat_id)
        if seat is None:
            return
        seat.connected = False
        seat.reconnecting = False
        self._close_if_everyone_in()

    def tick(self, now: float) -> bool:
        """The answer clock running out is the one thing that moves alone."""
        if self.phase == "answering" and not self.closed and now >= self.closes_at:
            self._close()
            return True
        return False

    # --- the host's steps ---------------------------------------------------

    def start(self, prompts: Sequence[partybank.Prompt | rrrules.Prompt]) -> None:
        """Freeze the roster and put tonight's first prompt up. `prompts` is
        the bank's draw (PromptBank.draw), already in playing order."""
        if self.phase != "lobby":
            raise Refused("The game has already started.")
        least = config.RR_MIN_PLAYERS
        if len(self.seats) < least:
            raise Refused(f"Wait for at least {least} players to join.")
        if len(self.online()) < least:
            raise Refused(f"At least {least} players need to be online to start.")
        plan = [_as_prompt(p) for p in prompts]
        if not plan:
            raise Refused("There's nothing to play. Tag some prompts, or let the built-in ones back in.")
        self.plan = plan
        self.played = 0
        for seat in self.seats.values():
            seat.total = 0
            seat.doubles = config.RR_DOUBLES
            seat.entry = None
        self._deal()

    def open(self, now: float) -> None:
        """The host has read the prompt out. Fix `m` and start the clock, or,
        with too few people online to make a room worth reading, wait."""
        if self.phase != "prompt":
            raise Refused("There's no prompt waiting to open.")
        online = self.online()
        if len(online) < config.RR_MIN_PLAYERS:
            self.phase = "waiting"
            self.prompt = None
            return
        for seat in self.seats.values():
            seat.entry = None
        self.m = len(online)
        self.closes_at = now + config.RR_ANSWER_SECONDS
        self.closed = False
        self.result = None
        self.phase = "answering"

    def extend(self, now: float) -> None:
        """The host's +15 s."""
        self._clock_running()
        self.closes_at = max(self.closes_at, now) + config.RR_EXTEND_SECONDS

    def close_now(self) -> None:
        """The host's Close now: whoever has not locked sits this one out."""
        self._clock_running()
        self._close()

    def reveal_room(self) -> None:
        """Reveal the room: the real answers, not yet the guesses."""
        if self.phase == "answering" and not self.closed:
            raise Refused("The clock is still running. Close it first.")
        if self.phase != "answering":
            raise Refused("There's no round to reveal.")
        self.phase = "room"

    def show_guesses(self) -> None:
        """Show the guesses, and add every score, exactly once: only this
        step adds to totals, and it can only happen from the room phase."""
        if self.phase != "room" or self.result is None:
            raise Refused("Reveal the room first.")
        if self.result.void:
            raise Refused("Nobody locked in, so there are no guesses. On to the next round.")
        for player, score in self.result.scores.items():
            self.seats[player].total += score.points
        self.phase = "guesses"

    def next_round(self) -> None:
        """Move on from the guesses (or from a void round's empty room), or
        try again after waiting for players."""
        if self.phase == "waiting":
            self._deal()
            return
        void = self.phase == "room" and self.result is not None and self.result.void
        if self.phase != "guesses" and not void:
            raise Refused("Show the guesses first.")
        self.played += 1
        self._deal()

    # --- a player's step ----------------------------------------------------

    def lock(self, seat_id: str, answer: object, prediction: object,
             doubled: object, now: float) -> None:
        """Answer, prediction and Double in one, final. The rules check all
        three (rrrules.make_entry) against `m` as fixed at Open."""
        seat = self._seat(seat_id)
        if self.phase != "answering":
            raise Refused("Nothing to answer right now.")
        if self.closed or now >= self.closes_at:
            # Past the deadline the clock has run out even if the server's
            # tick has not caught up yet; it closes the round on its next beat.
            raise Refused("Too late: the clock has closed.")
        if seat.entry is not None:
            raise Refused("You've already locked in. A lock is final.")
        try:
            entry = rrrules.make_entry(self.prompt, self.m, seat.id, answer, prediction,
                                       doubled, seat.doubles)
        except rrrules.Refused as exc:
            raise Refused(str(exc)) from exc
        seat.entry = entry
        if entry.doubled:
            seat.doubles -= 1
        self._close_if_everyone_in()

    # --- inside -------------------------------------------------------------

    def _clock_running(self) -> None:
        if self.phase != "answering" or self.closed:
            raise Refused("The clock isn't running.")

    def _close_if_everyone_in(self) -> None:
        """Close early once nobody online is still to lock (§8 step 2). A
        player who went away is not waited on, so their leaving can close it."""
        if self.phase == "answering" and not self.closed \
                and all(s.entry is not None for s in self.online()):
            self._close()

    def _close(self) -> None:
        """Stop taking locks and score the round, in seat order (never in
        answer order, which a Hide names prompt must not show). The result is
        kept, not shown: the room phase shows the answers, the guesses phase
        the rest."""
        entries = [s.entry for s in self.seats.values() if s.entry is not None]
        self.result = rrrules.score_round(entries, self.m, self.prompt, final=self.is_final())
        self.closed = True

    def _deal(self) -> None:
        """Put the next prompt up, or end the night, or wait for players."""
        for seat in self.seats.values():
            seat.entry = None
        self.prompt = None
        self.result = None
        self.closed = False
        self.m = 0
        self.closes_at = 0.0
        if self.played >= len(self.plan):
            self.phase = "final"
        elif len(self.online()) < config.RR_MIN_PLAYERS:
            self.phase = "waiting"
        else:
            self.prompt = self.plan[self.played]
            self.phase = "prompt"

    # --- the view -----------------------------------------------------------

    def public(self, viewer: str | None, now: float) -> dict[str, Any]:
        """One personalised snapshot (viewer None: the host's shared screen).
        Read the module docstring before adding anything to it."""
        me = self.seats.get(viewer) if viewer else None
        view: dict[str, Any] = {
            "phase": self.phase,
            "you": me.id if me else None,
            "players": [self._card(s) for s in self.seats.values()],
            "here": len(self.online()),
            "round": self.round_number(),
            "rounds": len(self.plan),
            "rules": dict(RULES),
        }
        if self.phase == "lobby":
            view["joined"] = len(self.seats)
        if self.phase in IN_ROUND and self.prompt is not None:
            view["prompt"] = _prompt_view(self.prompt)
            view["final"] = self.is_final()
        if self.phase in AFTER_OPEN:
            view["m"] = self.m
        if self.phase == "answering":
            view["clock"] = {"left": 0.0 if self.closed else max(0.0, self.closes_at - now),
                             "closed": self.closed}
            view["locked"] = len(self.locked())
            view["awaited"] = len(self.awaited())
        if self.phase in REVEALED and self.result is not None:
            view["reveal"] = self._reveal()
        if self.phase == "guesses" and self.result is not None:
            view["guesses"] = [self._guess(s) for s in self.result.scores.values()]
        if self.phase == "final":
            totals = {s.id: s.total for s in self.seats.values()}
            view["standings"] = [{"id": s.id, "name": s.name, "total": s.total}
                                 for s in self.standings()]
            view["winners"] = rrrules.winners(totals)
        if me is not None:
            view.update(self._yours(me))
        return view

    def _card(self, seat: Seat) -> dict[str, Any]:
        """A player as everybody sees them. `locked` is who has locked in,
        and only that, from Open on (§9)."""
        card = {**seat.record.card(), "connected": seat.connected,
                "reconnecting": seat.reconnecting, "total": seat.total}
        if self.phase in AFTER_OPEN:
            card["locked"] = seat.entry is not None
        return card

    def _reveal(self) -> dict[str, Any]:
        """The room phase's facts, kept through the guesses: how the room
        split, and, unless the prompt hides names, who said what."""
        result = self.result
        reveal: dict[str, Any] = {"void": result.void, "n": result.n,
                                  "counts": {str(k): v for k, v in result.counts.items()}}
        if result.average is not None:
            reveal["average"] = _number(result.average)
            reveal["average_text"] = result.average_text
        if not self.prompt.hide_names:
            reveal["answers"] = [{"player": s.id, "answer": s.entry.answer}
                                 for s in self.seats.values() if s.entry is not None]
        return reveal

    def _guess(self, score: rrrules.Score) -> dict[str, Any]:
        """One pin. Field by field, so `score.answer` can never ride along."""
        return {
            "player": score.player,
            "prediction": _number(score.prediction),
            "prediction_text": rrrules.prediction_text(self.prompt.kind, score.prediction),
            "off": score.off,
            "points": score.points,
            "bullseye": score.bullseye,
            "doubled": score.doubled,
            "badges": list(score.badges),
            "line": score.line,
        }

    def _yours(self, me: Seat) -> dict[str, Any]:
        """What only this player sees: their Doubles, and their own lock."""
        mine: dict[str, Any] = {"doubles_left": me.doubles}
        if self.phase in AFTER_OPEN and me.entry is not None:
            entry = me.entry
            mine["your_entry"] = {
                "answer": entry.answer,
                "prediction": _number(entry.prediction),
                "prediction_text": rrrules.prediction_text(self.prompt.kind, entry.prediction),
                "doubled": entry.doubled,
            }
        if self.phase == "guesses" and self.result is not None and me.id in self.result.scores:
            mine["your_score"] = self._guess(self.result.scores[me.id])
        return mine
