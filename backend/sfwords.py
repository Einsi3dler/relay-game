"""SHORT FUSE: the words. What counts, what is dealt, what is suggested.

Pure functions over the shared dictionary (backend/wordlist.py). No room, no
clock, no sockets: the room asks in here whether a word is good, which
letters to deal next, and what the holder could have played. The design is
`docs/SHORT_FUSE.md`; section numbers below refer to it.

**Server-side only.** Nothing here may reach a client in bulk: not the
dictionary, not the prompt index, not a prompt's solution count. A phone that
knew them could play for its owner (§12). The room sends one prompt, one
refusal or one example word at a time.

The playable words are the dictionary minus the block list. Nothing in this
module deals, accepts or suggests a blocked word, and no prompt is itself a
blocked word (§5.2). That set is never built as a copy: a second frozenset of
170,000 words would double the dictionary's memory for no gain, so every
lookup asks `wordlist.words()` and `wordlist.blocked()` in turn.

The prompt index (§7) is built once, on first use, in about half a second
and well under a megabyte on top of the dictionary itself. Call `load()` at
startup so the first round does not pay for it.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain
from string import ascii_lowercase

from backend import config, wordlist

EASY, MEDIUM, HARD = "easy", "medium", "hard"
TIERS = (EASY, MEDIUM, HARD)


# --- what counts (§5.1) ---------------------------------------------------
# A refusal is a code, so the room can log and test it, and the phone shows
# REFUSAL_TEXT. The codes are checked in this order, which is the spec's: a
# word that fails two rules gets the first ("bra" against ARB is "Needs ARB",
# not "Longer than the letters").

LETTERS = "letters"        # not letters a to z only
MISSING = "missing"        # the prompt's letters are not in it, side by side
SHORT = "short"            # not longer than the prompt
UNKNOWN = "unknown"        # not in the dictionary
PLAYED = "played"          # somebody played it this round
BLOCKED = "blocked"        # on the block list

REFUSALS = (LETTERS, MISSING, SHORT, UNKNOWN, PLAYED, BLOCKED)

REFUSAL_TEXT = {
    LETTERS: "Letters only",
    MISSING: "Needs {prompt} in it",
    SHORT: "Longer than the letters, please",
    UNKNOWN: "Not in the dictionary",
    PLAYED: "{player} already played that",
    BLOCKED: "Pick another word",
}


def normalise(text: str) -> str:
    """The form a word is checked and remembered in: case-folded, with the
    space a phone keyboard leaves at the end trimmed. Spaces inside a word
    stay, so `check` can refuse them."""
    return text.strip().casefold()


def check(word: str, prompt: str, used: Collection[str]) -> str | None:
    """None if `word` is a good answer to `prompt`, else the refusal code.

    Case does not matter, for the word or the prompt. `used` is every word
    played this round, in `normalise`d form; a dict from word to player works
    as well as a set, and lets the room fill in REFUSAL_TEXT[PLAYED].
    """
    text = normalise(word)
    letters = normalise(prompt)
    if not text or not (text.isascii() and text.isalpha()):
        return LETTERS
    if letters not in text:
        return MISSING
    if len(text) <= len(letters):
        return SHORT
    if text not in wordlist.words():
        return UNKNOWN
    if text in used:
        return PLAYED
    if text in wordlist.blocked():
        return BLOCKED
    return None


def refusal_text(code: str, prompt: str = "", player: str = "") -> str:
    """What the phone shows for a refusal (§5.1). `player` is who played the
    word first, for PLAYED; the prompt is shown in capitals, as on the bomb."""
    return REFUSAL_TEXT[code].format(prompt=prompt.upper(),
                                     player=player or "Somebody")


# --- the prompt index (§7) ------------------------------------------------

@dataclass(frozen=True)
class PromptIndex:
    """Every prompt that may be dealt, and how hard it is.

    `counts` maps each prompt to the number of playable words containing it.
    `tiers` maps EASY, MEDIUM and HARD to their prompts, most solutions
    first, and `tier_by_prompt` is the same the other way round. All are
    server-side only (§12).
    """
    counts: Mapping[str, int]
    tiers: Mapping[str, tuple[str, ...]]
    tier_by_prompt: Mapping[str, str]

    def tier_of(self, prompt: str) -> str | None:
        return self.tier_by_prompt.get(normalise(prompt))


def _playable(words: Iterable[str], blocked: Collection[str]) -> Iterable[str]:
    return (w for w in words if w not in blocked)


def build_index(words: Iterable[str], blocked: Collection[str],
                lengths: Iterable[int] = config.SF_PROMPT_LENGTHS,
                min_solutions: int = config.SF_PROMPT_MIN_SOLUTIONS) -> PromptIndex:
    """Count, for every run of `lengths` letters, the playable words
    containing it; keep the runs with at least `min_solutions`, and cut them
    into three tiers by rank.

    Each word counts once per run however often the run appears in it, so a
    count is the number of different answers. A run that is itself blocked
    is dropped whatever its count: it would sit on the shared screen.

    The tiers are cut by **rank**, not by fixed counts, so they stay thirds
    whatever word list is loaded (§7). Ties in count are ordered
    alphabetically so the cut is the same on every machine.
    """
    lengths = tuple(lengths)
    counts = Counter(chain.from_iterable(
        {w[i:i + n] for n in lengths for i in range(len(w) - n + 1)}
        for w in _playable(words, blocked)
    ))
    kept = {p: c for p, c in counts.items()
            if c >= min_solutions and p not in blocked}
    ranked = sorted(kept, key=lambda p: (-kept[p], p))
    size = len(ranked)
    cuts = [i * size // 3 for i in range(4)]
    tiers = {t: tuple(ranked[cuts[i]:cuts[i + 1]]) for i, t in enumerate(TIERS)}
    tier_by_prompt = {p: t for t, prompts in tiers.items() for p in prompts}
    return PromptIndex(counts=kept, tiers=tiers, tier_by_prompt=tier_by_prompt)


@lru_cache(maxsize=1)
def index() -> PromptIndex:
    """The prompt index for the real dictionary, built on first use."""
    return build_index(wordlist.words(), wordlist.blocked())


@lru_cache(maxsize=1)
def _by_length() -> tuple[tuple[str, ...], ...]:
    """Playable words grouped by length, each group sorted: entry n holds the
    words of n letters. `example` walks it shortest first and stops at the
    first length with an answer, so a boom costs a few thousand substring
    tests instead of 170,000. It holds references to the dictionary's own
    strings, about 1.4 MB of pointers."""
    groups: dict[int, list[str]] = {}
    for w in _playable(wordlist.words(), wordlist.blocked()):
        groups.setdefault(len(w), []).append(w)
    longest = max(groups, default=0)
    return tuple(tuple(sorted(groups.get(n, ()))) for n in range(longest + 1))


@lru_cache(maxsize=1)
def letter_weights() -> Mapping[str, int]:
    """How often each letter a to z occurs across the playable words. The
    Spark card is dealt in these proportions (§8, backend/sfrules.py)."""
    text = "".join(_playable(wordlist.words(), wordlist.blocked()))
    return {c: text.count(c) for c in ascii_lowercase}


def load() -> PromptIndex:
    """Build everything this module caches, now rather than mid-round."""
    _by_length()
    letter_weights()
    return index()


def solutions(prompt: str) -> int:
    """How many playable words contain `prompt`, if it is a dealable prompt;
    0 otherwise. Server-side only."""
    return index().counts.get(normalise(prompt), 0)


def tier_of(prompt: str) -> str | None:
    """EASY, MEDIUM or HARD for a dealable prompt; None otherwise."""
    return index().tier_of(prompt)


# --- dealing (§7) ---------------------------------------------------------

def deal(mix: Mapping[str, float], rng: random.Random,
         avoid: Collection[str] = ()) -> str:
    """New letters for a bomb, in lower case.

    `mix` is the stage's tier weights (the third field of a `SF_STAGES`
    entry, or `sfrules.Stage.mix`): {"easy": 0.5, "medium": 0.5} picks a tier
    by those weights, then a prompt uniformly from it. `avoid` is every
    prompt showing on a bomb right now, so the same letters never sit on two
    bombs at once (§7). Pass the bomb's own old prompt too, so that "new
    letters" are new.

    If the drawn tier has nothing left once `avoid` is taken out (it never
    does with a real dictionary; a tier has over a thousand prompts), the
    other tiers of the mix are tried, then every tier.
    """
    tiers = index().tiers
    names = [t for t, weight in mix.items() if weight > 0]
    unknown = [t for t in names if t not in tiers]
    if not names or unknown:
        raise ValueError(f"a mix needs weights over {TIERS}, got {dict(mix)}")
    avoid = {normalise(p) for p in avoid}
    first = rng.choices(names, weights=[mix[t] for t in names])[0]
    for tier in [first] + [t for t in names if t != first] + list(TIERS):
        pool = [p for p in tiers[tier] if p not in avoid]
        if pool:
            return rng.choice(pool)
    raise ValueError("every prompt is in use")


# --- the word they could have played (§6.3) -------------------------------

def example(prompt: str, used: Collection[str], rng: random.Random) -> str | None:
    """The shortest playable word containing `prompt` that nobody has played
    this round, ties broken by `rng`: "PL: you could have played PLY."

    Only words longer than the prompt count, as in `check`, so ARB is never
    the example for ARB. Blocked words are never suggested. None if every
    answer has been played, which a dealt prompt's 50 or more answers make
    all but impossible; the room then shows the letters alone.
    """
    letters = normalise(prompt)
    groups = _by_length()
    for n in range(len(letters) + 1, len(groups)):
        found = [w for w in groups[n] if letters in w and w not in used]
        if found:
            return rng.choice(found)
    return None
