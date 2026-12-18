"""SHORT FUSE's words (backend/sfwords.py, docs/SHORT_FUSE.md §5, §7, §15).

The prompt index takes about half a second to build, so it is built once for
the whole session by the `idx` fixture (and cached by the module after that).
Blocked words are taken from the block list itself rather than spelled out
here.
"""

import random
from itertools import chain

import pytest

from backend import config, sfwords, wordlist
from backend.sfwords import BLOCKED, LETTERS, MISSING, PLAYED, SHORT, UNKNOWN


@pytest.fixture(scope="session")
def idx():
    return sfwords.load()


@pytest.fixture(scope="session")
def playable():
    return [w for w in wordlist.words() if w not in wordlist.blocked()]


@pytest.fixture(scope="session")
def blocked_words():
    """The blocked words the dictionary would otherwise accept."""
    return sorted(wordlist.blocked() & wordlist.words())


def brute_count(prompt, words):
    return sum(1 for w in words if prompt in w)


# --- §15 Example A: words against ARB -------------------------------------

@pytest.mark.parametrize("typed, used, expected", [
    ("carbon", {}, None),
    ("GARBAGE", {}, None),
    ("barb", {}, None),
    ("arb", {}, SHORT),
    ("bra", {}, MISSING),
    ("car-boot", {}, LETTERS),
    ("carbon", {"carbon": "Ama"}, PLAYED),
    ("carbons", {"carbon": "Ama"}, None),
])
def test_example_a_words_against_arb(typed, used, expected):
    assert sfwords.check(typed, "ARB", used) == expected


def test_example_a_refusals_read_as_the_spec_says():
    assert sfwords.refusal_text(SHORT, "arb") == "Longer than the letters, please"
    assert sfwords.refusal_text(MISSING, "arb") == "Needs ARB in it"
    assert sfwords.refusal_text(LETTERS, "arb") == "Letters only"
    assert sfwords.refusal_text(PLAYED, "arb", "Ama") == "Ama already played that"
    assert sfwords.refusal_text(UNKNOWN) == "Not in the dictionary"
    assert sfwords.refusal_text(BLOCKED) == "Pick another word"


# --- §15 Example B: the words in it ---------------------------------------

def test_example_b_words(idx):
    used = {"carbon": "Ama"}
    assert sfwords.check("HOUSE", "ou", used) is None
    used["house"] = "Ben"
    used["play"] = "Fay"                     # played earlier in the round
    assert sfwords.check("play", "PL", used) == PLAYED
    assert sfwords.check("aple", "PL", used) == UNKNOWN
    for seed in range(20):
        assert sfwords.example("pl", used, random.Random(seed)) == "ply"


def test_arb_has_five_shortest_answers_and_one_is_drawn(idx):
    """§6.3's "ARB: you could have played BARB" is one of five draws."""
    seen = {sfwords.example("arb", (), random.Random(seed)) for seed in range(60)}
    assert seen == {"arbs", "barb", "carb", "darb", "garb"}
    assert sfwords.example("arb", {"arbs", "carb", "darb", "garb"},
                           random.Random(0)) == "barb"


def test_example_is_never_the_prompt_itself_nor_a_played_word(idx):
    # ARB is a word, but never an answer to ARB.
    assert "arb" in wordlist.words()
    rng = random.Random(3)
    four = {"arbs", "barb", "carb", "darb", "garb"}
    found = sfwords.example("arb", four, rng)
    assert len(found) == 5 and "arb" in found and found not in four


def test_example_is_none_when_every_answer_is_played(idx, playable):
    every = {w for w in playable if "zyg" in w}
    assert sfwords.example("zyg", every, random.Random(0)) is None


# --- §5.1 what counts ------------------------------------------------------

@pytest.mark.parametrize("typed", [
    "", "   ", "car boot", "car-boot", "don't", "carbon1", "café", "ｃａｒｂｏｎ",
])
def test_letters_a_to_z_only(typed):
    assert sfwords.check(typed, "ar", ()) == LETTERS


def test_case_and_the_trailing_space_a_keyboard_leaves_do_not_matter():
    assert sfwords.check("  CaRbOn ", "aRb", ()) is None
    assert sfwords.normalise("  CaRbOn ") == "carbon"


def test_played_is_checked_in_normalised_form():
    assert sfwords.check("CARBON", "arb", {"carbon"}) == PLAYED
    assert sfwords.check("carbon", "arb", ["carbon"]) == PLAYED


def test_a_non_word_is_not_in_the_dictionary():
    assert sfwords.check("garbge", "arb", ()) == UNKNOWN        # §11's typo
    assert sfwords.check("arbx" * 20, "arb", ()) == UNKNOWN     # far too long


def test_every_blocked_word_is_refused_as_blocked(blocked_words):
    assert blocked_words, "the block list should cover dictionary words"
    for word in blocked_words:
        prompt = word[:2]
        assert sfwords.check(word, prompt, ()) == BLOCKED, word
        assert sfwords.check(word.upper(), prompt.upper(), ()) == BLOCKED, word


def test_blocked_inside_a_longer_word_blocks_nothing(blocked_words):
    """Matching is exact: the block list is not a substring filter."""
    three = [w for w in blocked_words if len(w) == 3]
    assert three
    everything = sorted(wordlist.words())
    for word in three:
        longer = next(w for w in everything
                      if word in w and w != word and w not in wordlist.blocked())
        assert sfwords.check(longer, word[:2], ()) is None, longer


# --- §7 the prompt index ---------------------------------------------------

def test_every_prompt_has_enough_answers(idx):
    assert idx.counts
    assert min(idx.counts.values()) >= config.SF_PROMPT_MIN_SOLUTIONS
    for prompt in chain.from_iterable(idx.tiers.values()):
        assert idx.counts[prompt] >= config.SF_PROMPT_MIN_SOLUTIONS
        assert len(prompt) in config.SF_PROMPT_LENGTHS
        assert prompt.isascii() and prompt.isalpha() and prompt.islower()


def test_counts_match_a_brute_force_count(idx, playable):
    rng = random.Random(7)
    sample = rng.sample(sorted(idx.counts), 25) + ["er", "ing", "arb", "pl"]
    for prompt in sample:
        assert idx.counts[prompt] == brute_count(prompt, playable), prompt


def test_a_run_rarer_than_the_minimum_is_not_a_prompt(idx, playable):
    rare = "zyz"
    assert 0 < brute_count("zyg", playable) and brute_count(rare, playable) < 50
    assert rare not in idx.counts and sfwords.solutions(rare) == 0
    assert sfwords.tier_of(rare) is None


def test_tiers_are_thirds_by_rank_and_ordered(idx):
    sizes = [len(idx.tiers[t]) for t in sfwords.TIERS]
    assert sum(sizes) == len(idx.counts)
    assert max(sizes) - min(sizes) <= 1
    tiers = [set(idx.tiers[t]) for t in sfwords.TIERS]
    assert not (tiers[0] & tiers[1] or tiers[1] & tiers[2] or tiers[0] & tiers[2])
    easy, medium, hard = ([idx.counts[p] for p in idx.tiers[t]] for t in sfwords.TIERS)
    assert min(easy) >= max(medium)
    assert min(medium) >= max(hard)
    for prompts in idx.tiers.values():
        counts = [idx.counts[p] for p in prompts]
        assert counts == sorted(counts, reverse=True)


def test_the_spec_examples_of_easy_prompts_are_easy(idx):
    for prompt in ("ER", "ING", "AN"):
        assert sfwords.tier_of(prompt) == sfwords.EASY


def test_no_prompt_is_a_blocked_word(idx, playable):
    assert not set(idx.counts) & wordlist.blocked()
    # And the rule is doing something: some blocked words are common runs.
    common = [w for w in wordlist.blocked()
              if len(w) in config.SF_PROMPT_LENGTHS
              and brute_count(w, playable) >= config.SF_PROMPT_MIN_SOLUTIONS]
    assert common
    assert all(sfwords.tier_of(w) is None for w in common)


def test_build_index_counts_each_word_once_and_skips_blocked():
    words = ["banana", "band", "and", "sand", "hand", "nan", "zzz"]
    built = sfwords.build_index(words, blocked={"band", "nan"}, lengths=(2,),
                                min_solutions=2)
    # "banana" has AN twice but counts once; "band" is blocked and never counts.
    assert built.counts["an"] == 4                    # banana, and, sand, hand
    assert built.counts["nd"] == 3                    # and, sand, hand
    assert "zz" not in built.counts                   # one word only
    assert sum(len(v) for v in built.tiers.values()) == len(built.counts)
    blocked_prompt = sfwords.build_index(words, blocked={"an"}, lengths=(2,),
                                         min_solutions=1)
    assert "an" not in blocked_prompt.counts


# --- §7 dealing ------------------------------------------------------------

def test_each_stage_deals_from_its_mix(idx):
    rng = random.Random(11)
    for _starts, _fuse, mix in config.SF_STAGES:
        dealt = [sfwords.deal(mix, rng) for _ in range(1200)]
        assert all(idx.counts[p] >= config.SF_PROMPT_MIN_SOLUTIONS for p in dealt)
        share = {t: sum(sfwords.tier_of(p) == t for p in dealt) / len(dealt)
                 for t in sfwords.TIERS}
        for tier in sfwords.TIERS:
            want = mix.get(tier, 0.0)
            assert abs(share[tier] - want) < 0.06, (mix, share)


def test_a_dealt_prompt_is_never_on_another_bomb(idx):
    rng = random.Random(5)
    for _ in range(300):
        showing = [sfwords.deal({"easy": 1.0}, rng) for _ in range(4)]
        fresh = sfwords.deal({"easy": 1.0}, rng, avoid=showing)
        assert fresh not in showing
    # Avoid is case-insensitive, and leaves the one prompt that is left.
    easy = idx.tiers[sfwords.EASY]
    keep = easy[17]
    avoid = [p.upper() for p in easy if p != keep]
    assert sfwords.deal({"easy": 1.0}, rng, avoid=avoid) == keep


def test_an_exhausted_tier_falls_back_to_another(idx):
    rng = random.Random(9)
    dealt = sfwords.deal({"easy": 1.0}, rng, avoid=idx.tiers[sfwords.EASY])
    assert sfwords.tier_of(dealt) in (sfwords.MEDIUM, sfwords.HARD)


def test_a_bad_mix_is_an_error(idx):
    with pytest.raises(ValueError):
        sfwords.deal({"tricky": 1.0}, random.Random(0))
    with pytest.raises(ValueError):
        sfwords.deal({}, random.Random(0))


def test_blocked_words_are_never_dealt(idx):
    rng = random.Random(13)
    for _starts, _fuse, mix in config.SF_STAGES:
        for _ in range(500):
            assert sfwords.deal(mix, rng) not in wordlist.blocked()


# --- §6.3 the example is never blocked -------------------------------------

def test_a_blocked_word_is_never_suggested(idx, blocked_words):
    """Find prompts where a blocked word would be among the shortest
    answers if blocking were ignored, and check it is never the example."""
    rng = random.Random(21)
    tested = 0
    for word in (w for w in blocked_words if len(w) <= 5):
        runs = {word[i:i + n] for n in config.SF_PROMPT_LENGTHS
                for i in range(len(word) - n + 1)}
        for prompt in runs & set(idx.counts):
            shortest = sfwords.example(prompt, (), rng)
            assert shortest not in wordlist.blocked()
            if len(shortest) >= len(word):
                tested += 1
                for seed in range(10):
                    got = sfwords.example(prompt, (), random.Random(seed))
                    assert got not in wordlist.blocked()
    assert tested, "expected some prompt whose shortest raw answer is blocked"


# --- the Spark card's letter weights (§8) ----------------------------------

def test_letter_weights_cover_the_alphabet_and_follow_the_dictionary(idx):
    weights = sfwords.letter_weights()
    assert sorted(weights) == list("abcdefghijklmnopqrstuvwxyz")
    assert all(n > 0 for n in weights.values())
    assert weights["e"] > weights["t"] > weights["k"] > weights["q"]
