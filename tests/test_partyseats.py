"""PARTY GAMES seats, join code and saved settings (backend/partyseats.py).

Seats come from site accounts joining with the host's code, exactly as in
Bullshit Quiz; there is no roster file and no email address anywhere in
here. The code and the settings must survive a restart.
"""

from __future__ import annotations

import pytest

from backend import config, partyseats
from backend.partyseats import Refused, SeatStore

SLUG = "partytest"


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("RELAY_PARTYTEST_DB", ":memory:")
    seats = SeatStore(SLUG, code_length=4)
    seats.connect()
    yield seats
    seats.close()


# --- joining --------------------------------------------------------------

def test_join_seats_an_account_once(store):
    first = store.join("u_grace", "  Grace ", "Hopper", "grace_h")
    again = store.join("u_grace", "Grace", "Hopper", "grace_h")
    assert first == again and first.name == "Grace"
    assert store.by_user("u_grace") == first and store.by_id(first.id) == first
    assert len(store.all_seats()) == 1


def test_same_first_names_get_an_initial(store):
    assert store.join("u1", "Sam", "Tester", "sam1").name == "Sam"
    assert store.join("u2", "Sam", "Tester", "sam2").name == "Sam T."
    # Initial taken too: the username is the last resort.
    assert store.join("u3", "sam", "Taylor", "sam3").name == "sam3"


def test_names_are_capped(store):
    name = store.join("u1", "A" * 40, "B", "a1").name
    assert len(name) == config.PARTY_NAME_MAX


def test_seats_come_back_in_the_order_people_joined(store):
    ids = [store.join(f"u{i}", f"P{i}", "T", f"p{i}").id for i in range(5)]
    assert [s.id for s in store.all_seats()] == ids


def test_unknown_lookups_are_none(store):
    assert store.by_user(None) is None and store.by_user("") is None
    assert store.by_user("nobody") is None
    assert store.by_id("s_nothing") is None and store.by_id(7) is None


def test_a_seat_card_is_only_the_name(store):
    seat = store.join("u1", "Ada", "Lovelace", "ada")
    assert seat.card() == {"id": seat.id, "name": "Ada"}


def test_remove_frees_the_account_to_join_again(store):
    seat = store.join("u1", "Ada", "Lovelace", "ada")
    store.remove(seat.id)
    assert store.all_seats() == [] and store.by_user("u1") is None
    assert store.join("u1", "Ada", "Lovelace", "ada").id != seat.id


# --- the code -------------------------------------------------------------

def test_the_code_is_made_once_and_kept(store):
    code = store.code()
    assert len(code) == 4 and store.code() == code
    assert all(c in partyseats.CODE_ALPHABET for c in code)


def test_the_alphabet_has_nothing_to_misread():
    assert not set("0O1I") & set(partyseats.CODE_ALPHABET)
    assert all(len(partyseats.new_code(6)) == 6 for _ in range(20))


def test_codes_are_compared_without_spaces_or_case():
    assert partyseats.normalise_code(" k7 qm ") == "K7QM"
    assert partyseats.normalise_code(None) == ""


def test_set_code_pins_it(store):
    store.set_code("k7qm")
    assert store.code() == "K7QM"


# --- settings and restarts ------------------------------------------------

def test_settings_round_trip(store):
    assert store.settings() == {} and store.setting("rounds", 12) == 12
    store.set_setting("rounds", 7)
    store.set_setting("spicy", True)
    assert store.settings() == {"rounds": 7, "spicy": True}
    assert store.setting("rounds") == 7


def test_code_settings_and_seats_survive_a_restart(tmp_path):
    path = tmp_path / "party.db"
    first = SeatStore(SLUG, code_length=4)
    first.connect(path)
    code = first.code()
    first.set_setting("rounds", 9)
    seat = first.join("u1", "Ada", "Lovelace", "ada")
    first.close()

    again = SeatStore(SLUG, code_length=4)
    again.connect(path)
    assert again.code() == code and again.setting("rounds") == 9
    assert again.all_seats() == [seat]
    again.close()


def test_the_file_comes_from_the_environment(tmp_path, monkeypatch):
    path = tmp_path / "elsewhere.db"
    monkeypatch.setenv("RELAY_PARTYTEST_DB", str(path))
    seats = SeatStore(SLUG, code_length=4)
    assert seats.env == "RELAY_PARTYTEST_DB"
    assert seats.default_path.name == "partytest.db" and seats.default_path.parent.name == "var"
    seats.code()                         # opens on first use
    assert path.exists()
    seats.close()


def test_new_game_night_clears_seats_and_makes_a_new_code(store):
    store.set_code("K7QM")
    store.set_setting("rounds", 5)
    store.join("u1", "Ada", "Lovelace", "ada")
    code = store.new_game_night()
    assert store.all_seats() == []
    assert store.code() == code != "K7QM"
    assert store.setting("rounds") == 5        # the host's preferences stay


def test_extend_adds_tables_and_a_clear_step_once(store):
    calls = []

    def empty(db):
        calls.append(1)
        db.execute("DELETE FROM extra")

    schema = "CREATE TABLE IF NOT EXISTS extra (x TEXT);"
    store.extend(schema, empty)
    store.extend(schema, empty)          # a second bank on the same store
    store.conn().execute("INSERT INTO extra VALUES ('a')")
    store.new_game_night()
    assert calls == [1]
    assert store.conn().execute("SELECT COUNT(*) FROM extra").fetchone()[0] == 0


# --- checked numbers ------------------------------------------------------

@pytest.mark.parametrize("value", [0, 41, True, 3.0, "3", None])
def test_checked_int_refuses(value):
    with pytest.raises(Refused, match="Pick"):
        partyseats.checked_int(value, 1, 40, "Pick between 1 and 40 rounds.")


def test_checked_int_accepts():
    assert partyseats.checked_int(40, 1, 40, "x") == 40
