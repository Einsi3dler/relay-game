"""HIVE MIND: one room, one non-playing host, one prompt a round.

The rules live in `backend/hmrules.py`: what an answer may be, how answers
group, the sort the host edits and the scores. This file is the state
machine around them and the one place that decides what each viewer may
see. It is deliberately not a Match (docs/PARTY_GAMES.md §2.1), and it
satisfies the `PartyRoom` protocol of `backend/partyserver.py`, which seats
people, runs the sockets and calls `tick` on a short interval. The design is
docs/HIVE_MIND.md; its §0 is the owner's.

The phases (HIVE_MIND.md §8):

    lobby      players join and may write prompts; the host reviews and starts
    prompt     the round's prompt is up; nothing can be typed yet
    answering  the clock runs; each player's one answer saves as they type
    sorting    answers are in; the host merges, splits and strikes
    reveal     the combs and the scores; the reveal plays itself
    final      no rounds left: the standings and the winner(s)
    waiting    fewer than HM_MIN_PLAYERS online for the next round; the host retries

The host presses every step. The only thing that moves on its own is the
answer clock, which runs out, or closes early once every online player has
pressed Done. The room keeps no clock: everything time-based takes `now`
from the caller.

**Tonight's prompts arrive as plain text.** The server draws them from the
prompt bank and hands over the wording alone, so the room never holds who
wrote a prompt and cannot leak it. The draw's leftovers come along as
spares, best first, so Skip swaps a prompt for another instead of making
the night a round shorter.

**Leaving never stalls the game** (PARTY_GAMES.md §2.4, HIVE_MIND.md §12).
`on_drop` only marks a seat reconnecting: a reconnecting player is still
online and still waited on, because a phone drops its socket whenever the
screen locks. `on_disconnect` (the grace period ran out, or the host pressed
Mark gone) takes them offline. An offline player keeps their seat, their
score and whatever answer the server already saved; nobody waits for their
Done; if they come back while the clock runs, they carry on typing.

**`public()` is the security boundary** (HIVE_MIND.md §9). Before the
sorting phase no snapshot carries another player's answer, for any viewer,
the host included: everybody sees only who has saved and who is done. While
sorting, the answers reach the snapshot only as `Sort.public()`, which is
built from the distinct spellings and nothing else. The reveal shows
everything. A player's own view adds their own answer and, while sorting,
which chip holds it.

Three rules here look like details and are not:

  * **No saved or done flags while sorting.** They are on the answering
    meter, and that is the spec, but next to the chips a count of who
    answered tells the room how many answers were shared. The sorting
    snapshot leaves them out.
  * **Saving the same text again keeps its save time.** The save time only
    breaks ties in a group's label at the reveal (hmrules.reveal_label), and
    a phone that saves again on blur must not lose a tie it had won.
  * **The close is the close.** An answer arriving at the very moment the
    clock reads zero, or after, is refused, even if the tick that closes
    the round has not run yet. The sort is built from what was saved before.
"""

from __future__ import annotations

import random
import secrets
from dataclasses import dataclass
from typing import Any, Sequence

from backend import config, hmrules
from backend.partyseats import Refused, Seat

PHASES = ("lobby", "prompt", "answering", "sorting", "reveal", "final", "waiting")
IN_ROUND = ("prompt", "answering", "sorting", "reveal")

# Numbers the pages need to draw their fields and buttons, from config so the
# server and the screens never disagree.
LIMITS = {
    "answer": config.HM_ANSWER_MAX,
    "prompt": config.HM_PROMPT_MAX,
    "prompts_per_player": config.HM_PROMPTS_PER_PLAYER,
    "min_players": config.HM_MIN_PLAYERS,
    "rounds_default": config.HM_ROUNDS_DEFAULT,
    "rounds_max": config.HM_ROUNDS_MAX,
    "answer_seconds": config.HM_ANSWER_SECONDS,
    "extend_seconds": config.HM_EXTEND_SECONDS,
    "multiplier": config.HM_FINAL_MULTIPLIER,
    "undo_seconds": config.HM_UNDO_SECONDS,
}

_NO_TEXT = object()        # `done` without an answer riding along


@dataclass
class Player:
    """One seat in tonight's game, and this round's answer."""
    id: str
    name: str
    connected: bool = False
    reconnecting: bool = False             # socket dropped, inside the grace period
    total: int = 0
    answer: hmrules.Answer | None = None   # the latest saved, this round
    done: bool = False

    def card(self) -> dict[str, Any]:
        """What anybody may know about this person at any phase."""
        return {"id": self.id, "name": self.name, "connected": self.connected,
                "reconnecting": self.reconnecting, "total": self.total}

    def clear_round(self) -> None:
        self.answer = None
        self.done = False


def reveal_times(steps: Sequence[Sequence[hmrules.Group]]) -> list[float]:
    """When each reveal step lands, in seconds after Reveal (HIVE_MIND.md §8):
    the first at once, every other one HM_REVEAL_STEP_SECONDS after the one
    before, and the hive after a longer beat, HM_HIVE_PAUSE_SECONDS. A round
    where the hive is all there is still gets the beat."""
    times: list[float] = []
    at = 0.0
    for i, step in enumerate(steps):
        if any(group.hive for group in step):
            at += config.HM_HIVE_PAUSE_SECONDS
        elif i:
            at += config.HM_REVEAL_STEP_SECONDS
        times.append(round(at, 3))
    return times


class HiveRoom:
    """Tonight's game of Hive Mind. Satisfies partyserver.PartyRoom."""

    def __init__(self, seats: Sequence[Seat] = (), rng: random.Random | None = None) -> None:
        self.phase = "lobby"
        self.players: dict[str, Player] = {}
        self.prompts: list[str] = []          # tonight's, in order; fixed at start
        self.spares: list[str] = []           # what Skip swaps in, best first
        self.index = 0                        # the round being played, from 0
        self.ends_at = 0.0                    # the answer clock
        self.sort: hmrules.Sort | None = None
        self.result: hmrules.RoundResult | None = None
        self.revealed_at = 0.0
        self.rng = rng or random.Random(secrets.randbits(64))
        self.refresh(list(seats))

    # --- queries ---------------------------------------------------------

    def online(self) -> list[Player]:
        """Who counts as here: connected, or reconnecting inside the grace period."""
        return [p for p in self.players.values() if p.connected]

    def prompt(self) -> str | None:
        return self.prompts[self.index] if self.index < len(self.prompts) else None

    def is_final_round(self) -> bool:
        return bool(self.prompts) and self.index == len(self.prompts) - 1

    def round_number(self) -> int:
        if self.phase == "lobby":
            return 0
        if self.phase == "final":
            return len(self.prompts)
        return self.index + 1

    def answers(self) -> list[hmrules.Answer]:
        return [p.answer for p in self.players.values() if p.answer is not None]

    def everyone_done(self) -> bool:
        """Every online player has pressed Done. Offline players are never
        waited for; with nobody online there is nobody to wait for."""
        return all(p.done for p in self.online())

    def standings(self) -> list[Player]:
        return sorted(self.players.values(), key=lambda p: (-p.total, p.name.lower()))

    def winners(self) -> list[str]:
        """Everybody on the top total: a tie gives joint winners (§7.3)."""
        top = max((p.total for p in self.players.values()), default=None)
        return [p.id for p in self.standings() if p.total == top]

    # --- the party server's calls ----------------------------------------

    def refresh(self, seats: list[Seat]) -> None:
        """Pick up who has joined or been removed. Lobby only: the roster
        freezes when the game starts."""
        if self.phase != "lobby":
            return
        present = {seat.id for seat in seats}
        for gone in [pid for pid in self.players if pid not in present]:
            del self.players[gone]
        for seat in seats:
            player = self.players.get(seat.id)
            if player is None:
                self.players[seat.id] = Player(id=seat.id, name=seat.name)
            else:
                player.name = seat.name

    def on_connect(self, seat_id: str) -> None:
        player = self.players.get(seat_id)
        if player is not None:
            player.connected = True
            player.reconnecting = False

    def on_drop(self, seat_id: str) -> None:
        """The socket closed. Display only: still online, still waited on."""
        player = self.players.get(seat_id)
        if player is not None and player.connected:
            player.reconnecting = True

    def on_disconnect(self, seat_id: str) -> None:
        """Gone: the grace period ran out, or the host pressed Mark gone. Their
        seat, score and saved answer stay. If they were the last one the
        clock was waiting for, it closes now."""
        player = self.players.get(seat_id)
        if player is None:
            return
        player.connected = False
        player.reconnecting = False
        if self.phase == "answering" and self.everyone_done():
            self._close()

    def tick(self, now: float) -> bool:
        """The answer clock runs out, or everybody online is done. True if the
        phase moved."""
        if self.phase == "answering" and (now >= self.ends_at or self.everyone_done()):
            self._close()
            return True
        return False

    # --- the host: before the game ---------------------------------------

    def start(self, prompts: Sequence[str], spares: Sequence[str] = ()) -> None:
        """Freeze the roster and play `prompts` in order, one a round. Anybody
        seated but offline now is simply not waited on."""
        if self.phase != "lobby":
            raise Refused("The game has already started.")
        need = config.HM_MIN_PLAYERS
        if len(self.players) < need:
            raise Refused(f"Wait for at least {need} players to join.")
        if len(self.online()) < need:
            raise Refused(f"At least {need} players need to be online to start.")
        if not prompts:
            raise Refused("No prompts to play. Tag some in the review, or let the spicy ones in.")
        self.prompts = list(prompts)
        self.spares = list(spares)
        self.index = 0
        for player in self.players.values():
            player.total = 0
        self._begin_round()

    # --- the host: a round -----------------------------------------------

    def _begin_round(self) -> None:
        for player in self.players.values():
            player.clear_round()
        self.sort = None
        self.result = None
        self.ends_at = 0.0
        self.phase = "prompt" if len(self.online()) >= config.HM_MIN_PLAYERS else "waiting"

    def skip(self) -> None:
        """Swap the prompt that is up for the best one left over. Only before
        answers open: once people have typed, the round is theirs."""
        if self.phase != "prompt":
            raise Refused("Skip a prompt before you open answers.")
        if not self.spares:
            raise Refused("There's no other prompt left to swap in. Play this one.")
        self.prompts[self.index] = self.spares.pop(0)

    def open_answers(self, now: float) -> None:
        if self.phase != "prompt":
            raise Refused("There's no prompt waiting to open.")
        if len(self.online()) < config.HM_MIN_PLAYERS:
            self.phase = "waiting"
            return
        self.phase = "answering"
        self.ends_at = now + config.HM_ANSWER_SECONDS

    def extend(self, now: float) -> None:
        """The host's "+15 s"."""
        self._need_clock(now)
        self.ends_at = max(self.ends_at, now) + config.HM_EXTEND_SECONDS

    def close_answers(self, now: float) -> None:
        """The host's "Close now"."""
        self._need_clock(now)
        self._close()

    def _need_clock(self, now: float) -> None:
        if self.phase != "answering":
            raise Refused("The answer clock isn't running.")

    def _close(self) -> None:
        """Answers are in. The sort sees their spellings and nothing else."""
        self.phase = "sorting"
        self.sort = hmrules.Sort.of(self.answers())

    # --- players: answering ----------------------------------------------

    def _player(self, seat_id: str) -> Player:
        player = self.players.get(seat_id)
        if player is None:
            raise Refused("You are not in this game.")
        return player

    def _need_answering(self, now: float) -> None:
        if self.phase == "answering" and now < self.ends_at:
            return
        if self.phase in ("answering", "sorting", "reveal"):
            raise Refused("Too late: the answers are in.")
        if self.phase == "prompt":
            raise Refused("Hold on: the host opens answers once they've read the prompt.")
        raise Refused("There's nothing to answer right now.")

    def answer(self, seat_id: str, text: object, now: float) -> None:
        """Save this player's answer, as typed. The latest one counts. A
        change after Done takes the Done back: they are still thinking."""
        player = self._player(seat_id)
        self._need_answering(now)
        problem = hmrules.answer_problem(text)
        if problem:
            raise Refused(problem)
        kept = hmrules.tidy(text)                      # type: ignore[arg-type]
        if player.answer is not None and player.answer.text == kept:
            return
        player.answer = hmrules.Answer(player=player.id, text=kept, saved_at=now)
        player.done = False

    def done(self, seat_id: str, now: float, text: object = _NO_TEXT) -> None:
        """This player is finished. `text`, if given, is saved first, so the
        last few letters typed are never lost to the tap on Done. When every
        online player is done, the clock closes at once."""
        player = self._player(seat_id)
        self._need_answering(now)
        if text is not _NO_TEXT:
            self.answer(seat_id, text, now)
        if player.answer is None:
            raise Refused("Write an answer first.")
        player.done = True
        if self.everyone_done():
            self._close()

    # --- the host: the sort ----------------------------------------------

    def _sorting(self) -> hmrules.Sort:
        if self.phase != "sorting" or self.sort is None:
            raise Refused("There's nothing to sort right now.")
        return self.sort

    @staticmethod
    def _chip(value: object) -> str:
        if not isinstance(value, str):
            raise Refused("Pick an answer on the board.")
        return value

    def merge(self, a: object, b: object) -> None:
        self._sorting().merge(self._chip(a), self._chip(b))

    def split(self, chip: object, spelling: object = None) -> None:
        """Take one spelling out of a chip, or with none, break it up."""
        sort = self._sorting()
        if spelling is not None and not isinstance(spelling, str):
            raise Refused("Pick a spelling on that answer.")
        sort.split(self._chip(chip), spelling)

    def strike(self, chip: object) -> None:
        self._sorting().strike(self._chip(chip))

    def unstrike(self, chip: object) -> None:
        self._sorting().unstrike(self._chip(chip))

    def undo(self) -> None:
        self._sorting().undo()

    # --- the host: the reveal and after ----------------------------------

    def reveal(self, now: float) -> None:
        """Score the sort as it stands and add every player's points, exactly
        once: only this step adds to totals, and only from `sorting`."""
        sort = self._sorting()
        self.result = hmrules.score_round(self.answers(), sort, final=self.is_final_round(),
                                          players=list(self.players))
        for player_id, score in self.result.scores.items():
            self.players[player_id].total += score.points
        self.revealed_at = now
        self.phase = "reveal"

    def next_round(self) -> None:
        """On from a reveal to the next prompt, or the final standings; or,
        from waiting, try the round again now that people may be back."""
        if self.phase == "reveal":
            if self.index + 1 >= len(self.prompts):
                self.phase = "final"
                return
            self.index += 1
            self._begin_round()
        elif self.phase == "waiting":
            here, need = len(self.online()), config.HM_MIN_PLAYERS
            if here < need:
                raise Refused(f"Still waiting: {here} of the {need} players needed are online.")
            self.phase = "prompt"
        else:
            raise Refused("Reveal this round first.")

    # --- the view --------------------------------------------------------

    def public(self, viewer: str | None, now: float) -> dict[str, Any]:
        """One viewer's snapshot: a seat id, or None for the host's shared
        screen. Read the module docstring before adding anything to it."""
        me = self.players.get(viewer) if viewer else None
        answering = self.phase == "answering"

        cards = []
        for player in self.players.values():
            card = player.card()
            if answering:
                card["saved"] = player.answer is not None
                card["done"] = player.done
            cards.append(card)

        view: dict[str, Any] = {
            "phase": self.phase,
            "you": me.id if me else None,
            "players": cards,
            "here": len(self.online()),
            "round": self.round_number(),
            "rounds": len(self.prompts),
            "limits": LIMITS,
        }
        if self.phase in IN_ROUND:
            view["prompt"] = self.prompt()
            view["final_round"] = self.is_final_round()
        if self.phase == "prompt":
            view["can_skip"] = bool(self.spares)
        if answering:
            view["clock"] = {"left": max(0.0, self.ends_at - now)}
        if self.phase == "sorting" and self.sort is not None:
            view["sort"] = self.sort.public()
        if self.phase == "reveal" and self.result is not None:
            view["result"] = self._result_view(self.result)
            view["reveal"] = {
                "since": max(0.0, now - self.revealed_at),
                "at": reveal_times(self.result.steps),
                "step": config.HM_REVEAL_STEP_SECONDS,
            }
        if self.phase == "final":
            view["standings"] = [{"id": p.id, "name": p.name, "total": p.total}
                                 for p in self.standings()]
            view["winners"] = self.winners()
        if me is not None:
            view.update(self._own_view(me))
        return view

    def _own_view(self, me: Player) -> dict[str, Any]:
        """What only this player sees: their own answer, and where it is."""
        own: dict[str, Any] = {}
        if self.phase not in ("answering", "sorting", "reveal"):
            return own
        if me.answer is not None:
            own["your_answer"] = me.answer.text
        if self.phase == "answering":
            own["your_done"] = me.done
        if self.phase == "sorting" and self.sort is not None and me.answer is not None:
            own["your_chip"] = self.sort.chip_of(me.answer.spelling)
        if self.phase == "reveal" and self.result is not None and me.id in self.result.scores:
            own["your_score"] = _score_view(self.result.scores[me.id])
        return own

    def _result_view(self, result: hmrules.RoundResult) -> dict[str, Any]:
        """The reveal, in full: every group, every name, every score. Cells
        go in seat order, not save order: who typed first is nobody's
        business, even now."""
        seat_order = {pid: n for n, pid in enumerate(self.players)}

        def by_seat(answers: Sequence[hmrules.Answer]) -> list[dict[str, str]]:
            ordered = sorted(answers, key=lambda a: seat_order.get(a.player, len(seat_order)))
            return [{"player": a.player, "text": hmrules.tidy(a.text)} for a in ordered]

        return {
            "groups": [{"id": g.id, "label": g.label, "spellings": list(g.spellings),
                        "size": g.size, "hive": g.hive, "marked": g.marked,
                        "answers": by_seat(g.answers)}
                       for g in result.groups],
            "steps": [[g.id for g in step] for step in result.steps],
            "hive": list(result.hive),
            "struck": by_seat(result.struck),
            "scores": {pid: _score_view(score) for pid, score in result.scores.items()},
            "final": result.final,
        }


def _score_view(score: hmrules.Score) -> dict[str, Any]:
    return {"answer": score.answer, "group": score.group, "size": score.size,
            "unique": score.unique, "hive": score.hive, "multiplier": score.multiplier,
            "points": score.points, "struck": score.struck, "line": score.line}
