"""READ THE ROOM: the rules, and nothing else.

Pure functions over plain values. No room, no sockets, no storage: those live
in `backend/rrroom.py` and `backend/rrserver.py`, and they call in here for
every decision that is a rule rather than plumbing. The design is
`docs/READ_THE_ROOM.md`; the section numbers below refer to it.

What is in here:

  * **Prompts** (§4): a Split (a question and sides A and B) or a Scale (a
    question and what 1 and 10 mean). `make_prompt` is the one gate for the
    built-in deck, a player's prompt and the host's tidy-up alike.
  * **Entries** (§5): an answer, a prediction of the room and an optional
    Double. `make_entry` is the lock-in check.
  * **Scoring** (§7): exact, in `fractions.Fraction`, rounded half up by
    `half_up` and never by Python's `round`, which sends halves to even.
  * **A whole round** (`score_round`): every player's points and line, the
    split or the average, the badges, and whose Doubles the round used.

Rulings the spec left open, as settled while building it (and written back
into the spec, §4, §6, §7.3 and §12):

  * A Scale's end labels have the same limit as a Split's sides.
  * **LONE VOICE needs at least three locked answers.** With two, a Split of
    one each or a Scale's two answers are mirror images: nobody stands out.
  * A Double is spent by locking, and a void round is one nobody locked, so a
    void round never uses a Double. That is the refund rule of §6 and §12,
    and `RoundResult.spent` is where it lives: the room charges for exactly
    the Doubles listed there.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from backend import config

SPLIT = "split"
SCALE = "scale"
KINDS = (SPLIT, SCALE)

SIDES = ("A", "B")

# The scale itself is the game, not a setting: its labels are written for 1
# and 10, and the prediction slider moves in tenths (§5).
SCALE_LOW = 1
SCALE_HIGH = 10
PREDICTION_STEP = Fraction(1, 10)

# A Double doubles. The number is the name, not a tunable (§6).
DOUBLE_FACTOR = 2

# Fewer locked answers than this and nobody is a lone voice (see above).
LONE_VOICE_MIN_ANSWERS = 3

BULLSEYE = "BULLSEYE"
MIND_READER = "MIND READER"
LONE_VOICE = "LONE VOICE"

DECK_PATH = Path(__file__).resolve().parent / "data" / "readroom_deck.json"

# A slider's float arithmetic can leave a prediction a hair off its tenth
# (6.2 + 0.1 is 6.300000000000001 in JavaScript). Within this many tenths it
# is snapped back; anything further between two tenths is refused.
_SNAP = Fraction(1, 10**6)
_DECIMAL = re.compile(r"\s*\d{1,3}(?:\.\d{1,17})?\s*")

_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven",
                 "eight", "nine", "ten", "eleven", "twelve", "thirteen",
                 "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
                 "nineteen", "twenty")


class Refused(ValueError):
    """Something a player (or the host) sent that cannot be accepted. The
    message is for them to read."""


# --- arithmetic -------------------------------------------------------------

def half_up(value: Fraction | int) -> int:
    """`value` rounded to a whole number, halves going up: 0.5 is 1, 2.5 is 3.
    Python's `round` would give 0 and 2 (§7)."""
    return math.floor(Fraction(value) + Fraction(1, 2))


def tenths_text(value: Fraction | int) -> str:
    """`value` to one decimal place, half up: 6 is "6.0", 61/10 is "6.1",
    6.25 is "6.3". For the average on the reveal and a Scale guess."""
    tenths = half_up(Fraction(value) * 10)
    sign = "-" if tenths < 0 else ""
    tenths = abs(tenths)
    return f"{sign}{tenths // 10}.{tenths % 10}"


def clean(text: object) -> str:
    """Whitespace collapsed to single spaces, and trimmed."""
    return " ".join(str(text or "").split())


# --- prompts (§4) -----------------------------------------------------------

@dataclass(frozen=True)
class Prompt:
    """One round's question. A Split uses `a` and `b`, a Scale `low` (what 1
    means) and `high` (what 10 means); the other pair stays empty.

    `tag` is the deck's own label, "family" or "spicy" (PARTY_DECK_TAGS), and
    empty for a prompt somebody wrote tonight. It is not the host's review
    tag, which lives with the room. `hide_names` is the host's Hide names
    tick (§9): the reveal shows counts, not who answered what. `id` is the
    deck's position ("deck-001"), or whatever the room keys its prompts by.
    """
    kind: str
    text: str
    a: str = ""
    b: str = ""
    low: str = ""
    high: str = ""
    tag: str = ""
    hide_names: bool = False
    id: str = ""

    def as_dict(self) -> dict[str, object]:
        """The prompt as the deck file writes it, plus `id` and
        `hide_names`. Safe for any viewer: a prompt has no author."""
        out: dict[str, object] = {"id": self.id, "kind": self.kind, "text": self.text}
        if self.kind == SPLIT:
            out.update(a=self.a, b=self.b)
        else:
            out.update(low=self.low, high=self.high)
        out.update(tag=self.tag, hide_names=self.hide_names)
        return out


def _ends(data: Mapping[str, object], kind: str) -> tuple[str, str]:
    if kind == SPLIT:
        return clean(data.get("a")), clean(data.get("b"))
    return clean(data.get("low")), clean(data.get("high"))


def prompt_problem(data: Mapping[str, object]) -> str | None:
    """Why this prompt cannot be played, or None if it can. `data` is shaped
    like a deck entry: `kind`, `text`, then `a` and `b` or `low` and `high`,
    and optionally `tag` and `hide_names`. Text is judged after `clean`."""
    if not isinstance(data, Mapping):
        return "A prompt is a question and its two sides or ends."
    kind = data.get("kind")
    if kind not in KINDS:
        return "Pick Split or Scale."
    text = clean(data.get("text"))
    if not text:
        return "Write the question first."
    if len(text) > config.RR_PROMPT_MAX:
        return f"Keep the question to {config.RR_PROMPT_MAX} characters."
    first, second = _ends(data, kind)
    what = "side" if kind == SPLIT else "label"
    if not first or not second:
        return "Fill in both sides." if kind == SPLIT else "Label both ends of the scale."
    if len(first) > config.RR_SIDE_MAX or len(second) > config.RR_SIDE_MAX:
        return f"Keep each {what} to {config.RR_SIDE_MAX} characters."
    if first.casefold() == second.casefold():
        return "The two sides say the same thing." if kind == SPLIT \
            else "The two ends say the same thing."
    tag = data.get("tag", "")
    if tag and tag not in config.PARTY_DECK_TAGS:
        return f"A deck tag is one of {', '.join(config.PARTY_DECK_TAGS)}."
    if not isinstance(data.get("hide_names", False), bool):
        return "Hide names is on or off."
    return None


def make_prompt(data: Mapping[str, object]) -> Prompt:
    """A cleaned Prompt from a deck-shaped mapping, or Refused saying what is
    wrong. Keys the kind does not use (a Scale's `a`) are ignored."""
    problem = prompt_problem(data)
    if problem:
        raise Refused(problem)
    kind = str(data["kind"])
    first, second = _ends(data, kind)
    ends = {"a": first, "b": second} if kind == SPLIT else {"low": first, "high": second}
    return Prompt(kind=kind, text=clean(data["text"]), tag=str(data.get("tag") or ""),
                  hide_names=bool(data.get("hide_names", False)),
                  id=str(data.get("id") or ""), **ends)


# --- answers, predictions and Doubles (§5, §6) -------------------------------

def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def answer_problem(kind: str, answer: object) -> str | None:
    """Why this is not an answer, or None. A Split is A or B (either case);
    a Scale a whole number from 1 to 10."""
    if kind == SPLIT:
        if isinstance(answer, str) and answer.strip().upper() in SIDES:
            return None
        return "Pick A or B."
    if _whole(answer) and SCALE_LOW <= answer <= SCALE_HIGH:
        return None
    return f"Pick a number from {SCALE_LOW} to {SCALE_HIGH}."


def _exact(value: object) -> Fraction | None:
    """`value` as a Fraction, or None. Strings must look like "6.3": an
    exponent ("1e999999999") would make Fraction build a number with a
    billion digits, which a client could use to stall the server. Floats and
    Decimals are range-checked before they are converted, for the same
    reason, and a float goes through its shortest repr, so 6.3 is exactly
    63/10 rather than the binary value nearest it."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, Fraction)):
        return Fraction(value)
    if isinstance(value, str):
        return Fraction(value.strip()) if _DECIMAL.fullmatch(value) else None
    if isinstance(value, float):
        ok = math.isfinite(value) and 0 <= value <= SCALE_HIGH + 1
        return Fraction(repr(value)) if ok else None
    if isinstance(value, Decimal):
        ok = value.is_finite() and 0 <= value <= SCALE_HIGH + 1
        return Fraction(value) if ok else None
    return None


def scale_prediction(value: object) -> Fraction | None:
    """A Scale prediction as an exact Fraction in tenths, or None if it is
    not one. Takes an int, a float, a Decimal, a Fraction or a string like
    "6.3"; a slider's 6.300000000000001 is snapped back to 63/10."""
    exact = _exact(value)
    if exact is None:
        return None
    tenths = exact / PREDICTION_STEP
    nearest = half_up(tenths)
    if abs(tenths - nearest) > _SNAP:
        return None
    snapped = nearest * PREDICTION_STEP
    return snapped if SCALE_LOW <= snapped <= SCALE_HIGH else None


def prediction_problem(kind: str, prediction: object, m: int) -> str | None:
    """Why this is not a prediction, or None. A Split predicts how many of the
    `m` cells say A, a whole number from 0 to m. A Scale predicts the average,
    from 1.0 to 10.0 in tenths."""
    if kind == SPLIT:
        if _whole(prediction) and 0 <= prediction <= m:
            return None
        return f"Predict a whole number from 0 to {m}."
    if scale_prediction(prediction) is not None:
        return None
    return f"Predict the average from {SCALE_LOW}.0 to {SCALE_HIGH}.0, to one decimal place."


def double_problem(doubled: object, left: int) -> str | None:
    """Why this Double cannot be spent, or None. `left` is how many of the
    player's RR_DOUBLES are unspent."""
    if not isinstance(doubled, bool):
        return "A Double is on or off."
    if doubled and left < 1:
        return "You have no Doubles left."
    return None


@dataclass(frozen=True)
class Entry:
    """One player's lock-in. `answer` is "A" or "B" for a Split and 1..10 for
    a Scale. `prediction` is an int (how many of m say A) for a Split and an
    exact Fraction in tenths for a Scale."""
    player: str
    answer: str | int
    prediction: int | Fraction
    doubled: bool = False


def make_entry(prompt: Prompt, m: int, player: str, answer: object,
               prediction: object, doubled: object = False,
               doubles_left: int = 0) -> Entry:
    """A canonical Entry, or Refused saying what is wrong. Both an answer and
    a prediction are needed (§5). A Double is checked against
    `doubles_left`, which defaults to none so it is never free by mistake."""
    problem = (answer_problem(prompt.kind, answer)
               or prediction_problem(prompt.kind, prediction, m)
               or double_problem(doubled, doubles_left))
    if problem:
        raise Refused(problem)
    if prompt.kind == SPLIT:
        return Entry(player=player, answer=str(answer).strip().upper(),
                     prediction=int(prediction), doubled=bool(doubled))
    return Entry(player=player, answer=int(answer),
                 prediction=scale_prediction(prediction), doubled=bool(doubled))


def prediction_text(kind: str, prediction: int | Fraction) -> str:
    """"7" for a Split, "6.3" for a Scale."""
    return str(prediction) if kind == SPLIT else tenths_text(prediction)


# --- scoring (§7) -----------------------------------------------------------

def split_counts(answers: Iterable[str]) -> dict[str, int]:
    """Heads per side, A first."""
    answers = list(answers)
    return {side: answers.count(side) for side in SIDES}


def scale_counts(answers: Iterable[int]) -> dict[int, int]:
    """Heads per number, 1 to 10: the columns of the number line (§10.1)."""
    answers = list(answers)
    return {k: answers.count(k) for k in range(SCALE_LOW, SCALE_HIGH + 1)}


def scale_average(answers: Iterable[int]) -> Fraction:
    """The exact mean of the locked answers. The reveal shows it to one
    decimal (`tenths_text`); the score uses this."""
    answers = list(answers)
    if not answers:
        raise ValueError("no answers to average")
    return Fraction(sum(answers), len(answers))


def split_distance(prediction: int, m: int, a: int, n: int) -> Fraction:
    """|p/m - a/n| x n, exact: the people the guess was out by, before
    rounding (§7.1). Shares, not counts, so a guess made on a bar of `m`
    stays fair when only `n` lock in (Example B)."""
    if m < 1 or n < 1:
        raise ValueError("a split needs at least one cell and one answer")
    return abs(Fraction(prediction, m) - Fraction(a, n)) * n


def split_off(prediction: int, m: int, a: int, n: int) -> int:
    return half_up(split_distance(prediction, m, a, n))


def scale_off(prediction: Fraction | int, average: Fraction | int) -> int:
    """|p - avg| x RR_SCALE_COST_PER_POINT, rounded half up: each half-point
    off costs one (§7.2)."""
    return half_up(abs(Fraction(prediction) - Fraction(average))
                   * config.RR_SCALE_COST_PER_POINT)


def round_points(off: int, doubled: bool = False, final: bool = False) -> int:
    """RR_MAX_POINTS less one per `off`, never below zero; RR_BULLSEYE_BONUS
    more when off is 0; then doubled for a Double and multiplied for the
    final round, both applying at once (x4, §12)."""
    points = max(0, config.RR_MAX_POINTS - off)
    if off == 0:
        points += config.RR_BULLSEYE_BONUS
    if doubled:
        points *= DOUBLE_FACTOR
    if final:
        points *= config.RR_FINAL_MULTIPLIER
    return points


def _count_words(off: int) -> str:
    return _NUMBER_WORDS[off] if off < len(_NUMBER_WORDS) else str(off)


def score_line(points: int, off: int, doubled: bool, final: bool,
               off_text: str) -> str:
    """The phone's one-liner (§10.2): "+15: bullseye", "+8: two off",
    "+32: two off, doubled, final ×2". `off_text` says how far out the guess
    was in the prompt's own terms: people for a Split, points on the scale
    for a Scale ("1.0 off")."""
    what = "bullseye" if off == 0 else f"{off_text} off"
    extras = (["doubled"] if doubled else []) \
        + ([f"final ×{config.RR_FINAL_MULTIPLIER}"] if final else [])
    return f"+{points}: " + ", ".join([what] + extras)


# --- a whole round ----------------------------------------------------------

@dataclass(frozen=True)
class Score:
    """One player's round. `off` is the whole number the points were docked
    by; `distance` is the exact gap before rounding (people for a Split,
    points on the scale for a Scale), for anyone who wants to show it.
    `badges` are names from BULLSEYE, MIND READER, LONE VOICE (§7.3).

    `answer` sits next to `player` here. On a Hide names prompt the room must
    not send the two together (§9)."""
    player: str
    answer: str | int
    prediction: int | Fraction
    off: int
    distance: Fraction
    points: int
    bullseye: bool
    doubled: bool
    badges: tuple[str, ...]
    line: str


@dataclass(frozen=True)
class RoundResult:
    """A scored round, or a void one.

    `counts` is heads per side for a Split ({"A": 7, "B": 11}) and heads per
    number for a Scale ({1: 0, 2: 1, ..., 10: 0}). `average` is exact (Scale
    only) and `average_text` its one-decimal display. `scores` is keyed by
    player, in the order the entries came in. `spent` is every player whose
    Double this round used up: the room deducts exactly these, so a void
    round, which lists none, refunds by construction (§6, §12)."""
    kind: str
    m: int
    n: int
    final: bool
    void: bool
    counts: dict
    average: Fraction | None = None
    average_text: str = ""
    scores: dict[str, Score] = field(default_factory=dict)
    spent: tuple[str, ...] = ()

    def with_badge(self, badge: str) -> list[str]:
        return [p for p, s in self.scores.items() if badge in s.badges]


def _check(entries: list[Entry], m: int, prompt: Prompt) -> None:
    """The room validated each entry at lock (`make_entry`); this only stops a
    room bug from scoring nonsense, so it raises ValueError, not Refused."""
    if m < 1:
        raise ValueError("m is at least 1: the players online at Open")
    players = [e.player for e in entries]
    if len(set(players)) != len(players):
        raise ValueError("one entry per player")
    for e in entries:
        problem = answer_problem(prompt.kind, e.answer) \
            or prediction_problem(prompt.kind, e.prediction, m)
        if problem or (prompt.kind == SPLIT and e.answer not in SIDES) \
                or not isinstance(e.doubled, bool):
            raise ValueError(f"bad entry for {e.player!r}: {problem or 'not canonical'}")


def _lone_voices(prompt: Prompt, entries: list[Entry],
                 average: Fraction | None) -> set[str]:
    """§7.3. Split: the only player on their side. Scale: the answer or
    answers furthest from the average, if at least RR_OUTLIER_GAP away. Never
    on a Hide names prompt (the badge names whose answer it was), and never
    with fewer than LONE_VOICE_MIN_ANSWERS, which also covers everybody on
    one side and a single answer."""
    if prompt.hide_names or len(entries) < LONE_VOICE_MIN_ANSWERS:
        return set()
    if prompt.kind == SPLIT:
        counts = split_counts(e.answer for e in entries)
        alone = {side for side, heads in counts.items() if heads == 1}
        return {e.player for e in entries if e.answer in alone}
    gaps = {e.player: abs(e.answer - average) for e in entries}
    widest = max(gaps.values())
    if widest < config.RR_OUTLIER_GAP:
        return set()
    return {p for p, gap in gaps.items() if gap == widest}


def score_round(entries: Iterable[Entry], m: int, prompt: Prompt,
                final: bool = False) -> RoundResult:
    """Score one closed round (§7).

    `entries` are the locks at the close, one per player, already canonical
    (`make_entry`). `m` is the players online when the host pressed Open;
    `n` is simply how many entries there are, and can exceed `m` when
    somebody came back mid-round (§12). `final` is the last round.

    Nobody locked in: the round is void, scores nothing and spends no
    Double. Otherwise every entry scores, including one whose owner has
    since gone away (§12).
    """
    entries = list(entries)
    _check(entries, m, prompt)
    n = len(entries)
    if n == 0:
        empty = split_counts(()) if prompt.kind == SPLIT else scale_counts(())
        return RoundResult(kind=prompt.kind, m=m, n=0, final=final, void=True,
                           counts=empty)

    average: Fraction | None = None
    if prompt.kind == SPLIT:
        counts: dict = split_counts(e.answer for e in entries)
        gaps = {e.player: split_distance(e.prediction, m, counts["A"], n) for e in entries}
        offs = {p: half_up(gap) for p, gap in gaps.items()}
    else:
        counts = scale_counts(e.answer for e in entries)
        average = scale_average(e.answer for e in entries)
        gaps = {e.player: abs(e.prediction - average) for e in entries}
        offs = {e.player: scale_off(e.prediction, average) for e in entries}

    points = {e.player: round_points(offs[e.player], e.doubled, final) for e in entries}

    # MIND READER: the smallest whole `off` (ties share), if anybody scored.
    best = min(offs.values())
    readers = {p for p, off in offs.items() if off == best} \
        if any(points.values()) else set()
    lone = _lone_voices(prompt, entries, average)

    scores: dict[str, Score] = {}
    for e in entries:
        off = offs[e.player]
        badges = tuple(name for name, has in ((BULLSEYE, off == 0),
                                              (MIND_READER, e.player in readers),
                                              (LONE_VOICE, e.player in lone)) if has)
        off_text = _count_words(off) if prompt.kind == SPLIT else tenths_text(gaps[e.player])
        scores[e.player] = Score(
            player=e.player, answer=e.answer, prediction=e.prediction,
            off=off, distance=gaps[e.player], points=points[e.player],
            bullseye=off == 0, doubled=e.doubled, badges=badges,
            line=score_line(points[e.player], off, e.doubled, final, off_text),
        )

    return RoundResult(
        kind=prompt.kind, m=m, n=n, final=final, void=False, counts=counts,
        average=average,
        average_text=tenths_text(average) if average is not None else "",
        scores=scores,
        spent=tuple(e.player for e in entries if e.doubled),
    )


def winners(totals: Mapping[str, int]) -> list[str]:
    """Everybody on the top total. A tie gives joint winners (§7.4)."""
    if not totals:
        return []
    top = max(totals.values())
    return sorted(p for p, score in totals.items() if score == top)


# --- the built-in deck (PARTY_GAMES.md §2.6) ---------------------------------

_DECK_KEYS = {
    SPLIT: {"kind", "text", "a", "b", "tag"},
    SCALE: {"kind", "text", "low", "high", "tag"},
}


@lru_cache(maxsize=4)
def load_deck(path: Path = DECK_PATH) -> tuple[Prompt, ...]:
    """Every built-in prompt, checked by the same `make_prompt` a player's
    prompt goes through, in file order. Ids are positions ("deck-001"), so
    add new prompts at the end. A bad entry is a ValueError naming it:
    a broken deck should stop the server at start-up, not mid-game."""
    with Path(path).open(encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, list):
        raise ValueError(f"{path}: the deck is a list of prompts")
    deck: list[Prompt] = []
    seen: set[str] = set()
    for i, item in enumerate(raw, start=1):
        where = f"{path}: prompt {i}"
        if not isinstance(item, dict) or item.get("kind") not in _DECK_KEYS:
            raise ValueError(f"{where}: kind is split or scale")
        if set(item) != _DECK_KEYS[item["kind"]]:
            raise ValueError(f"{where}: keys are {sorted(_DECK_KEYS[item['kind']])}")
        if item["tag"] not in config.PARTY_DECK_TAGS:
            raise ValueError(f"{where}: tag is one of {config.PARTY_DECK_TAGS}")
        try:
            prompt = make_prompt({**item, "id": f"deck-{i:03d}"})
        except Refused as exc:
            raise ValueError(f"{where}: {exc}") from exc
        if prompt.text.casefold() in seen:
            raise ValueError(f"{where}: the same question is in the deck twice")
        seen.add(prompt.text.casefold())
        deck.append(prompt)
    return tuple(deck)
