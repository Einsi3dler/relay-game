"""PARTY GAMES prompt bank (backend/partybank.py).

The deck, the host's own prompts and the players' optional ones, reviewed
blind with Bullshit Quiz's tags and drawn with its weighted draw. The
validator here stands in for a game's: one line of text, like Hive Mind's.
"""

from __future__ import annotations

import json
import random

import pytest

from backend import config, partybank
from backend.partybank import DECK, HOST, PLAYER, PromptBank, Prompt, plan_rounds
from backend.partyseats import Refused, SeatStore, clean

SLUG = "partytest"
DECK_LIST = [
    {"text": "Name something in a fridge", "tag": "family"},
    {"text": "Name a famous duo", "tag": "family"},
    {"text": "Name something you'd never tell your mum", "tag": "spicy"},
]


def one_line(payload: dict) -> dict:
    text = clean(payload.get("text"))
    if not text:
        raise Refused("Write the prompt first.")
    if len(text) > 100:
        raise Refused("Keep it under 100 characters.")
    return {"text": text}


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("RELAY_PARTYTEST_DB", ":memory:")
    seats = SeatStore(SLUG, code_length=4)
    seats.connect()
    yield seats
    seats.close()


@pytest.fixture
def bank(store):
    return PromptBank(store, per_seat=2, validate=one_line, deck=DECK_LIST)


def seated(store, count: int = 3):
    return [store.join(f"u{i}", f"Player{i}", "Tester", f"p{i}") for i in range(count)]


def by_text(bank, text):
    return next(item for item in bank.review() if item["payload"]["text"] == text)


# --- players writing ------------------------------------------------------

def test_a_player_writes_and_sees_their_own(store, bank):
    ada, _, _ = seated(store)
    bank.write(ada.id, 0, {"text": "  Name   something Tunde says "})
    mine = bank.mine(ada.id)
    assert list(mine) == [0]
    assert mine[0].payload == {"text": "Name something Tunde says"} and not mine[0].edited


@pytest.mark.parametrize("slot", [-1, 2, True, "0", None])
def test_only_your_slots(store, bank, slot):
    ada = seated(store)[0]
    with pytest.raises(Refused, match="one of your prompts"):
        bank.write(ada.id, slot, {"text": "Q"})


def test_writing_needs_a_seat(bank):
    with pytest.raises(Refused, match="not in this game"):
        bank.write("s_nobody", 0, {"text": "Q"})


@pytest.mark.parametrize("payload", [None, "text", ["x"], {"text": "  "}, {"text": "x" * 101}])
def test_the_validator_decides(store, bank, payload):
    ada = seated(store)[0]
    with pytest.raises(Refused):
        bank.write(ada.id, 0, payload)


def test_an_author_change_sends_it_back_to_review(store, bank):
    ada = seated(store)[0]
    bank.write(ada.id, 0, {"text": "Name a pet"})
    prompt_id = by_text(bank, "Name a pet")["id"]
    bank.set_tag(prompt_id, "fascinating")
    bank.write(ada.id, 0, {"text": "Name a pet "})          # unchanged once cleaned
    assert by_text(bank, "Name a pet")["tag"] == "fascinating"
    bank.write(ada.id, 0, {"text": "Name a pet you had"})
    assert by_text(bank, "Name a pet you had")["tag"] is None


def test_withdraw(store, bank):
    ada = seated(store)[0]
    bank.write(ada.id, 1, {"text": "Name a pet"})
    bank.withdraw(ada.id, 1)
    assert bank.mine(ada.id) == {}


def test_removing_a_seat_takes_its_prompts(store, bank):
    ada, bo, _ = seated(store)
    bank.write(ada.id, 0, {"text": "From Ada"})
    bank.write(bo.id, 0, {"text": "From Bo"})
    store.remove(ada.id)
    texts = [item["payload"]["text"] for item in bank.review() if item["source"] == PLAYER]
    assert texts == ["From Bo"]


# --- the host's review ----------------------------------------------------

def test_review_is_blind(store, bank):
    people = seated(store, 4)
    for person in people:
        for slot in range(2):
            bank.write(person.id, slot, {"text": f"Prompt {slot} by {person.name}"})
    items = bank.review()
    blob = json.dumps(items)
    for person in people:
        assert person.id not in blob and person.user_id not in blob
    keys = {key for item in items for key in item}
    assert keys == {"id", "payload", "tag", "edited", "source", "spicy"}
    written = [item for item in items if item["source"] == PLAYER]
    assert [item["id"] for item in written] == sorted(item["id"] for item in written)


def test_review_lists_players_then_host_then_deck(store, bank):
    ada = seated(store)[0]
    bank.add({"text": "The host's own"})
    bank.write(ada.id, 0, {"text": "A player's"})
    sources = [item["source"] for item in bank.review()]
    assert sources == [PLAYER, HOST, DECK, DECK, DECK]


def test_the_host_tidies_and_the_author_sees_it(store, bank):
    ada = seated(store)[0]
    bank.write(ada.id, 0, {"text": "name a fruit lol"})
    prompt_id = by_text(bank, "name a fruit lol")["id"]
    bank.set_tag(prompt_id, "mid")
    bank.host_edit(prompt_id, {"text": "Name a fruit"})
    item = by_text(bank, "Name a fruit")
    assert item["tag"] == "mid" and item["edited"] is True     # the tag stands
    assert bank.mine(ada.id)[0].payload == {"text": "Name a fruit"}
    assert bank.mine(ada.id)[0].edited is True
    with pytest.raises(Refused):
        bank.host_edit(prompt_id, {"text": ""})


def test_tags(store, bank):
    ada = seated(store)[0]
    bank.write(ada.id, 0, {"text": "Q"})
    prompt_id = by_text(bank, "Q")["id"]
    with pytest.raises(Refused, match="tag"):
        bank.set_tag(prompt_id, "amazing")
    for tag in config.PARTY_TAGS:
        bank.set_tag(prompt_id, tag)
        assert by_text(bank, "Q")["tag"] == tag
    bank.set_tag(prompt_id, None)
    assert by_text(bank, "Q")["tag"] is None
    with pytest.raises(Refused, match="any more"):
        bank.set_tag("p_gone", "mid")


def test_the_host_adds_and_deletes_their_own(store, bank):
    ada = seated(store)[0]
    mine = bank.add({"text": "The host's own"})
    assert by_text(bank, "The host's own") == {
        "id": mine, "payload": {"text": "The host's own"}, "tag": config.PARTY_DEFAULT_TAG,
        "edited": False, "source": HOST, "spicy": False}
    bank.write(ada.id, 0, {"text": "A player's"})
    with pytest.raises(Refused, match="Leave out"):
        bank.delete(by_text(bank, "A player's")["id"])
    with pytest.raises(Refused, match="Leave out"):
        bank.delete(by_text(bank, "Name a famous duo")["id"])
    bank.delete(mine)
    assert all(item["source"] != HOST for item in bank.review())


# --- the deck -------------------------------------------------------------

def test_the_deck_counts_as_mid_until_retagged(bank):
    deck = [item for item in bank.review() if item["source"] == DECK]
    assert [item["tag"] for item in deck] == ["mid", "mid", "mid"]
    assert [item["spicy"] for item in deck] == [False, False, True]
    duo = by_text(bank, "Name a famous duo")["id"]
    bank.set_tag(duo, "out")
    assert by_text(bank, "Name a famous duo")["tag"] == "out"
    bank.set_tag(duo, None)                                     # back to the default
    assert by_text(bank, "Name a famous duo")["tag"] == config.PARTY_DEFAULT_TAG


def test_the_host_edits_a_built_in_prompt(bank):
    duo = by_text(bank, "Name a famous duo")["id"]
    bank.set_tag(duo, "fascinating")
    bank.host_edit(duo, {"text": "Name a famous double act"})
    item = by_text(bank, "Name a famous double act")
    assert item["id"] == duo and item["edited"] and item["tag"] == "fascinating"
    bank.host_edit(duo, {"text": "Name a famous duo"})          # back as the file has it
    assert by_text(bank, "Name a famous duo")["edited"] is False


def test_spicy_stays_out_unless_allowed(bank):
    assert bank.spicy() is config.PARTY_SPICY_DEFAULT is False
    texts = lambda: {p.payload["text"] for p in bank.pool()}
    assert "Name something you'd never tell your mum" not in texts()
    bank.set_spicy(True)
    assert bank.spicy() and "Name something you'd never tell your mum" in texts()
    with pytest.raises(Refused):
        bank.set_spicy("yes")


def test_deck_ids_survive_reordering(store):
    forward = PromptBank(store, per_seat=2, validate=one_line, deck=DECK_LIST).deck()
    backward = PromptBank(store, per_seat=2, validate=one_line, deck=DECK_LIST[::-1]).deck()
    assert {p.id: p.payload for p in forward} == {p.id: p.payload for p in backward}


def test_the_deck_loads_from_a_file_and_drops_repeats(store, tmp_path):
    path = tmp_path / "deck.json"
    path.write_text(json.dumps(DECK_LIST + [{"text": " Name a famous  duo", "tag": "family"}]))
    deck = PromptBank(store, per_seat=2, validate=one_line, deck=path).deck()
    assert len(deck) == 3 and all(p.source == DECK and p.author is None for p in deck)


@pytest.mark.parametrize("entry, why", [
    ({"text": "No tag"}, "needs a tag"),
    ({"text": "Bad tag", "tag": "rude"}, "needs a tag"),
    ({"text": "", "tag": "family"}, "Write the prompt first"),
    ("just a string", "needs a tag"),
])
def test_a_bad_deck_entry_fails_loudly(store, entry, why):
    bank = PromptBank(store, per_seat=2, validate=one_line, deck=DECK_LIST + [entry])
    with pytest.raises(ValueError, match=f"entry 3: {why}"):
        bank.deck()


def test_the_game_data_folder():
    assert partybank.DATA_DIR.name == "data" and partybank.DATA_DIR.parent.name == "backend"


# --- the pool and the draw ------------------------------------------------

def test_the_pool_is_tagged_and_not_out(store, bank):
    ada, bo, _ = seated(store)
    bank.write(ada.id, 0, {"text": "Untagged"})
    bank.write(ada.id, 1, {"text": "Left out"})
    bank.write(bo.id, 0, {"text": "Good one"})
    bank.set_tag(by_text(bank, "Left out")["id"], "out")
    bank.set_tag(by_text(bank, "Good one")["id"], "fascinating")
    bank.set_tag(by_text(bank, "Name a famous duo")["id"], "out")
    pool = {p.payload["text"]: p for p in bank.pool()}
    assert set(pool) == {"Good one", "Name something in a fridge"}
    assert pool["Good one"].author == bo.id and pool["Good one"].source == PLAYER


def test_new_game_night_clears_the_bank_but_not_the_spicy_choice(store, bank):
    ada = seated(store)[0]
    bank.write(ada.id, 0, {"text": "A player's"})
    bank.add({"text": "The host's own"})
    bank.set_tag(by_text(bank, "Name a famous duo")["id"], "out")
    bank.set_spicy(True)
    store.new_game_night()
    assert [item["source"] for item in bank.review()] == [DECK, DECK, DECK]
    assert by_text(bank, "Name a famous duo")["tag"] == config.PARTY_DEFAULT_TAG
    assert bank.spicy() is True


def prompt(i: int, tag: str = "mid", author: str | None = None) -> Prompt:
    return Prompt(id=f"p{i}", payload={"text": f"P{i}"}, tag=tag,
                  source=PLAYER if author else DECK, author=author)


def test_plan_rounds_never_plays_out_or_untagged():
    pool = [prompt(0, "out"), prompt(1, ""), prompt(2, "bland"), prompt(3)]
    picked = plan_rounds(pool, 10, random.Random(1))
    assert {p.id for p in picked} == {"p2", "p3"}


def test_plan_rounds_fills_the_rounds_asked_for():
    pool = [prompt(i) for i in range(20)]
    picked = plan_rounds(pool, 7, random.Random(3))
    assert len(picked) == 7 and len({p.id for p in picked}) == 7


def test_an_author_falls_but_the_deck_does_not():
    """Three prompts by one player and three built-in, all Mid ground, two
    rounds. The player's second pick weighs PARTY_REPEAT_WEIGHTS[1] (0.5),
    so both rounds go to them 1/2 * 1/4 = 1/8 of the time; the deck never
    falls, so both go to the deck 1/2 * 2/5 = 1/5 of the time."""
    pool = [prompt(i, author="s_a") for i in range(3)] + [prompt(i) for i in range(3, 6)]
    trials = 4000
    both_player = both_deck = 0
    for seed in range(trials):
        authors = {p.author for p in plan_rounds(pool, 2, random.Random(seed))}
        both_player += authors == {"s_a"}
        both_deck += authors == {None}
    assert abs(both_player / trials - 1 / 8) < 0.03
    assert abs(both_deck / trials - 1 / 5) < 0.03


def test_the_arc_puts_the_best_at_the_ends_and_spreads_the_bland():
    pool = ([prompt(0, "fascinating"), prompt(1, "fascinating")]
            + [prompt(i, "mid") for i in range(2, 6)] + [prompt(i, "bland") for i in range(6, 8)])
    for seed in range(30):
        picked = plan_rounds(pool, 8, random.Random(seed))
        assert picked[0].tag == picked[-1].tag == "fascinating"
        tags = [p.tag for p in picked]
        assert not any(a == b == "bland" for a, b in zip(tags, tags[1:]))


def test_draw_uses_the_pool(store, bank):
    picked = bank.draw(5, random.Random(0))
    assert {p.payload["text"] for p in picked} == {"Name something in a fridge",
                                                   "Name a famous duo"}
