"""HIVE MIND: the rules, and nothing else.

Pure functions over plain values, plus the one small state object the host
edits during the sort. No room, no sockets, no storage: those live in
`backend/hmroom.py` and `backend/hmserver.py`, and they call in here for
every decision that is a rule rather than plumbing. The design is
`docs/HIVE_MIND.md`; its §0 is the owner's, and the section numbers below
refer to it. The only things read from disk are the built-in deck
(`load_deck`) and the shared dictionary, through `backend/wordlist.py`.

A round, end to end:

  1. Each player saves one answer. `answer_problem` says why one is refused,
     and `tidy` is how it is kept.
  2. The clock closes. The room builds a `Sort` from the answers
     (`Sort.of`). It groups what it can on its own (§5.2), marks the groups
     the dictionary does not know, and lists the near pairs it would not
     merge as suggestions.
  3. The host merges, splits, strikes and undoes, on the shared screen.
     `Sort.public()` is what that screen shows.
  4. Reveal. `score_round` turns the answers and the finished sort into the
     groups, the reveal order and every player's points (§7).

**The sort never sees who wrote what.** A `Sort` is built from the set of
distinct spellings (normal forms) and nothing else: no players, no counts,
no save order. Everything it does, the automatic grouping included, is a
function of that set and of the host's moves, so its public view cannot
leak a count or an author however it is drawn. The players come back in
only at `score_round`, after the reveal is pressed.

Decisions beyond the spec, as built (HIVE_MIND.md §5.2 says the same):

  * **Numbers.** A word made only of digits counts as a known word: a
    number is never a misspelling, so `1984` and `1985` are two real answers
    and are never merged on their own. Two answers whose numbers differ are
    never typo-merged or suggested either (`iphone 15`, `iphone 16`). A word
    that mixes letters and digits (`7up`, `b52`) is not known, so it is
    marked, like the brand names it usually is. Single letters count as
    known (`plan b`, `vitamin c`, and the `s` that `mother's` leaves).
  * **Spelling variants merge on their own** (the owner, 18 December
    2026), even when both are real words: one letter in or out inside the
    word (`yoghurt`/`yogurt`, `colour`/`color`, `judgement`/`judgment`), or
    `re` for `er` at the end of a word (`centre`/`center`). Both words need
    `HM_SUGGEST_MIN_LENGTH` letters. The known cost: a few different words
    are one inner letter apart too, and merge (`planet`/`plant`,
    `choose`/`chose`, `desert`/`dessert`). The host splits them, and the
    sort screen shows every spelling a chip holds.
  * **The chain guard.** Near pairs are merged closest first, and two
    groups only merge when *every* pair across them is near: a typo apart
    and not two real words, or two spellings of one word (complete
    linkage). Without it, `planr` could pull `plane` and `plant` into one
    group, `planet` could bring `plane` along to `plant`, or three drifting
    typos of a name could chain into strangers. The price: a third spelling
    two typos from one of the others stays out (`wizkd` and `whizkid`
    around `wizkid`), and is suggested instead when it is long enough.
  * **Suggestions.** What is left once variants merge: two neighbours
    swapped (`casual`/`causal`, and as often two words, `angel`/`angle`,
    `dairy`/`diary`), and typos the chain guard kept out. Never a changed
    letter (`plant`/`plane`, `night`/`light`, `grey`/`gray`) or letters
    added at an end (`plane`/`planet`, `range`/`orange`), which is how
    different words neighbour each other. The shorter needs
    `HM_SUGGEST_MIN_LENGTH` letters, the numbers must agree, and a
    suggestion never merges two groups holding real words that are not
    suggestable themselves.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from backend import config, wordlist

DECK_PATH = Path(__file__).resolve().parent / "data" / "hivemind_deck.json"

ARTICLES = ("a", "an", "the")
_NUMBERS = re.compile(r"\d+")


# --- one answer (§5.1) ------------------------------------------------------

def tidy(text: str) -> str:
    """An answer as it is kept and shown: control characters gone, runs of
    white space made one space, the ends trimmed. Case and spelling stay as
    typed, because the reveal shows people what they wrote."""
    kept = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in text)
    return " ".join(kept.split())


def answer_problem(text: object) -> str | None:
    """Why this answer cannot be saved, or None if it can. One answer per
    prompt, so anything but a single string is refused."""
    if not isinstance(text, str):
        return "An answer is one line of text."
    kept = tidy(text)
    if not kept:
        return "Write an answer."
    if len(kept) > config.HM_ANSWER_MAX:
        return f"Keep it to {config.HM_ANSWER_MAX} characters."
    if not normal_form(kept):
        return "An answer needs a letter or a number in it."
    return None


def prompt_problem(text: object) -> str | None:
    """Why this prompt cannot go in the bank, or None if it can (§4)."""
    if not isinstance(text, str) or not tidy(text):
        return "Write a prompt."
    if len(tidy(text)) > config.HM_PROMPT_MAX:
        return f"Keep it to {config.HM_PROMPT_MAX} characters."
    return None


# --- what counts as the same answer (§5.2) ----------------------------------

def normal_form(text: str) -> str:
    """The spelling an answer is grouped by.

    NFKD with the accents dropped (`jalapeño` is `jalapeno`), case-folded,
    `&` read as "and", everything but letters and digits made a space, the
    spaces collapsed, and a leading a, an or the dropped when words follow
    it (`the Beatles` is `beatles`, but `The` alone stays `the`).
    """
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    folded = plain.casefold().replace("&", " and ")
    words = "".join(ch if ch.isalnum() else " " for ch in folded).split()
    if len(words) > 1 and words[0] in ARTICLES:
        words = words[1:]
    return " ".join(words)


def singulars(word: str) -> set[str]:
    """What `word` might be the plural of. Deliberately crude: drop a final
    `s` (not after another `s`), drop a final `es` after s, x, z, ch or sh,
    and make a final `ies` a `y` in a word longer than four letters. A wrong
    guess (`boxe`) only matters if somebody else wrote it, and nothing
    shorter than two characters is kept."""
    found: set[str] = set()
    if word.endswith("ies") and len(word) > 4:
        found.add(word[:-3] + "y")
    if word.endswith("es") and word[:-2].endswith(("s", "x", "z", "ch", "sh")):
        found.add(word[:-2])
    if word.endswith("s") and not word.endswith("ss"):
        found.add(word[:-1])
    return {w for w in found if len(w) >= 2}


def keys(spelling: str) -> frozenset[str]:
    """A spelling and its singulars: only the last word is made singular,
    so `ice creams` has the key `ice cream` but `peas and carrots` keeps its
    peas."""
    if not spelling:
        return frozenset()
    head, _, last = spelling.rpartition(" ")
    prefix = head + " " if head else ""
    return frozenset({spelling} | {prefix + s for s in singulars(last)})


def letters_only(spelling: str) -> str:
    """The spelling with its spaces taken out, so `ice cream` meets
    `icecream`. Digits stay: it is letters and numbers only, really."""
    return spelling.replace(" ", "")


def loose_keys(spelling: str) -> frozenset[str]:
    """Every key with its spaces taken out. Two answers sharing one are the
    same answer, written differently."""
    return frozenset(letters_only(k) for k in keys(spelling))


def numbers(spelling: str) -> tuple[str, ...]:
    """The numbers in a spelling, in order. Answers whose numbers differ are
    never typos of each other."""
    return tuple(_NUMBERS.findall(spelling))


def _known(token: str) -> bool:
    if token.isdigit() or len(token) == 1:
        return True
    return wordlist.is_word(token)


def is_real(spelling: str) -> bool:
    """Every word in it is one the dictionary knows (numbers and single
    letters count). Not knowing a word is no verdict: names are not in the
    dictionary either."""
    tokens = spelling.split()
    return bool(tokens) and all(_known(t) for t in tokens)


# --- typos ------------------------------------------------------------------

def distance(a: str, b: str, limit: int) -> int:
    """Damerau-Levenshtein distance (the optimal string alignment kind: an
    insertion, a deletion, a substitution or a swap of neighbours each cost
    one), but only counted as far as `limit`: anything further is returned
    as `limit + 1`. Bounded because a room only ever asks "within two?"."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before: list[int] = []
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            best = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, before[j - 2] + 1)
            current[j] = best
        if min(current) > limit:
            # Every later cell is at least the smallest in this row.
            return limit + 1
        before, previous = previous, current
    return min(previous[-1], limit + 1)


def typo_allowance(length: int) -> int:
    """How many typos an answer of this many letters may carry and still
    match: none below HM_FUZZY_MIN_LENGTH, one below HM_FUZZY_LONG_LENGTH,
    two from there. Short words are too near each other to guess."""
    if length < config.HM_FUZZY_MIN_LENGTH:
        return 0
    if length < config.HM_FUZZY_LONG_LENGTH:
        return 1
    return 2


def typo_distance(a: str, b: str) -> int | None:
    """How many typos apart two spellings are, when that is within what the
    shorter one allows and their numbers agree; None otherwise. Measured
    between their loose keys, so `mushrom` is one typo from `mushrooms`."""
    if numbers(a) != numbers(b):
        return None
    limit = typo_allowance(min(len(letters_only(a)), len(letters_only(b))))
    if limit == 0:
        return None
    found = min(distance(x, y, limit) for x in loose_keys(a) for y in loose_keys(b))
    return found if found <= limit else None


# --- spelling variants (§5.2) ----------------------------------------------

def _letters_added_at_an_end(a: str, b: str) -> bool:
    short, long = sorted((a, b), key=len)
    return long != short and (long.startswith(short) or long.endswith(short))


def _one_letter_changed(a: str, b: str) -> bool:
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


def _long_enough(a: str, b: str) -> bool:
    return min(len(a), len(b)) >= config.HM_SUGGEST_MIN_LENGTH


def _inner_letter(a: str, b: str) -> bool:
    """One letter in or out inside the word, not at either end:
    `yoghurt`/`yogurt`, `colour`/`color`, `judgement`/`judgment`."""
    return (_long_enough(a, b) and abs(len(a) - len(b)) == 1
            and distance(a, b, 1) == 1 and not _letters_added_at_an_end(a, b))


def _re_er(a: str, b: str) -> bool:
    """The British `re` and the American `er` at the end of one word, the rest
    the same: `centre`/`center`, `theatre tickets`/`theater ticket`. Takes
    spellings with their spaces, so the end of a word is the end of a word."""
    left, right = a.split(), b.split()
    if len(left) != len(right):
        return False
    differ = [(x, y) for x, y in zip(left, right) if x != y]
    if len(differ) != 1:
        return False
    x, y = differ[0]
    return (_long_enough(x, y) and len(x) == len(y) and x[:-2] == y[:-2]
            and {x[-2:], y[-2:]} == {"re", "er"})


def variants(a: str, b: str) -> bool:
    """Two spellings of one word, merged on their own even when both are real
    words (the owner, 18 December 2026): one letter in or out inside the word,
    or `re` for `er` at the end of a word. Checked between their keys, so
    `centres` meets `center`, and only when the numbers agree.

    It costs a few real pairs that are different words but differ by one inner
    letter, the way spellings do: `planet` and `plant`, `choose` and `chose`,
    `desert` and `dessert`. The host splits those, and the sort screen shows
    every spelling a chip holds, so the room sees it happen."""
    if numbers(a) != numbers(b):
        return False
    if any(_inner_letter(x, y) for x in loose_keys(a) for y in loose_keys(b)):
        return True
    return any(_re_er(x, y) for x in keys(a) for y in keys(b))


def _swap_or_inner_letter(a: str, b: str) -> bool:
    """One edit apart the way two spellings of a word can be: a letter in or
    out inside it, or two neighbours swapped. Not a changed letter (`plant`,
    `plane`; `night`, `light`) and not letters added at an end (`plane`,
    `planet`; `range`, `orange`): that is how different words neighbour."""
    return (_long_enough(a, b) and distance(a, b, 1) == 1
            and not _one_letter_changed(a, b) and not _letters_added_at_an_end(a, b))


def suggestable(a: str, b: str) -> bool:
    """Whether the host should be offered `a` and `b` as one answer: a letter
    in or out inside the word, or two neighbours swapped, between any of their
    loose keys of HM_SUGGEST_MIN_LENGTH letters or more, with the same
    numbers. Most of what this allows merges on its own (`variants`); what is
    left to suggest is a swap (`casual`, `causal`), which is as often two
    different words (`angel`, `angle`), and a typo the chain guard kept out.
    Conservative on purpose: a wrong suggestion on the shared screen is a
    distraction, and the host can merge anything by hand."""
    if numbers(a) != numbers(b):
        return False
    return any(_swap_or_inner_letter(x, y) for x in loose_keys(a) for y in loose_keys(b))


# --- the automatic grouping (§5.2) ------------------------------------------

def group_spellings(spellings: Iterable[str]) -> tuple[tuple[str, ...], ...]:
    """The groups the server makes on its own, before the host touches
    anything. Each group is alphabetical, and the groups are in order of
    their first spelling.

    Two steps, over the distinct spellings in alphabetical order, so the
    result depends on which spellings there are and nothing else:

      1. Spellings sharing a loose key are the same answer written
         differently (`Mushrooms`/`mushroom`, `ice cream`/`icecream`), and
         are always joined, however many it chains.
      2. Near pairs, closest first. A pair is near when it is within
         `typo_distance` and is not two real words (`mushrom`/`mushroom`),
         or when it is two spellings of one word (`variants`:
         `yoghurt`/`yogurt`, `centre`/`center`). Two groups join only when
         every pair across them is near (the chain guard), so two different
         real words are never merged (`beer`/`bear`, `plane`/`plant`), not
         even through a typo or a variant between them.
    """
    found = sorted({s for s in spellings if s})
    parent = list(range(len(found)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i: int, j: int) -> None:
        a, b = root(i), root(j)
        if a != b:
            parent[max(a, b)] = min(a, b)

    first_with: dict[str, int] = {}
    for i, spelling in enumerate(found):
        for key in sorted(loose_keys(spelling)):
            if key in first_with:
                join(first_with[key], i)
            else:
                first_with[key] = i

    real = [is_real(s) for s in found]
    near: dict[tuple[int, int], int] = {}
    for i in range(len(found)):
        for j in range(i + 1, len(found)):
            if root(i) == root(j):
                continue
            if variants(found[i], found[j]):
                near[(i, j)] = 1
            elif not (real[i] and real[j]):
                apart = typo_distance(found[i], found[j])
                if apart is not None:
                    near[(i, j)] = apart

    for i, j in sorted(near, key=lambda pair: (near[pair], pair)):
        a, b = root(i), root(j)
        if a == b:
            continue
        left = [k for k in range(len(found)) if root(k) == a]
        right = [k for k in range(len(found)) if root(k) == b]
        if all((min(x, y), max(x, y)) in near for x in left for y in right):
            join(a, b)

    groups: dict[int, list[str]] = {}
    for i, spelling in enumerate(found):
        groups.setdefault(root(i), []).append(spelling)
    return tuple(tuple(g) for g in sorted(groups.values()))


def suggestions(groups: Sequence[Sequence[str]]) -> tuple[tuple[str, str], ...]:
    """Near pairs the automatic grouping left in different groups, at most
    one per pair of groups (the alphabetically first), in alphabetical
    order. Mostly two real words a swap apart (`casual`, `causal`);
    sometimes a typo the chain guard kept out (`wizkd`).

    A suggestion merges whole groups, so it is never made when that would
    put two real spellings together that are not suggestable themselves:
    `planr` may sit in `plane`'s group and be one letter from `plant`, but
    plane and plant are different words.
    """
    home = {s: n for n, group in enumerate(groups) for s in group}
    every = sorted(home)
    found: dict[tuple[int, int], tuple[str, str]] = {}
    for i, a in enumerate(every):
        for b in every[i + 1:]:
            pair = (min(home[a], home[b]), max(home[a], home[b]))
            if pair[0] != pair[1] and pair not in found and suggestable(a, b):
                found[pair] = (a, b)

    def keeps_real_words_apart(pair: tuple[int, int]) -> bool:
        left = [s for s in groups[pair[0]] if is_real(s)]
        right = [s for s in groups[pair[1]] if is_real(s)]
        return all(suggestable(x, y) for x in left for y in right)

    return tuple(sorted(p for pair, p in found.items() if keeps_real_words_apart(pair)))


# --- the sort (§8) ----------------------------------------------------------

class SortRefused(ValueError):
    """A sort move that does not apply. Carries what to tell the host."""


Partition = tuple[frozenset[str], ...]


class Sort:
    """The host's sort of one round's answers: which spellings are one
    answer, and which are struck.

    A chip is a group of spellings. Its id is its alphabetically first
    spelling, so an id says nothing a chip's own text does not. Every move
    is checked, applied in full or refused with `SortRefused`, and can be
    taken back with `undo`, as many times as there were moves.

    Struck is per chip: striking a chip strikes every spelling in it, a
    struck chip cannot be merged until it is unstruck, and the parts of a
    split chip keep its struck state.
    """

    def __init__(self, spellings: Iterable[str]) -> None:
        groups = group_spellings(spellings)
        self._groups: Partition = tuple(frozenset(g) for g in groups)
        self._struck: frozenset[str] = frozenset()
        self._history: list[tuple[Partition, frozenset[str]]] = []
        self._suggested = suggestions(groups)

    @classmethod
    def of(cls, answers: Iterable[Answer]) -> Sort:
        """The sort for a round's saved answers. Only their spellings go
        in: never a player, never a count."""
        return cls(a.spelling for a in answers)

    # --- reading ---------------------------------------------------------

    @property
    def spellings(self) -> tuple[str, ...]:
        return tuple(sorted(s for group in self._groups for s in group))

    def chips(self) -> tuple[str, ...]:
        """Every chip's id, alphabetically."""
        return tuple(sorted(min(group) for group in self._groups))

    def chip_of(self, spelling: str) -> str | None:
        """The id of the chip holding this spelling, or None."""
        for group in self._groups:
            if spelling in group:
                return min(group)
        return None

    def members(self, chip: str) -> tuple[str, ...]:
        return tuple(sorted(self._group(chip)))

    def is_struck(self, chip: str) -> bool:
        return min(self._group(chip)) in self._struck

    def is_marked(self, chip: str) -> bool:
        """Worth a look: no spelling in it is all dictionary words."""
        return not any(is_real(s) for s in self._group(chip))

    def label(self, chip: str) -> str:
        """What the sort screen calls a chip: its first real spelling, else
        its first spelling, alphabetically. Never the most common one, which
        would tell the room which spelling more people wrote."""
        members = self.members(chip)
        return next((s for s in members if is_real(s)), members[0])

    @property
    def can_undo(self) -> bool:
        return bool(self._history)

    def groups(self) -> tuple[tuple[str, ...], ...]:
        """The chips that are not struck, as alphabetical spellings."""
        return tuple(self.members(c) for c in self.chips() if not self.is_struck(c))

    def struck(self) -> frozenset[str]:
        """Every struck spelling."""
        return self._struck

    # --- the host's moves ------------------------------------------------

    def merge(self, a: str, b: str) -> None:
        """Make two chips one answer."""
        first, second = self._group(a), self._group(b)
        if first == second:
            raise SortRefused("Pick two different answers to merge.")
        if self._struck & (first | second):
            raise SortRefused("Unstrike it before merging.")
        self._save()
        rest = [g for g in self._groups if g not in (first, second)]
        self._groups = tuple(rest + [first | second])

    def split(self, chip: str, spelling: str | None = None) -> None:
        """Take one spelling out of a chip, or, with no spelling, break the
        chip into every spelling it holds."""
        group = self._group(chip)
        if len(group) < 2:
            raise SortRefused("That answer is not merged with anything.")
        if spelling is None:
            parts = [frozenset({s}) for s in group]
        elif spelling not in group:
            raise SortRefused("That spelling is not in this answer.")
        else:
            parts = [group - {spelling}, frozenset({spelling})]
        self._save()
        self._groups = tuple([g for g in self._groups if g != group] + parts)

    def strike(self, chip: str) -> None:
        """This answer counts for nobody: nonsense, or a joke the host will
        not allow."""
        group = self._group(chip)
        if group <= self._struck:
            raise SortRefused("That answer is already struck.")
        self._save()
        self._struck = self._struck | group

    def unstrike(self, chip: str) -> None:
        group = self._group(chip)
        if not group <= self._struck:
            raise SortRefused("That answer is not struck.")
        self._save()
        self._struck = self._struck - group

    def undo(self) -> None:
        """Take back the last move. Back to the automatic grouping at most."""
        if not self._history:
            raise SortRefused("Nothing to undo.")
        self._groups, self._struck = self._history.pop()

    # --- the shared screen -----------------------------------------------

    def public(self) -> dict:
        """What everybody may see during the sort: each chip once, ordered
        by label, with its spellings, whether it is struck and whether it is
        worth a look; the suggestions still open; whether undo is possible.

        Built from spellings alone, so it carries no names, no counts and no
        save order, and two rooms with the same distinct answers and the
        same moves see exactly the same thing.
        """
        chips = sorted(self.chips(), key=lambda c: (self.label(c), c))
        return {
            "chips": [
                {
                    "id": c,
                    "label": self.label(c),
                    "spellings": list(self.members(c)),
                    "struck": self.is_struck(c),
                    "marked": self.is_marked(c),
                }
                for c in chips
            ],
            "suggestions": [
                {"a": a, "b": b, "spellings": list(pair)}
                for (a, b), pair in self.open_suggestions().items()
            ],
            "can_undo": self.can_undo,
        }

    def open_suggestions(self) -> dict[tuple[str, str], tuple[str, str]]:
        """Suggestions the host has not acted on: their two spellings are
        still on different chips, and neither chip is struck. Keyed by the
        two chip ids, in order."""
        found: dict[tuple[str, str], tuple[str, str]] = {}
        for x, y in self._suggested:
            a, b = self.chip_of(x), self.chip_of(y)
            if a is None or b is None or a == b:
                continue
            if self.is_struck(a) or self.is_struck(b):
                continue
            found.setdefault((min(a, b), max(a, b)), (x, y))
        return dict(sorted(found.items()))

    # --- inside ----------------------------------------------------------

    def _group(self, chip: str) -> frozenset[str]:
        for group in self._groups:
            if min(group) == chip:
                return group
        raise SortRefused("That answer is not on the board.")

    def _save(self) -> None:
        self._history.append((self._groups, self._struck))


# --- the reveal and the scores (§7, §8) -------------------------------------

@dataclass(frozen=True)
class Answer:
    """One player's saved answer. `saved_at` is the room's clock when it was
    last saved; it only breaks ties in a group's label."""
    player: str
    text: str
    saved_at: float = 0.0

    @property
    def spelling(self) -> str:
        return normal_form(self.text)


@dataclass(frozen=True)
class Group:
    """One group at the reveal. `answers` is earliest saved first; `hive`
    says it is the biggest (or tied biggest) group of two or more."""
    id: str
    label: str
    spellings: tuple[str, ...]
    answers: tuple[Answer, ...]
    marked: bool
    hive: bool = False

    @property
    def players(self) -> tuple[str, ...]:
        return tuple(a.player for a in self.answers)

    @property
    def size(self) -> int:
        return len(set(self.players))


@dataclass(frozen=True)
class Score:
    """One player's result for one round, kept as parts so the phone can
    say how it was made. `unique` and `hive` are before the final round's
    multiplier; `points` is after it. A struck answer, or none, has
    `size` 0 and `group` None."""
    player: str
    answer: str | None
    group: str | None
    size: int
    unique: int
    hive: int
    multiplier: int
    points: int
    struck: bool
    line: str


@dataclass(frozen=True)
class RoundResult:
    """Everything the reveal needs. `steps` is the reveal order: each step is
    the groups that land together. `hive` holds the hive's group ids, more
    than one when the hive is split, none when nobody shared an answer."""
    groups: tuple[Group, ...]
    steps: tuple[tuple[Group, ...], ...]
    hive: tuple[str, ...]
    struck: tuple[Answer, ...]
    scores: dict[str, Score]
    final: bool


def uniqueness_points(size: int) -> int:
    """HM_UNIQUE_POINTS for an answer nobody else wrote, HM_SHARE_PENALTY
    less for every other player who wrote it, and never below zero."""
    if size < 1:
        return 0
    return max(0, config.HM_UNIQUE_POINTS - config.HM_SHARE_PENALTY * (size - 1))


def hive_points(size: int, hive: bool) -> int:
    """The hive pays one point per player in it, on top of its uniqueness
    points (§0, confirmed by the owner)."""
    return size if hive else 0


def reveal_label(answers: Sequence[Answer]) -> str:
    """What the reveal calls a group: its most common real spelling, else
    its most common spelling, shown as the most common way it was typed.
    Every tie goes to the answer saved first."""
    ordered = [a for _, a in sorted(enumerate(answers),
                                    key=lambda p: (p[1].saved_at, p[0]))]
    spellings = [a.spelling for a in ordered]
    pool = [s for s in spellings if is_real(s)] or spellings
    best = _most_common(pool)
    return _most_common([tidy(a.text) for a, s in zip(ordered, spellings) if s == best])


def _most_common(items: Sequence[str]) -> str:
    """The commonest item, the first one to appear winning a tie."""
    counts: dict[str, int] = {}
    for item in items:
        counts[item] = counts.get(item, 0) + 1
    return max(counts, key=lambda item: (counts[item], -items.index(item)))


def round_groups(answers: Sequence[Answer],
                 sort: Sort) -> tuple[tuple[Group, ...], tuple[Answer, ...]]:
    """The groups as the sort stands, with their players, and the struck
    answers. An answer with no spelling is no answer; one whose spelling the
    sort never saw (the room should not let that happen) stands alone."""
    players = [a.player for a in answers]
    if len(players) != len(set(players)):
        raise ValueError("one answer per player")
    ordered = [a for _, a in sorted(enumerate(answers),
                                    key=lambda p: (p[1].saved_at, p[0]))]
    buckets: dict[str, list[Answer]] = {}
    struck: list[Answer] = []
    for answer in ordered:
        spelling = answer.spelling
        if not spelling:
            continue
        chip = sort.chip_of(spelling)
        if chip is not None and sort.is_struck(chip):
            struck.append(answer)
        else:
            buckets.setdefault(chip or spelling, []).append(answer)

    groups = []
    for chip, members in buckets.items():
        spellings = sort.members(chip) if sort.chip_of(chip) == chip else (chip,)
        groups.append(Group(
            id=chip, label=reveal_label(members), spellings=spellings,
            answers=tuple(members),
            marked=not any(is_real(s) for s in spellings),
        ))
    top = max((g.size for g in groups), default=0)
    if top >= 2:
        groups = [replace(g, hive=g.size == top) for g in groups]
    return tuple(groups), tuple(struck)


def _order_key(group: Group) -> tuple[str, str]:
    return (group.label.casefold(), group.id)


def reveal_steps(groups: Sequence[Group]) -> tuple[tuple[Group, ...], ...]:
    """The reveal order (§8): every lone answer at once, then each other
    group by itself from the smallest up, and the hive last, every tied
    group of it landing together. Ties of size go alphabetically."""
    lone = sorted((g for g in groups if g.size == 1), key=_order_key)
    middle = sorted((g for g in groups if g.size >= 2 and not g.hive),
                    key=lambda g: (g.size, _order_key(g)))
    hive = sorted((g for g in groups if g.hive), key=_order_key)
    steps: list[tuple[Group, ...]] = []
    if lone:
        steps.append(tuple(lone))
    steps.extend((g,) for g in middle)
    if hive:
        steps.append(tuple(hive))
    return tuple(steps)


def score_line(label: str, size: int, unique: int, hive: int, multiplier: int) -> str:
    """The phone's breakdown, e.g. "Pepperoni, 3 of you: 6 + 3 for the hive
    = 9", or "(…) × 2 = 18" in the final round."""
    who = "nobody else" if size == 1 else f"{size} of you"
    sum_text = f"{unique} + {hive} for the hive" if hive else f"{unique}"
    if multiplier != 1:
        sum_text = f"({sum_text}) × {multiplier}" if hive else f"{sum_text} × {multiplier}"
    total = (unique + hive) * multiplier
    if hive or multiplier != 1:
        sum_text += f" = {total}"
    return f"{label}, {who}: {sum_text}"


def score_round(answers: Sequence[Answer], sort: Sort, *, final: bool = False,
                players: Iterable[str] = ()) -> RoundResult:
    """Score one round from the saved answers and the finished sort (§0, §7).

    With `s` the players in your answer's group:

        points = (max(0, 10 − 2 × (s − 1)) + (s if your group is the hive))
                 × HM_FINAL_MULTIPLIER in the final round

    A struck answer scores 0 and is in no group. `players` is everybody in
    the game: whoever saved no answer gets a zero line too.
    """
    groups, struck = round_groups(answers, sort)
    steps = reveal_steps(groups)
    multiplier = config.HM_FINAL_MULTIPLIER if final else 1
    scores: dict[str, Score] = {}
    for group in groups:
        unique = uniqueness_points(group.size)
        hive = hive_points(group.size, group.hive)
        for answer in group.answers:
            scores[answer.player] = Score(
                player=answer.player, answer=tidy(answer.text), group=group.id,
                size=group.size, unique=unique, hive=hive, multiplier=multiplier,
                points=(unique + hive) * multiplier, struck=False,
                line=score_line(group.label, group.size, unique, hive, multiplier),
            )
    for answer in struck:
        scores[answer.player] = Score(
            player=answer.player, answer=tidy(answer.text), group=None, size=0,
            unique=0, hive=0, multiplier=multiplier, points=0, struck=True,
            line=f"{tidy(answer.text)}: struck, 0",
        )
    for player in players:
        if player not in scores:
            scores[player] = Score(
                player=player, answer=None, group=None, size=0, unique=0, hive=0,
                multiplier=multiplier, points=0, struck=False, line="No answer: 0",
            )
    ordered = tuple(g for step in steps for g in step)
    return RoundResult(
        groups=ordered, steps=steps,
        hive=tuple(g.id for g in ordered if g.hive),
        struck=struck, scores=scores, final=final,
    )


# --- the built-in deck (§4) -------------------------------------------------

@dataclass(frozen=True)
class DeckPrompt:
    text: str
    tag: str          # one of PARTY_DECK_TAGS: "family" or "spicy"


def load_deck(path: Path = DECK_PATH) -> tuple[DeckPrompt, ...]:
    """The built-in prompts, checked: every one a prompt `prompt_problem`
    accepts, tagged with one of PARTY_DECK_TAGS, and none twice. A bad deck
    is a bug in the repository, so it raises rather than skipping."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path.name}: expected a list of prompts")
    deck: list[DeckPrompt] = []
    seen: set[str] = set()
    for n, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or set(item) != {"text", "tag"}:
            raise ValueError(f"{path.name} #{n}: expected {{text, tag}}")
        problem = prompt_problem(item["text"])
        if problem:
            raise ValueError(f"{path.name} #{n}: {problem}")
        if item["tag"] not in config.PARTY_DECK_TAGS:
            raise ValueError(f"{path.name} #{n}: unknown tag {item['tag']!r}")
        text = tidy(item["text"])
        if normal_form(text) in seen:
            raise ValueError(f"{path.name} #{n}: {text!r} is in the deck twice")
        seen.add(normal_form(text))
        deck.append(DeckPrompt(text=text, tag=item["tag"]))
    return tuple(deck)
