"""SHORT FUSE: one room, one non-playing host, a few short rounds a night.

The game is docs/SHORT_FUSE.md; section numbers below refer to it. The rules
are `backend/sfrules.py` and the words `backend/sfwords.py`; this file is the
state machine around them and the one place that decides what each viewer
may see. It is a room, deliberately not a Match, for the reasons
docs/PARTY_GAMES.md §2.1 gives, and it satisfies `partyserver.PartyRoom`.

The phases:

    lobby     players join with the code; the host sets Rounds and Hearts
    playing   a round: everybody in a shuffled ring, bombs going round,
              each burning a hidden fuse on the round clock
    paused    the same round with the round clock stopped, by the host's
              Pause or because every player still in is reconnecting
    over      one player left (or the last ones out on the same tick): the
              round's points, badges and Ghost bets, until the host's Next
    final     every round played: the standings

A boom is not a phase. Several bombs are in flight at once, so a bomb that
goes off has a beat of its own (`SF_BOOM_SECONDS`, the bomb's "boom" state)
while the others keep burning, and is then lit again for the next free
player, or not, if the bomb count has dropped (§4, §6.3).

**Time.** The room keeps no clock. Every call that cares takes `now` from
the server, and the server calls `tick(now)` ten times a second
(`SF_TICK_SECONDS`) so fuses go off on their own. Within a round everything
runs on the round clock (`sfrules.RoundClock`): a fuse is the round time it
goes off, so Pause stops one clock and every fuse and the stage stop with
it (§6.4). If the room goes unticked for longer than `SF_STALL_SECONDS` (it
was swapped out by Reset and brought back by Undo, or the server stalled),
the gap counts as a pause: nobody could have played a word in it, so no
fuse may burn in it either.

**Leaving** (§17, PARTY_GAMES.md §2.4). A dropped socket only marks the
player reconnecting: bombs pass over them until they are back, and a bomb
they hold keeps burning. When the grace period runs out (or the host
presses Mark gone) they are out of the round as if their last heart went at
that moment, and a bomb they hold moves on. They are back in for the next
round if they return. If every player still in is reconnecting, the round
pauses itself until somebody is back.

**`public()` is the security boundary** (§12). No snapshot, for any viewer,
ever carries a fuse's go-off time, its length, or anything computed from
them, such as seconds left or when a boomed bomb comes back: the round
clock is sent in whole seconds and the stage as its name, and nothing else
in a snapshot is a time. The dictionary and the prompt index never leave the
server: a snapshot holds the letters on the bombs, the words played and one
example word per boom. A player's own Spark letters and Ghost bet are in
their own snapshot only (the bets go public when the round ends). A
refused word never enters the room at all: the refusal goes back to its
sender alone, on the socket's error channel. Live typing is not in any
snapshot either: the server passes it on as an event (`typing`).
"""

from __future__ import annotations

import random
import secrets
from dataclasses import dataclass, field
from typing import Any

from backend import config, sfrules, sfwords
from backend.partyseats import Refused, Seat

LOBBY, PLAYING, PAUSED, OVER, FINAL = "lobby", "playing", "paused", "over", "final"
PHASES = (LOBBY, PLAYING, PAUSED, OVER, FINAL)
IN_ROUND = (PLAYING, PAUSED)

# Why the round clock is stopped. Either is enough; both may hold at once.
BY_HOST, ALL_AWAY = "host", "away"

# What a bomb is doing. Lit: on a holder, fuse burning. Boom: just went off,
# its beat on screen. Waiting: ready to be lit, but nobody is free for it.
LIT, BOOM, WAITING = "lit", "boom", "waiting"

# A player's part in the round, as their own phone is told.
IN, GHOST, WATCHING = "in", "ghost", "watching"

TYPING = "typing"           # the event type for live typing (§11)

# Numbers the screens need to draw their controls, from config so the server
# and the pages never disagree.
LIMITS = {
    "min_players": config.SF_MIN_PLAYERS,
    "rounds_default": config.SF_ROUNDS_DEFAULT,
    "rounds_max": config.SF_ROUNDS_MAX,
    "lives_default": config.SF_LIVES,
    "lives_min": config.SF_LIVES_MIN,
    "lives_max": config.SF_LIVES_MAX,
    "word_max": config.SF_WORD_MAX,
    "typing_hz": config.SF_TYPING_HZ,
    "bet_points": config.SF_GHOST_BET_POINTS,
    "spark_size": config.SF_SPARK_SIZE,
    "undo_seconds": config.SF_UNDO_SECONDS,
}


class WordRefused(Refused):
    """A word the rules turn down. The message is what the holder's phone
    shows under the field (§5.1); it goes to them and nobody else."""


@dataclass
class Player:
    """One seat, for the night and for the round in play."""
    seat: Seat
    connected: bool = False
    reconnecting: bool = False      # socket dropped, inside the grace period
    total: int = 0
    # This round. Reset by every new round, whether or not they are in it.
    in_round: bool = False
    lives: int = 0
    spark: sfrules.Spark | None = None
    sparks: int = 0                 # Spark cards finished this round
    out_at: int | None = None       # elimination order; equal numbers share a place
    defused: int = 0                # good words this round
    last_word: str | None = None
    booms: int = 0
    last_boom: dict[str, Any] | None = None
    tries: sfrules.Bucket = field(default_factory=sfrules.Bucket)     # words (§5.1)
    keys: sfrules.Bucket = field(default_factory=sfrules.Bucket)      # live typing (§11)

    @property
    def id(self) -> str:
        return self.seat.id

    @property
    def name(self) -> str:
        return self.seat.name

    @property
    def present(self) -> bool:
        """Here, or inside the grace period: who a new round seats."""
        return self.connected or self.reconnecting

    def clear_round(self) -> None:
        self.in_round = False
        self.lives = 0
        self.spark = None
        self.sparks = 0
        self.out_at = None
        self.defused = 0
        self.last_word = None
        self.booms = 0
        self.last_boom = None
        self.tries = sfrules.Bucket()
        self.keys = sfrules.Bucket()


@dataclass
class Bomb:
    """One bomb going round. `goes_off` and `relight` are round times and
    are secret: nothing derived from either may reach a snapshot."""
    id: int
    seat: int                       # ring index: where it is, or where it went off
    state: str = WAITING
    holder: str | None = None
    prompt: str = ""                # lower case; shown in capitals
    goes_off: float = 0.0           # SECRET
    relight: float = 0.0            # SECRET: when a boomed bomb may be lit again
    arrived: float = 0.0            # when the holder got it, or New letters (QUICKEST)
    turn: int = 0                   # one more for every holder and every New letters
    pace: int = 0                   # coarse ticking urgency 0..3 near detonation
    boom: dict[str, Any] | None = None    # the last boom, for its beat on screen
    last: bool = False              # went off as the bomb count dropped: not lit again


@dataclass
class Round:
    """Everything that lasts one round, and goes with it."""
    number: int
    ring: list[str]
    clock: sfrules.RoundClock
    bombs: list[Bomb] = field(default_factory=list)
    used: dict[str, str] = field(default_factory=dict)       # word -> who played it
    plays: list[sfrules.Play] = field(default_factory=list)
    recent: list[dict[str, str]] = field(default_factory=list)  # newest first
    bets: dict[str, str] = field(default_factory=dict)       # ghost -> pick
    paused: set[str] = field(default_factory=set)            # BY_HOST, ALL_AWAY
    stage: int = 0
    out_seq: int = 0
    result: dict[str, Any] | None = None                     # once it is over


def _bounded(value: object, low: int, high: int, default: int) -> int:
    """A saved setting, trusted only as far as its range."""
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return default
    return value


def _seconds(held: float) -> str:
    return f"{held:.1f} s"


class FuseRoom:
    """The Short Fuse room. See the module docstring before adding anything
    to `public()`."""

    def __init__(self, seats: list[Seat], *, rounds: object = config.SF_ROUNDS_DEFAULT,
                 hearts: object = config.SF_LIVES, rng: random.Random | None = None,
                 fuse_rng: random.Random | None = None) -> None:
        self.phase = LOBBY
        self.players: dict[str, Player] = {}
        self.rounds = _bounded(rounds, 1, config.SF_ROUNDS_MAX, config.SF_ROUNDS_DEFAULT)
        self.hearts = _bounded(hearts, config.SF_LIVES_MIN, config.SF_LIVES_MAX, config.SF_LIVES)
        self.round_no = 0
        self.round: Round | None = None
        self.history: list[dict[str, Any]] = []      # each finished round's winners
        # Everything random but the fuses: the ring, letters, Spark cards,
        # example words. The fuses draw from their own stream, so a test
        # can change every fuse and nothing else, and check that no
        # snapshot notices (tests/test_sf_snapshot_leaks.py).
        self.rng = rng or random.Random(secrets.randbits(64))
        self.fuse_rng = fuse_rng or random.Random(secrets.randbits(64))
        self._seen: float | None = None              # the last `now` a move or tick saw
        self._dirty = False                          # changed outside tick: say so at the next
        self.refresh(seats)

    # --- the seats (PartyRoom) --------------------------------------------

    def refresh(self, seats: list[Seat]) -> None:
        """Who holds a seat. Lobby only: the roster freezes at the start."""
        if self.phase != LOBBY:
            return
        present = {seat.id for seat in seats}
        for gone in [pid for pid in self.players if pid not in present]:
            del self.players[gone]
        for seat in seats:
            player = self.players.get(seat.id)
            if player is None:
                self.players[seat.id] = Player(seat=seat)
            else:
                player.seat = seat

    def on_connect(self, seat_id: str) -> None:
        """Back. Out of this round if the grace period already took them,
        but in the next one."""
        player = self.players.get(seat_id)
        if player is not None:
            player.connected = True
            player.reconnecting = False

    def on_drop(self, seat_id: str) -> None:
        """Their socket closed. Bombs pass over them until they are back; a
        bomb they hold keeps burning (§17)."""
        player = self.players.get(seat_id)
        if player is not None and player.connected:
            player.reconnecting = True

    def on_disconnect(self, seat_id: str) -> None:
        """Gone past the grace period, or marked gone: out of the round, as
        if their last heart went now (§17). A bomb they hold moves on at the
        next tick, which also decides whether the round is over."""
        player = self.players.get(seat_id)
        if player is None:
            return
        player.connected = False
        player.reconnecting = False
        rnd = self.round
        if self.phase in IN_ROUND and rnd is not None and player.in_round \
                and player.out_at is None:
            player.lives = 0
            rnd.out_seq += 1
            player.out_at = rnd.out_seq
            self._dirty = True

    # --- queries ----------------------------------------------------------

    def present(self) -> list[str]:
        """Who a round would seat now, in joining order."""
        return [p.id for p in self.players.values() if p.present]

    def alive(self) -> list[str]:
        """Still in the round, in seat order."""
        rnd = self.round
        if rnd is None:
            return []
        return [pid for pid in rnd.ring if self.players[pid].out_at is None]

    def _out(self) -> set[str]:
        rnd = self.round
        return {pid for pid in rnd.ring if self.players[pid].out_at is not None} if rnd else set()

    def _reconnecting(self) -> set[str]:
        return {p.id for p in self.players.values() if p.reconnecting}

    def _lit(self) -> list[Bomb]:
        return [b for b in self.round.bombs if b.state == LIT] if self.round else []

    def _holders(self, but: Bomb | None = None) -> set[str]:
        return {b.holder for b in self._lit() if b is not but and b.holder}

    def bomb_of(self, seat_id: str) -> Bomb | None:
        """The bomb this player holds, if any. Never more than one (§4)."""
        return next((b for b in self._lit() if b.holder == seat_id), None)

    def _going(self, but: Bomb) -> int:
        """Bombs still going round besides `but`: not the ones done for."""
        return sum(1 for b in self.round.bombs if b is not but and not b.last)

    def _name(self, seat_id: str | None) -> str:
        player = self.players.get(seat_id or "")
        return player.name if player else "Somebody"

    # --- the clock --------------------------------------------------------

    def _catch_up(self, now: float) -> None:
        """Every move and tick passes through here first. A gap longer than
        `SF_STALL_SECONDS` since the last one counts as a pause (module
        docstring)."""
        rnd = self.round
        last, self._seen = self._seen, now
        if rnd is not None and rnd.clock.running and last is not None \
                and now - last > config.SF_STALL_SECONDS:
            rnd.clock = rnd.clock.pause(last).resume(now)

    def _elapsed(self, now: float) -> float:
        return self.round.clock.elapsed(now)

    def _stop(self, why: str, now: float) -> None:
        rnd = self.round
        rnd.paused.add(why)
        rnd.clock = rnd.clock.pause(now)
        self.phase = PAUSED

    def _go(self, why: str, now: float) -> None:
        rnd = self.round
        rnd.paused.discard(why)
        if not rnd.paused:
            rnd.clock = rnd.clock.resume(now)
            self.phase = PLAYING

    # --- the host's steps -------------------------------------------------

    def set_rounds(self, rounds: int) -> None:
        if self.phase != LOBBY:
            raise Refused("Rounds are set in the lobby.")
        self.rounds = rounds

    def set_hearts(self, hearts: int) -> None:
        if self.phase != LOBBY:
            raise Refused("Hearts are set in the lobby.")
        self.hearts = hearts

    def start(self, now: float) -> None:
        """Start the night's first round. The roster freezes here."""
        if self.phase != LOBBY:
            raise Refused("The game has started.")
        self._need_players()
        self.round_no = 0
        self._begin(now)

    def next_round(self, now: float) -> None:
        """After a round: the next one in a new ring, or the final standings."""
        if self.phase != OVER:
            raise Refused("Finish this round first.")
        if self.round_no >= self.rounds:
            self.phase = FINAL
            self.round = None
            for player in self.players.values():
                player.clear_round()
            return
        self._need_players()
        self._begin(now)

    def _need_players(self) -> None:
        if len(self.present()) < config.SF_MIN_PLAYERS:
            raise Refused(f"You need at least {config.SF_MIN_PLAYERS} players here to play a round.")

    def pause(self, now: float) -> None:
        """Every fuse, the stage clock and all input freeze (§6.4)."""
        self._catch_up(now)
        if self.phase not in IN_ROUND:
            raise Refused("There's no round to pause.")
        if BY_HOST in self.round.paused:
            raise Refused("The round is already paused.")
        self._stop(BY_HOST, now)

    def resume(self, now: float) -> None:
        """Start the fuses again from exactly where they stopped. If every
        player still in is away, the round stays paused until one is back."""
        self._catch_up(now)
        if self.phase != PAUSED or BY_HOST not in self.round.paused:
            raise Refused("The round isn't paused.")
        self._go(BY_HOST, now)

    def new_letters(self, bomb_id: object, now: float) -> None:
        """Fresh letters for a bomb whose prompt is unfair, and a fresh
        minimum hold for its holder (§17). Not a way out of a fuse that has
        already run: that bomb has gone off."""
        self._catch_up(now)
        if self.phase not in IN_ROUND:
            raise Refused("There's no round on.")
        bomb = next((b for b in self._lit() if b.id == bomb_id and not isinstance(bomb_id, bool)),
                    None)
        if bomb is None:
            raise Refused("That bomb isn't lit.")
        at = self._elapsed(now)
        if sfrules.gone_off(bomb.goes_off, at):
            raise Refused("Too late: it went off.")
        self._deal(bomb, at)
        bomb.goes_off = sfrules.on_arrival(bomb.goes_off, at)
        bomb.pace = sfrules.fuse_pace(bomb.goes_off, at)

    # --- the players' moves -----------------------------------------------

    def play(self, seat_id: str, text: object, now: float) -> bool:
        """A word for the bomb this player holds. True if it was accepted
        and the bomb moved on. False if the rate limit dropped it, which the
        player is not told (§5.1). Anything else is a WordRefused."""
        player = self.players.get(seat_id)
        if player is None or self.round is None or self.phase not in IN_ROUND:
            raise Refused("There's no round on.")
        self._catch_up(now)
        allowed, player.tries = sfrules.take(player.tries, now)
        if not allowed:
            return False
        if self.phase == PAUSED:
            raise WordRefused("Paused. Hold that thought.")
        bomb = self.bomb_of(seat_id)
        if bomb is None:
            raise WordRefused("Wait for a bomb.")
        at = self._elapsed(now)
        if sfrules.gone_off(bomb.goes_off, at):
            # Even by a hair: the server's clock is the only clock (§17).
            # The next tick makes it go off.
            raise WordRefused("Too late: it went off.")
        word = sfwords.normalise(text) if isinstance(text, str) else ""
        if len(word) > config.SF_WORD_MAX:
            raise WordRefused(sfwords.refusal_text(sfwords.UNKNOWN))
        code = sfwords.check(word, bomb.prompt, self.round.used)
        if code is not None:
            first = self.round.used.get(word)
            who = "You" if first == seat_id else self._name(first)
            raise WordRefused(sfwords.refusal_text(code, bomb.prompt, who))
        self._accept(player, bomb, word, at)
        return True

    def typing(self, seat_id: str, text: object, now: float) -> dict[str, Any] | None:
        """What a holder has in their field, for everybody to watch (§11):
        the event to pass on, or None to drop it. Never checked against the
        dictionary and never stored."""
        player = self.players.get(seat_id)
        if player is None or self.phase != PLAYING:
            return None
        bomb = self.bomb_of(seat_id)
        if bomb is None or not isinstance(text, str):
            return None
        allowed, player.keys = sfrules.take(player.keys, now, rate=config.SF_TYPING_HZ)
        if not allowed:
            return None
        shown = "".join(ch for ch in text if ch.isprintable() and not ch.isspace())
        return {"type": TYPING, "bomb": bomb.id, "turn": bomb.turn, "player": seat_id,
                "text": shown[:config.SF_WORD_MAX]}

    def bet(self, seat_id: str, pick: object, now: float) -> None:
        """A Ghost's one bet on the survivor (§9). Final once made."""
        player = self.players.get(seat_id)
        rnd = self.round
        if player is None or rnd is None or self.phase not in IN_ROUND:
            raise Refused("Bets are for a round in play.")
        self._catch_up(now)
        if self.phase == PAUSED:
            raise Refused("Paused. Bet when it's back on.")
        if not player.in_round:
            raise Refused("You're sitting this round out.")
        if not isinstance(pick, str):
            raise Refused("Pick a player who is still in.")
        problem = sfrules.bet_problem(seat_id, pick, set(self.alive()), rnd.bets)
        if problem:
            raise Refused(problem)
        rnd.bets[seat_id] = pick

    # --- the round --------------------------------------------------------

    def _begin(self, now: float) -> None:
        """A new round: everybody here in a fresh random ring, full hearts,
        a fresh Spark card each, and the bombs lit evenly round the ring."""
        ring = self.present()
        self.rng.shuffle(ring)
        self.round_no += 1
        for player in self.players.values():
            player.clear_round()
        for pid in ring:
            player = self.players[pid]
            player.in_round = True
            player.lives = self.hearts
            player.spark = sfrules.deal_spark(self.rng)
        self.round = rnd = Round(number=self.round_no, ring=ring,
                                 clock=sfrules.RoundClock.start(now))
        self._seen = now
        self.phase = PLAYING
        count = sfrules.bomb_count(len(ring))
        for i, seat in enumerate(sfrules.starting_seats(len(ring), count)):
            # Seat `seat` itself first, then onwards, if its player is away.
            bomb = Bomb(id=i + 1, seat=(seat - 1) % len(ring))
            rnd.bombs.append(bomb)
            self._relight(bomb, 0.0)

    def _deal(self, bomb: Bomb, at: float) -> None:
        """New letters on a bomb: never the ones on any bomb now, its own
        included (§7)."""
        avoid = [b.prompt for b in self._lit()]
        bomb.prompt = sfwords.deal(sfrules.stage_at(at).mix, self.rng, avoid=avoid)
        bomb.arrived = at
        bomb.turn += 1

    def _hand_to(self, bomb: Bomb, seat: int, at: float) -> None:
        """A bomb moves to `seat` with its fuse, new letters and the
        minimum hold (§4, §6.1)."""
        bomb.seat = seat
        bomb.holder = self.round.ring[seat]
        self._deal(bomb, at)
        bomb.goes_off = sfrules.on_arrival(bomb.goes_off, at)
        bomb.pace = sfrules.fuse_pace(bomb.goes_off, at)

    def _relight(self, bomb: Bomb, at: float) -> bool:
        """Light a bomb for the next free player clockwise from its seat,
        with a new fuse (§6.3). False if nobody is free: it waits."""
        rnd = self.round
        seat = sfrules.next_free_seat(rnd.ring, bomb.seat, out=self._out(),
                                      holding=self._holders(), reconnecting=self._reconnecting())
        if seat is None:
            bomb.state = WAITING
            bomb.pace = 0
            bomb.relight = at
            return False
        bomb.state = LIT
        bomb.seat = seat
        bomb.holder = rnd.ring[seat]
        bomb.boom = None
        self._deal(bomb, at)
        bomb.goes_off = sfrules.light(at, sfrules.stage_at(at), self.fuse_rng)
        bomb.pace = sfrules.fuse_pace(bomb.goes_off, at)
        return True

    def _accept(self, player: Player, bomb: Bomb, word: str, at: float) -> None:
        """A good word: it is the player's, it lights their Spark card, and
        the bomb jumps to the next free player (§2, §8)."""
        rnd = self.round
        rnd.used[word] = player.id
        rnd.plays.append(sfrules.Play(player.id, word, held=at - bomb.arrived))
        rnd.recent.insert(0, {"player": player.id, "word": word.upper()})
        del rnd.recent[config.SF_RECENT_WORDS:]
        player.defused += 1
        player.last_word = word.upper()
        spark = sfrules.play_spark(player.spark, word, player.lives, self.rng)
        player.spark, player.lives = spark.card, spark.lives
        if spark.completed:
            player.sparks += 1
        seat = sfrules.pass_seat(rnd.ring, bomb.seat, out=self._out(),
                                 holding=self._holders(but=bomb),
                                 reconnecting=self._reconnecting())
        self._hand_to(bomb, seat, at)

    def _booms(self, at: float) -> bool:
        """Every fuse that has run out goes off, all on one tick: the
        holders lose a heart together and, if it was their last, share a
        place (§10). Then each bomb is marked to come back, or not if the
        count has dropped (§4)."""
        rnd = self.round
        due = sorted((b for b in self._lit() if sfrules.gone_off(b.goes_off, at)),
                     key=lambda b: b.id)
        if not due:
            return False
        rnd.out_seq += 1
        for bomb in due:
            player = self.players[bomb.holder]
            player.lives = sfrules.lose_heart(player.lives)
            out = sfrules.is_out(player.lives)
            if out:
                player.out_at = rnd.out_seq
            example = sfwords.example(bomb.prompt, rnd.used, self.rng)
            bomb.boom = {"player": player.id, "letters": bomb.prompt.upper(),
                         "example": example.upper() if example else None, "out": out}
            player.booms += 1
            player.last_boom = dict(bomb.boom)
            bomb.state, bomb.holder, bomb.prompt, bomb.pace = BOOM, None, "", 0
            bomb.relight = sfrules.relight_at(at)
        alive = len(self.alive())
        for bomb in due:
            if not sfrules.should_relight(alive, self._going(but=bomb)):
                bomb.last = True
        return True

    def _rehome(self, at: float) -> bool:
        """A bomb held by somebody who has left the round moves on, unless
        the bomb count has dropped with them (§17)."""
        changed = False
        alive = len(self.alive())
        for bomb in [b for b in self._lit() if self.players[b.holder].out_at is not None]:
            changed = True
            if not sfrules.should_relight(alive, self._going(but=bomb)):
                self.round.bombs.remove(bomb)
                continue
            seat = sfrules.next_free_seat(self.round.ring, bomb.seat, out=self._out(),
                                          holding=self._holders(but=bomb),
                                          reconnecting=self._reconnecting())
            if seat is None:
                bomb.state, bomb.holder, bomb.prompt, bomb.pace, bomb.relight = WAITING, None, "", 0, at
            else:
                self._hand_to(bomb, seat, at)
        return changed

    def _relights(self, at: float) -> bool:
        """Boomed bombs whose beat is over, and bombs waiting for a free
        player: lit again, or gone for good if the count has dropped."""
        changed = False
        alive = len(self.alive())
        for bomb in [b for b in self.round.bombs if b.state in (BOOM, WAITING)]:
            if at < bomb.relight:
                continue
            if bomb.last or not sfrules.should_relight(alive, self._going(but=bomb)):
                self.round.bombs.remove(bomb)
                changed = True
                continue
            was = bomb.state
            changed = self._relight(bomb, at) or was != bomb.state or changed
        return changed

    def _away(self, now: float) -> bool:
        """Pause while every player still in is reconnecting; carry on when
        one is back (§17)."""
        rnd = self.round
        away = sfrules.everyone_away(self.alive(), self._reconnecting())
        if away and ALL_AWAY not in rnd.paused:
            self._stop(ALL_AWAY, now)
            return True
        if not away and ALL_AWAY in rnd.paused:
            self._go(ALL_AWAY, now)
            return True
        return False

    def _finish(self, now: float) -> None:
        """One player left, or none: score the round (§10)."""
        rnd = self.round
        rnd.clock = rnd.clock.pause(now)
        out_at = {pid: self.players[pid].out_at for pid in rnd.ring}
        scores = sfrules.round_points(out_at, rnd.bets)
        winners = sfrules.round_winners(out_at)
        for pid, score in scores.items():
            self.players[pid].total += score.total
        lines = sorted(scores.values(), key=lambda s: (-s.total, self._name(s.player)))
        rnd.result = {
            "winners": winners,
            "scores": [{"player": s.player, "before": s.before, "bet_on": s.bet_on,
                        "bet_points": s.bet_points, "points": s.total} for s in lines],
            "badges": [self._badge(b) for b in sfrules.badges(rnd.plays)],
            "bets": [{"ghost": g, "pick": p, "won": p in winners}
                     for g, p in sorted(rnd.bets.items(), key=lambda gp: self._name(gp[0]))],
            "booms": [dict(b.boom) for b in rnd.bombs if b.state == BOOM and b.boom],
        }
        rnd.bombs = []
        self.history.append({"round": rnd.number, "winners": winners})
        self.phase = OVER

    @staticmethod
    def _badge(badge: sfrules.Badge) -> dict[str, Any]:
        if badge.name == sfrules.LONGEST_WORD:
            detail = f"{int(badge.value)} letters"
        elif badge.name == sfrules.QUICKEST:
            detail = _seconds(badge.value)
        else:
            detail = f"{int(badge.value)} word{'' if badge.value == 1 else 's'}"
        return {"name": badge.name, "player": badge.player, "word": badge.word.upper(),
                "detail": detail}

    def tick(self, now: float) -> bool:
        """Let the round clock run: fuses go off, boomed bombs come back,
        players who left hand their bombs on, the stage moves, the round
        pauses itself or ends. True if anything anybody sees changed."""
        changed, self._dirty = self._dirty, False
        rnd = self.round
        if self.phase not in IN_ROUND or rnd is None:
            return changed
        self._catch_up(now)
        changed = self._away(now) or changed
        at = self._elapsed(now)
        stage = sfrules.stage_at(at).index
        if stage != rnd.stage:
            rnd.stage = stage
            changed = True
        changed = self._booms(at) or changed
        changed = self._rehome(at) or changed
        if len(self.alive()) <= 1:
            self._finish(now)
            return True
        changed = self._relights(at) or changed
        return self._paces(at) or changed

    def _paces(self, at: float) -> bool:
        """Update each lit bomb's coarse ticking urgency (0..3) so clients
        speed up the tick right before boom without ever getting the fuse."""
        changed = False
        for bomb in self._lit():
            pace = sfrules.fuse_pace(bomb.goes_off, at)
            if pace != bomb.pace:
                bomb.pace = pace
                changed = True
        return changed

    # --- what each viewer sees --------------------------------------------

    def public(self, viewer: str | None, now: float) -> dict[str, Any]:
        """One viewer's snapshot: a seat id, or None for the host's shared
        screen, which sees what any player sees and no more. Read the module
        docstring before adding anything here."""
        rnd = self.round
        view: dict[str, Any] = {
            "phase": self.phase,
            "round": self.round_no,
            "rounds": self.rounds,
            "hearts": self.hearts,
            "players": [self._card(p) for p in self.players.values()],
            "here": sum(1 for p in self.players.values() if p.connected),
            "past": [dict(h) for h in self.history],
            "limits": LIMITS,
        }
        if self.phase == LOBBY:
            view["min_players"] = config.SF_MIN_PLAYERS
            view["can_start"] = len(self.present()) >= config.SF_MIN_PLAYERS
        if rnd is not None:
            view.update(self._round_view(rnd, now))
        if self.phase == FINAL:
            totals = {p.id: p.total for p in self.players.values()}
            view["winners"] = sfrules.night_winners(totals)
            view["standings"] = [{"id": p.id, "name": p.name, "total": p.total}
                                 for p in sorted(self.players.values(),
                                                 key=lambda p: (-p.total, p.name))]
        me = self.players.get(viewer or "")
        if me is not None:
            view["me"] = self._mine(me)
        return view

    def _card(self, player: Player) -> dict[str, Any]:
        """What everybody may know about a player (§12)."""
        card = {"id": player.id, "name": player.name, "connected": player.connected,
                "reconnecting": player.reconnecting, "total": player.total}
        if self.round is not None:
            bomb = self.bomb_of(player.id)
            lit, size = player.spark.progress if player.spark else (0, config.SF_SPARK_SIZE)
            card.update({"in_round": player.in_round, "lives": player.lives,
                         "out": player.in_round and player.out_at is not None,
                         "spark": [lit, size], "defused": player.defused,
                         "holding": bomb.id if bomb else None})
        return card

    def _round_view(self, rnd: Round, now: float) -> dict[str, Any]:
        at = self._elapsed(now)
        stage = sfrules.stage_at(at)
        table = sfrules.stages()
        following = table[stage.index + 1] if stage.index + 1 < len(table) else None
        alive = self.alive()
        view: dict[str, Any] = {
            "ring": list(rnd.ring),
            "bombs": [self._bomb_view(b) for b in rnd.bombs],
            # The round clock, in whole seconds: public, and not a fuse.
            "clock": {"seconds": int(at), "running": rnd.clock.running},
            "stage": {"index": stage.index, "name": stage.name,
                      "next": following.name if following else None,
                      "next_at": int(following.starts) if following else None},
            "paused": (BY_HOST if BY_HOST in rnd.paused
                       else ALL_AWAY if ALL_AWAY in rnd.paused else None),
            "alive": len(alive),
            "seated": len(rnd.ring),
            "final_two": self.phase in IN_ROUND and sfrules.is_final(len(alive)),
            "recent": [dict(r) for r in rnd.recent],
        }
        if rnd.result is not None:
            view["result"] = rnd.result
        return view

    @staticmethod
    def _bomb_view(bomb: Bomb) -> dict[str, Any]:
        """A bomb as anybody sees it: where, whose, which letters. Never its
        fuse, nor when it comes back after a boom."""
        return {"id": bomb.id, "seat": bomb.seat, "state": bomb.state, "holder": bomb.holder,
                "letters": bomb.prompt.upper() if bomb.state == LIT else None,
                "turn": bomb.turn, "pace": bomb.pace if bomb.state == LIT else 0,
                "last": bomb.last,
                "boom": dict(bomb.boom) if bomb.state == BOOM and bomb.boom else None}

    def _mine(self, player: Player) -> dict[str, Any]:
        """What only this player sees: their Spark letters, their bet (§12),
        and a few things worked out for their phone."""
        rnd = self.round
        if rnd is None:
            return {"status": None}
        status = (WATCHING if not player.in_round
                  else GHOST if player.out_at is not None else IN)
        bomb = self.bomb_of(player.id)
        mine: dict[str, Any] = {
            "status": status,
            "lives": player.lives,
            "spark": ({"letters": [c.upper() for c in player.spark.letters],
                       "lit": sorted(c.upper() for c in player.spark.lit)}
                      if player.spark else None),
            "sparks": player.sparks,
            "holding": bomb.id if bomb else None,
            "letters": bomb.prompt.upper() if bomb else None,
            "turn": bomb.turn if bomb else None,
            "nearest": self._nearest(player.id) if status == IN and bomb is None else None,
            "defused": player.defused,
            "last_word": player.last_word,
            "booms": player.booms,
            "last_boom": dict(player.last_boom) if player.last_boom else None,
            "bet": rnd.bets.get(player.id),
            "can_bet": (status == GHOST and self.phase in IN_ROUND
                        and player.id not in rnd.bets),
        }
        return mine

    def _nearest(self, seat_id: str) -> int | None:
        """How many passes the closest bomb is from this player: 1 means
        they are next (§13.1). Counts the players a bomb would stop at on
        the way, skipping the out, the reconnecting and other holders, as a
        pass does. A boomed bomb counts from where it went off."""
        rnd = self.round
        size = len(rnd.ring)
        me = rnd.ring.index(seat_id)
        skip = self._out() | self._reconnecting() | self._holders()
        best = None
        for bomb in rnd.bombs:
            if bomb.last:
                continue
            steps = 0
            for k in range(1, size + 1):
                seat = (bomb.seat + k) % size
                if seat == me:
                    steps += 1
                    break
                if rnd.ring[seat] not in skip:
                    steps += 1
            best = steps if best is None else min(best, steps)
        return best
