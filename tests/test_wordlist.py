"""The shared dictionary (backend/wordlist.py)."""

from backend import wordlist


def test_the_list_is_loaded_and_plain():
    words = wordlist.words()
    assert len(words) == 172_823
    assert all(w.isascii() and w.isalpha() and w == w.lower() for w in words)


def test_is_word_ignores_case_and_spaces():
    assert wordlist.is_word("Carbon")
    assert wordlist.is_word("  yoghurt ")
    assert not wordlist.is_word("aple")
    assert not wordlist.is_word("")


def test_edits1_is_damerau_distance_one():
    edits = wordlist.edits1("ab")
    assert "a" in edits and "b" in edits           # deletions
    assert "ba" in edits                           # swap
    assert "ax" in edits                           # substitution
    assert "abc" in edits and "xab" in edits       # insertions
    assert "ab" not in edits


def test_corrections_finds_neighbours_only_for_non_words():
    assert "mushroom" in wordlist.corrections("mushrom")
    assert wordlist.corrections("mushroom") == []
    assert wordlist.corrections("ice cream") == []   # not a single run of letters
    assert wordlist.corrections("jalapeño") == []    # not ascii


def test_blocked_words_are_never_words(monkeypatch):
    monkeypatch.setattr(wordlist, "blocked", lambda: frozenset({"carbon"}))
    assert not wordlist.is_word("carbon")
    assert wordlist.is_blocked("CARBON")
