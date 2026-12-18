"""SHORT FUSE: the rules, and nothing else.

Pure functions and small frozen dataclasses. No room, no sockets, no clock:
every function that cares about time takes it as an argument, so a test can
play a whole round in made-up seconds and the room decides which clock is
real. Words live in `backend/sfwords.py`; the room (`backend/sfroom.py`) calls
both for every decision that is a rule rather than plumbing. The design is
`docs/SHORT_FUSE.md`; section numbers below refer to it.

**Time.** Fuses are kept on the round clock (`RoundClock`), which stops while
the round is paused. A fuse is the round time it goes off, so Pause freezes
every fuse and the stage clock at once without touching any of them, and
Resume picks up from exactly where they stopped (§6.4).

**The fuse is secret.** Nothing computed here from a fuse (`goes_off`, a
remaining time) may be put in a snapshot for any viewer (§12).
"""

from __future__ import annotations

import math
import random
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from backend import config


# --- the round clock and the stages (§6.2, §6.4) --------------------------

@dataclass(frozen=True)
class RoundClock:
    """Seconds of play since the round started, not counting pauses.

    `banked` is the play time before the current stretch; `running_since` is
    when the current stretch began, or None while paused. Pausing banks the
    stretch and resuming starts a new one at zero, so the time read at the
    moment of Resume is the very number banked at Pause: nothing is lost or
    gained to rounding, and every fuse's remaining time is kept exactly.
    """
    banked: float = 0.0
    running_since: float | None = None

    @classmethod
    def start(cls, now: float) -> RoundClock:
        return cls(banked=0.0, running_since=now)

    @property
    def running(self) -> bool:
        return self.running_since is not None

    def elapsed(self, now: float) -> float:
        if self.running_since is None:
            return self.banked
        # A clock that steps backwards never runs the round backwards.
        return self.banked + max(0.0, now - self.running_since)

    def pause(self, now: float) -> RoundClock:
        if not self.running:
            return self
        return RoundClock(banked=self.elapsed(now), running_since=None)

    def resume(self, now: float) -> RoundClock:
        if self.running:
            return self
        return RoundClock(banked=self.banked, running_since=now)


@dataclass(frozen=True)
class Stage:
    """One row of `SF_STAGES`. `mix` is the tier weights `sfwords.deal`
    takes. The stage is public; its fuse range is not shown anywhere, but
    it is no secret either, since it is in the rules."""
    index: int
    name: str
    starts: float
    fuse: tuple[float, float]
    mix: Mapping[str, float]


def stages() -> tuple[Stage, ...]:
    return tuple(
        Stage(index=i, name=config.SF_STAGE_NAMES[i], starts=starts,
              fuse=(float(lo), float(hi)), mix=dict(mix))
        for i, (starts, (lo, hi), mix) in enumerate(config.SF_STAGES)
    )


def stage_at(elapsed: float) -> Stage:
    """The stage at `elapsed` seconds of round time: the last one that has
    started. 1:30 on the dot is already Burning."""
    table = stages()
    current = table[0]
    for stage in table:
        if elapsed >= stage.starts:
            current = stage
    return current


# --- fuses (§6) -----------------------------------------------------------
# A fuse is one number: the round time at which the bomb goes off. It stays
# with the bomb as the bomb is passed (§15 Example B), and only the minimum
# hold ever moves it, always later.

def draw_fuse(stage: Stage, rng: random.Random) -> float:
    """A fuse length in seconds, uniform over the stage's range."""
    low, high = stage.fuse
    return rng.uniform(low, high)


def light(at: float, stage: Stage, rng: random.Random) -> float:
    """Light a bomb on its holder at round time `at`: the round time it goes
    off. The minimum hold applies here too, so a stage whose range dipped
    below it could never blow up a bomb as it appeared."""
    return on_arrival(at + draw_fuse(stage, rng), at)


def on_arrival(goes_off: float, at: float) -> float:
    """The minimum hold (§6.1): a bomb reaching a player at round time `at`
    cannot go off within `SF_MIN_HOLD_SECONDS`, so a fuse that would end
    sooner is pushed back to `at` + the hold. Call it on every pass, and
    when the host deals New letters (§17), with `at` the moment the holder
    gets the bomb or the letters."""
    return max(goes_off, at + config.SF_MIN_HOLD_SECONDS)


def gone_off(goes_off: float, at: float) -> bool:
    """Has the bomb gone off by round time `at`? A word arriving at or after
    that moment is too late, however small the margin (§17): the room asks
    this before it checks the word."""
    return at >= goes_off


def fuse_pace(goes_off: float, at: float) -> int:
    """Coarse ticking urgency (0..len(SF_PACE_THRESHOLDS)) for audio feedback.

    0 is steady ticking; higher numbers step up the tick tempo in the final
    seconds before detonation without exposing the fuse length or exact
    seconds remaining.
    """
    left = goes_off - at
    pace = 0
    for cutoff in config.SF_PACE_THRESHOLDS:
        if left <= cutoff:
            pace += 1
    return pace


def relight_at(boom_at: float) -> float:
    """When a bomb that went off at `boom_at` is lit again (§6.3)."""
    return boom_at + config.SF_BOOM_SECONDS


# --- bombs and the ring (§4) ----------------------------------------------
# The ring is the round's seating, a sequence of player ids; seat i is
# ring[i] and clockwise is up the indices, wrapping round.

def bomb_count(alive: int) -> int:
    """One bomb for every `SF_PLAYERS_PER_BOMB` players still in, rounded
    up: 20 alive is four bombs, 6 is one."""
    return math.ceil(max(0, alive) / config.SF_PLAYERS_PER_BOMB)


def should_relight(alive: int, other_bombs: int) -> bool:
    """After a bomb goes off: is it lit again? Only while the bombs still
    going round, not counting this one, are fewer than `bomb_count` for the
    players left. `alive` is counted after this boom's elimination, if any,
    so the bomb that takes the seventh-last player out is the one that is
    not relit."""
    return other_bombs < bomb_count(alive)


def starting_seats(seats: int, bombs: int) -> list[int]:
    """Where the round's first bombs are lit: evenly round the ring, from
    seat 0. The ring itself is shuffled, so seat 0 is nobody in particular.
    20 seats and 4 bombs: seats 0, 5, 10 and 15."""
    bombs = min(bombs, seats)
    return [i * seats // bombs for i in range(bombs)]


def next_free_seat(ring: Sequence[str], start: int, *,
                   out: Collection[str] = (), holding: Collection[str] = (),
                   reconnecting: Collection[str] = ()) -> int | None:
    """The first seat clockwise after `start` whose player is free: still
    in, not holding a bomb and not reconnecting. Everyone in between is
    skipped (§4). `start` itself is looked at last, so a bomb relit after a
    boom comes back to the same player only when nobody else is free. None
    if nobody at all is free; the room tries again when that changes.
    """
    size = len(ring)
    for step in range(1, size + 1):
        seat = (start + step) % size
        player = ring[seat]
        if player not in out and player not in holding and player not in reconnecting:
            return seat
    return None


def pass_seat(ring: Sequence[str], holder: int, *,
              out: Collection[str] = (), holding: Collection[str] = (),
              reconnecting: Collection[str] = ()) -> int:
    """Where a defused bomb goes: the next free seat clockwise from its
    holder. If nobody else is free it stays with the holder, with new
    letters (§4). Nobody ever ends up holding two bombs, because a holder is
    never free."""
    busy = set(holding) | {ring[holder]}
    seat = next_free_seat(ring, holder, out=out, holding=busy,
                          reconnecting=reconnecting)
    return holder if seat is None else seat


def is_final(alive: int) -> bool:
    """Two players and one bomb passing back and forth: the shared screen
    says it is the final (§17)."""
    return alive == 2


def everyone_away(alive: Collection[str], reconnecting: Collection[str]) -> bool:
    """Every player still in is reconnecting: the round pauses itself until
    somebody is back (§17)."""
    return bool(alive) and all(p in reconnecting for p in alive)


def gone_too_long(dropped_at: float, now: float) -> bool:
    """Gone longer than `SF_GRACE_SECONDS`: out of the round, as if their
    last heart went at that moment (§17)."""
    return now - dropped_at > config.SF_GRACE_SECONDS


# --- hearts (§8) ----------------------------------------------------------

def lose_heart(lives: int) -> int:
    return max(0, lives - 1)


def gain_heart(lives: int) -> int:
    """One heart back, never above `SF_LIVES_MAX`."""
    return min(config.SF_LIVES_MAX, lives + 1)


def is_out(lives: int) -> bool:
    """No hearts left: a Ghost for the rest of the round (§9)."""
    return lives <= 0


# --- the Spark card (§8) --------------------------------------------------

@dataclass(frozen=True)
class Spark:
    """A player's card: `SF_SPARK_SIZE` different letters, and those lit so
    far. Letters are lower case, in alphabetical order. The progress is
    public; the letters are shown only to their owner (§12)."""
    letters: tuple[str, ...]
    lit: frozenset[str] = field(default_factory=frozenset)

    @property
    def complete(self) -> bool:
        return set(self.letters) <= self.lit

    @property
    def progress(self) -> tuple[int, int]:
        """(lit, size): "6/8" on the shared screen."""
        return len(self.lit), len(self.letters)


def deal_spark(rng: random.Random,
               weights: Mapping[str, float] | None = None) -> Spark:
    """A new card: `SF_SPARK_SIZE` different letters, drawn one at a time in
    proportion to how often each letter occurs in the dictionary, never one
    of `SF_SPARK_EXCLUDE` (§8). Common letters are likelier, so most cards
    can be finished, but a card is never all vowels by rule, only by luck.

    `weights` defaults to `sfwords.letter_weights()`; a test can pass its own.
    """
    if weights is None:
        from backend import sfwords
        weights = sfwords.letter_weights()
    pool = {c: w for c, w in weights.items()
            if c not in config.SF_SPARK_EXCLUDE and w > 0}
    if len(pool) < config.SF_SPARK_SIZE:
        raise ValueError("not enough letters to deal a Spark card")
    letters: list[str] = []
    for _ in range(config.SF_SPARK_SIZE):
        names = sorted(pool)
        pick = rng.choices(names, weights=[pool[c] for c in names])[0]
        letters.append(pick)
        del pool[pick]
    return Spark(letters=tuple(sorted(letters)))


def light_spark(card: Spark, word: str) -> Spark:
    """Light every letter of the card that appears in an accepted word."""
    hits = set(word.casefold()) & set(card.letters)
    return Spark(letters=card.letters, lit=card.lit | hits)


@dataclass(frozen=True)
class SparkPlay:
    """What an accepted word did to its player's card. `completed` means the
    card was finished by this word: `lives` has had its heart back (unless
    already at `SF_LIVES_MAX`) and `card` is the new, unlit card."""
    card: Spark
    lives: int
    completed: bool


def play_spark(card: Spark, word: str, lives: int, rng: random.Random,
               weights: Mapping[str, float] | None = None) -> SparkPlay:
    """Light the card with an accepted word; a finished card earns a heart,
    up to the maximum, and a new card (§8, §15 Example D). The new card
    starts unlit: the word that finished the old one lights nothing on it."""
    lit = light_spark(card, word)
    if not lit.complete:
        return SparkPlay(card=lit, lives=lives, completed=False)
    return SparkPlay(card=deal_spark(rng, weights), lives=gain_heart(lives),
                     completed=True)


# --- Ghost bets (§9) ------------------------------------------------------

def bet_problem(ghost: str, pick: str, alive: Collection[str],
                bets: Mapping[str, str]) -> str | None:
    """Why this bet is not allowed, or None if it is. Only a Ghost bets, once
    a round, on a player still in, and a bet is never changed."""
    if ghost in alive:
        return "Only Ghosts can bet."
    if ghost in bets:
        return "Your bet is locked in."
    if pick not in alive:
        return "Pick a player who is still in."
    return None


# --- scoring (§10) --------------------------------------------------------
# `out_at` maps every player in the round to the moment they went out (a
# round time, or a tick number: anything comparable) or None for the
# survivor. Players who went out on the same tick carry the same value, and
# that is all a shared place is.

@dataclass(frozen=True)
class RoundScore:
    """One player's points for a round, kept as parts for the reveal:
    "2 out before you, Ghost bet on Ama +3"."""
    player: str
    before: int                 # players out strictly before this one
    bet_on: str | None = None   # who their Ghost bet named, if they bet
    bet_points: int = 0         # SF_GHOST_BET_POINTS if that player won

    @property
    def total(self) -> int:
        return self.before + self.bet_points


def round_winners(out_at: Mapping[str, float | None]) -> list[str]:
    """The survivor; or, if the last players all went out on the same tick,
    all of them, sharing the win (§10). Sorted."""
    standing = [p for p, t in out_at.items() if t is None]
    if standing or not out_at:
        return sorted(standing)
    last = max(t for t in out_at.values() if t is not None)
    return sorted(p for p, t in out_at.items() if t == last)


def round_points(out_at: Mapping[str, float | None],
                 bets: Mapping[str, str] | None = None) -> dict[str, RoundScore]:
    """Each player's points: one for every player who went out strictly
    before them, so a shared place shares its points, plus
    `SF_GHOST_BET_POINTS` for a Ghost bet that named a winner (§10, §15
    Example C). A bet on any of a shared win's players pays."""
    bets = bets or {}
    gone = [t for t in out_at.values() if t is not None]
    winners = set(round_winners(out_at))
    scores = {}
    for player, t in out_at.items():
        before = sum(1 for u in gone if t is None or u < t)
        pick = bets.get(player)
        paid = config.SF_GHOST_BET_POINTS if pick in winners else 0
        scores[player] = RoundScore(player=player, before=before, bet_on=pick,
                                    bet_points=paid)
    return scores


def night_winners(totals: Mapping[str, int]) -> list[str]:
    """Everybody on the top total after the night's rounds; a tie is joint
    winners (§10). Sorted."""
    if not totals:
        return []
    top = max(totals.values())
    return sorted(p for p, score in totals.items() if score == top)


# --- badges (§10) ---------------------------------------------------------

LONGEST_WORD = "LONGEST WORD"
QUICKEST = "QUICKEST"
MOST_DEFUSED = "MOST DEFUSED"


@dataclass(frozen=True)
class Play:
    """An accepted word, as the room records it. `held` is the round time
    from the bomb (or the host's New letters) reaching the player to this
    word being accepted: what QUICKEST compares."""
    player: str
    word: str
    held: float


@dataclass(frozen=True)
class Badge:
    """One end-of-round badge. `value` is the word's length for LONGEST
    WORD, `held` in seconds for QUICKEST, the number of words for MOST
    DEFUSED (whose `word` is empty). Worth no points."""
    name: str
    player: str
    word: str
    value: float


def badges(plays: Sequence[Play]) -> list[Badge]:
    """LONGEST WORD, QUICKEST and MOST DEFUSED for a round, from its accepted
    words in the order they were accepted. A tie goes to whoever got there
    first, so every badge has one holder and the reveal one name. Empty if
    nobody played a word."""
    if not plays:
        return []
    order = list(enumerate(plays))
    _, longest = min(order, key=lambda e: (-len(e[1].word), e[0]))
    _, quickest = min(order, key=lambda e: (e[1].held, e[0]))
    totals: dict[str, int] = {}
    for play in plays:
        totals[play.player] = totals.get(play.player, 0) + 1
    most = max(totals.values())
    defuser = plays[0].player
    running: dict[str, int] = {}
    for play in plays:
        running[play.player] = running.get(play.player, 0) + 1
        if running[play.player] == most:
            defuser = play.player
            break
    return [
        Badge(LONGEST_WORD, longest.player, longest.word, len(longest.word)),
        Badge(QUICKEST, quickest.player, quickest.word, quickest.held),
        Badge(MOST_DEFUSED, defuser, "", most),
    ]


# --- rate limiting (§5.1) -------------------------------------------------

_SLACK = 1e-9      # so 0.2 s at 5 a second is a whole try despite rounding


@dataclass(frozen=True)
class Bucket:
    """A token bucket for one player's tries. `tokens` None means full; `at`
    is when it was last topped up, None if never."""
    tokens: float | None = None
    at: float | None = None


def take(bucket: Bucket, now: float, rate: float | None = None,
         burst: float | None = None) -> tuple[bool, Bucket]:
    """Spend one try if the bucket has one: (allowed, the bucket after).

    The bucket holds up to `burst` tries (default `SF_TRIES_PER_SECOND`) and
    refills at `rate` a second (the same default), so a person can fire off
    a few words at once but a script settles at five a second. A refused
    try is simply dropped, with no error to the player (§5.1).
    """
    rate = config.SF_TRIES_PER_SECOND if rate is None else rate
    cap = rate if burst is None else burst
    tokens = cap if bucket.tokens is None else bucket.tokens
    if bucket.at is not None:
        tokens = min(cap, tokens + max(0.0, now - bucket.at) * rate)
    if tokens >= 1 - _SLACK:
        return True, Bucket(tokens=max(0.0, tokens - 1), at=now)
    return False, Bucket(tokens=tokens, at=now)
