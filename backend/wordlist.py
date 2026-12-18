"""The dictionary every word game on Game Night shares.

Short Fuse checks a played word against it (docs/SHORT_FUSE.md §5) and Hive
Mind uses it to tell a typo from a real word when it groups answers
(docs/HIVE_MIND.md §5). Both read it through this module and nothing else.

**Server-side only.** No snapshot, route or page may carry the list or
anything built from it in bulk: a client holding the dictionary could solve
Short Fuse for its player. `tests/test_wordlist.py` keeps the module small and
pure; the leak tests live with each game.

The list is ENABLE, public domain (backend/data/words/README.md). It is loaded
once, on first use, into a frozenset: about 173,000 words, a few megabytes.
"""

from __future__ import annotations

import string
from functools import lru_cache
from pathlib import Path

WORDS_DIR = Path(__file__).resolve().parent / "data" / "words"
ENABLE_PATH = WORDS_DIR / "enable.txt"
BLOCKED_PATH = WORDS_DIR / "blocked.txt"

_LETTERS = string.ascii_lowercase


def _read(path: Path) -> frozenset[str]:
    """Lower-case words from a one-per-line file; `#` lines are comments."""
    if not path.exists():
        return frozenset()
    with path.open(encoding="utf-8") as handle:
        return frozenset(
            line.strip().lower()
            for line in handle
            if line.strip() and not line.startswith("#")
        )


@lru_cache(maxsize=1)
def words() -> frozenset[str]:
    """Every dictionary word, lower case."""
    return _read(ENABLE_PATH)


@lru_cache(maxsize=1)
def blocked() -> frozenset[str]:
    """Words no game accepts, deals, shows or suggests."""
    return _read(BLOCKED_PATH)


def is_word(text: str) -> bool:
    """True when `text`, case-folded, is a dictionary word and not blocked."""
    word = text.strip().casefold()
    return word in words() and word not in blocked()


def is_blocked(text: str) -> bool:
    return text.strip().casefold() in blocked()


def edits1(word: str) -> set[str]:
    """Every string one edit from `word`: a deletion, a swap of neighbours, a
    substitution or an insertion, over the letters a to z (Damerau distance 1).
    """
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    deletes = {left + right[1:] for left, right in splits if right}
    swaps = {
        left + right[1] + right[0] + right[2:]
        for left, right in splits
        if len(right) > 1
    }
    replaces = {left + c + right[1:] for left, right in splits if right for c in _LETTERS}
    inserts = {left + c + right for left, right in splits for c in _LETTERS}
    return (deletes | swaps | replaces | inserts) - {word}


def corrections(text: str) -> list[str]:
    """Dictionary words one edit from `text`, sorted; empty if `text` is
    already a word, is not a single run of letters, or has no neighbour.
    The caller decides what to do with more than one."""
    word = text.strip().casefold()
    if not word.isalpha() or not word.isascii() or is_word(word):
        return []
    found = {w for w in edits1(word) if w in words() and w not in blocked()}
    return sorted(found)
