# Party games — build log and handoff

**Finishing Hive Mind or Short Fuse? Start from its handoff instead:**
[HANDOFF_HIVE_MIND.md](HANDOFF_HIVE_MIND.md) or
[HANDOFF_SHORT_FUSE.md](HANDOFF_SHORT_FUSE.md). Each is self-contained: what
exists, what is left in order, and what done means.

**Read this first if you are picking the party-games build up.** It says what
is built, who (which lane) is building the rest, the rules for working in
parallel, and how to resume. The game rules live in the specs, not here:

1. [PARTY_GAMES.md](PARTY_GAMES.md): what Hive Mind, Read the Room and Short
   Fuse share (joining, the host, leaving, the look, file layout).
2. [HIVE_MIND.md](HIVE_MIND.md), [READ_THE_ROOM.md](READ_THE_ROOM.md),
   [SHORT_FUSE.md](SHORT_FUSE.md): each game. A spec's §0 table is the
   authority; where it disagrees with the body, §0 wins.

Branch: `feature/party-game-specs`. Started 18 December 2026.

Branches:

| Branch | Holds | State |
| --- | --- | --- |
| `feature/party-game-specs` | Specs, dictionary, settings, shared base, Read the Room, the handoffs | Finished; pull request into `main` |
| `feature/hive-mind` | The above plus the finished Hive Mind room, server, screens, tests and wiring | Lane E; Merged into `main` |
| `feature/short-fuse` | The above plus the finished Short Fuse room, server, screens, tests and wiring | Lane G; Done, pull request into `main` |

## Status board

Update a row the moment its state changes. "Done" means its own tests pass
and its notes below are written.

| Lane | Wave | Files it owns | Status |
| --- | --- | --- | --- |
| Shared groundwork | 0 | `backend/wordlist.py`, `backend/data/words/`, `tests/test_wordlist.py`, the `PARTY_*`, `HM_*`, `RR_*`, `SF_*` blocks in `backend/config.py`, this file | Done |
| A. Shared base | 1 | `backend/partyseats.py`, `backend/partybank.py`, `backend/partyserver.py`, `frontend/party-common.js`, `frontend/party.css`, `tests/test_party*.py` | Done |
| B. Hive Mind rules | 1 | `backend/hmrules.py`, `backend/data/hivemind_deck.json`, `tests/test_hmrules.py`, the body of `docs/HIVE_MIND.md` | Done |
| C. Read the Room rules | 1 | `backend/rrrules.py`, `backend/data/readroom_deck.json`, `tests/test_rrrules.py` | Done |
| D. Short Fuse words and rules | 1 | `backend/sfwords.py`, `backend/sfrules.py`, `backend/data/words/blocked.txt`, `tests/test_sfwords.py`, `tests/test_sfrules.py` | Done |
| E. Hive Mind room, server, screens | 2 | `backend/hmroom.py`, `backend/hmserver.py`, `backend/hmroster.py` (only if needed), `frontend/hivemind*.{html,js,css}`, `tests/test_hmroom.py`, `tests/test_hmserver.py`, `tests/test_hm_snapshot_leaks.py` | Done, wired in, played end to end and checked in browser |
| F. Read the Room room, server, screens | 2 | `backend/rrroom.py`, `backend/rrserver.py`, `backend/rrroster.py` (only if needed), `frontend/readroom*.{html,js,css}`, `tests/test_rrroom.py`, `tests/test_rrserver.py` | Done, wired in, played end to end |
| G. Short Fuse room, server, screens | 2 | `backend/sfroom.py`, `backend/sfserver.py`, `backend/sfroster.py` (only if needed), `frontend/shortfuse*.{html,js,css}`, `tests/test_sfroom.py`, `tests/test_sfserver.py`, `tests/test_sf_snapshot_leaks.py` | Done, wired in, played end to end and checked in browser |
| Integration | 3 | `backend/main.py` (one `include_router` per game), `frontend/hub.html` and `frontend/site.css` (the cards), the full test run, the smoke run, commits | Done |

## Rules for parallel work

Several lanes run at once in **one working tree**. These keep them out of
each other's way:

- **Touch only the files your lane owns** (the table). Read anything.
- **`backend/config.py`**: every block is already written. If you need a new
  constant, add it to **your own block only**, and read the file again right
  before you edit it.
- **Do not edit** `backend/main.py`, `frontend/hub.html`, `frontend/site.css`,
  `README.md`, this file, or anything belonging to Bullshit Quiz, Guess Who or
  The Relay. Integration does the shared edits.
- **No git commands that change anything** (commit, checkout, stash, reset,
  add). Integration commits.
- **Tests:** `.venv/bin/python -m pytest -q <your test files>`. Run only your
  own; the full suite runs once, at integration.
- **No co-author trailers or tool credits** anywhere in commits, pull
  requests, code, docs, comments or data.
- Match the house style: read `backend/bsroom.py`, `backend/bsquiz.py` and
  `frontend/bullshit-common.js` before writing, and write like them
  (docstrings that say *why*, small pure functions, config from
  `backend/config.py`, player strings through `textContent`).

## Done so far

**Wave 0: shared groundwork (18 December 2026).**

- The four specs, and the owner's Hive Mind decisions (HIVE_MIND.md §0): one
  answer each, uniqueness scoring (10, minus 2 for each sharer, down to 0),
  the hive bonus, fuzzy matching, a dictionary, and the host striking.
  The owner confirmed the same day that the hive bonus is *in addition to*
  the uniqueness points, not instead of them.
- `backend/wordlist.py`: the shared dictionary. `words()`, `blocked()`,
  `is_word()`, `is_blocked()`, `edits1()` (Damerau distance 1) and
  `corrections()`. ENABLE is in `backend/data/words/enable.txt` (172,823
  words, public domain; source and checksum in the folder's README).
  `blocked.txt` does not exist yet: lane D adds it, and `wordlist` treats a
  missing file as empty.
- Config blocks for all three games, plus `PARTY_TAGS`, `PARTY_TAG_WEIGHTS`
  (Bullshit Quiz's) and `PARTY_DECK_TAGS`.
- `.venv` with the project installed (`pip install -e ".[test]"`).

## Lane notes

Each lane adds its notes here when it finishes: what it built, the API the
next wave codes against, anything left undone, anything it changed in a spec.

### A. Shared base

Done 18 December 2026. `.venv/bin/python -m pytest -q tests/test_partyseats.py
tests/test_partybank.py tests/test_partyserver.py tests/test_party_guards.py`:
106 passed. **The full contract is the docstring of `backend/partyserver.py`,
including a wiring sketch of a game server. Read it before writing a room.**

- `partyseats.SeatStore(slug, code_length)`: seats keyed by account, the join
  code and settings (saved; they survive a restart), `new_game_night()`. The
  database is `var/<slug>.db`, or `RELAY_<SLUG>_DB` (the tests set
  `:memory:` in `tests/conftest.py`). `Refused(ValueError)` is the refusal
  the server shows a player. `checked_int` is for host settings.
- `partybank.PromptBank(store, per_seat, validate, deck)`: players' prompts,
  blind `review()`, tags, host edits and adds, spicy on/off, and
  `draw(rounds, rng)` (the weighted plan, like `bsquiz.plan_rounds`). Deck ids
  are content hashes, so retags survive reordering the file. The validator
  must raise `partyseats.Refused`.
- `partyserver.PartyServer(slug, *, title, store, make_room, host_key_env,
  grace_seconds, tick_seconds, undo_seconds, max_players, bank=None,
  player_moves=(), host_actions=(), on_player=None, on_host=None,
  refusals=(), clock=time.monotonic)`. It serves `/<slug>`, `/<slug>host`
  (the Bullshit Quiz key, cookie and login), `/api/<slug>/me`,
  `/api/<slug>/join`, `/api/<slug>/prompt` (with a bank) and `/ws/<slug>`.
  One clock task runs grace, undo and `room.tick(now)` against an injectable
  clock.
- The room protocol (`PartyRoom`): `phase` (`"lobby"` = joining open),
  `refresh(seats)`, `on_connect`, `on_drop` (display only), `on_disconnect`
  (the leaving rule), `tick(now) -> bool`, `public(viewer, now)` (viewer
  None = the host). `players` in a snapshot carry `id`, `name`,
  `connected`, `reconnecting`, `total`, for `Party.roster` and
  `Party.leaderboard`.
- Socket: the server sends `{"type": "state", "state": {...}}` or
  `{"type": "error", "error": "..."}`. Clients send `request_state`,
  `heartbeat`, `{"type": "host", "action": ...}` or a game's own
  `player_moves`. The server handles `reset`, `undo_reset`, `new_game`,
  `remove`, `drop` itself, and with a bank `tag`, `edit`, `add_prompt`,
  `delete_prompt`, `spicy`.
- `frontend/party-common.js` (`window.Party`): `h`, `mount`, `title`, `sub`,
  `toast`, `api`, `connect(slug, query, handlers)`, the seat flow
  (`findSeat`, `joinForm`, `signinLinks`), `clock`, `meter`, `leaderboard`,
  `scoreLine`, `burst`, the host's `roster`, `joinCard`, `hostPanel`,
  `undoBar`, `hostFoot`, and `play`, `buzz`, `muteButton`.
- `frontend/party.css`: Bullshit Quiz's shared components under the same
  `bs-` names; toon tokens only (a guard test refuses literal colours).

Left out on purpose: Bullshit Quiz is not moved onto the base (its owner's
call, PARTY_GAMES.md §4.1); `rounds` is each game's own host action.

### B. Hive Mind rules

Done 18 December 2026. `.venv/bin/python -m pytest -q tests/test_hmrules.py`:
79 passed.

**Files:** `backend/hmrules.py`, `backend/data/hivemind_deck.json` (151
prompts, 22 spicy), `tests/test_hmrules.py`, `HM_SUGGEST_MIN_LENGTH` in the
HM config block, and HIVE_MIND.md rewritten from §0.1 on (one answer, the
hive, matching as built, four worked examples that are tests).

**API the room calls:**

- Answers: `tidy(text)` (as kept and shown), `answer_problem(text) -> str |
  None`, `prompt_problem(text)`, `normal_form(text)`, and `Answer(player,
  text, saved_at)` (frozen; `.spelling` is its normal form; `saved_at` only
  breaks label ties).
- The sort: `Sort.of(answers)` groups automatically. The host's moves are
  `merge(a, b)`, `split(chip, spelling=None)`, `strike`, `unstrike` and
  `undo()` (unlimited). Each raises `SortRefused(ValueError)` with a message
  for the host and changes nothing. Reading: `chips()`, `chip_of(spelling)`
  (the phone uses it to say which chip holds your answer), `members`,
  `is_struck`, `is_marked`, `label`, `can_undo`, `groups()`, `struck()`,
  `open_suggestions()`, and `public()`, which is what the shared screen gets
  while sorting.
- Scoring: `score_round(answers, sort, *, final=False, players=()) ->
  RoundResult`. `players` adds a "No answer" line for whoever didn't answer.
- Deck: `load_deck()` and `DECK_PATH`. Lane A's prompt bank takes a validator;
  lane E's should be: refuse if `hmrules.prompt_problem(p.get("text"))` or
  `set(p) != {"text"}`, else return `{"text": hmrules.tidy(p["text"])}`.

**Shapes:**

- A chip id is the chip's alphabetically first spelling.
- `Sort.public()` is `{"chips": [{"id", "label", "spellings", "struck",
  "marked"}] sorted by label, "suggestions": [{"a", "b", "spellings"}],
  "can_undo"}`. It has no counts, names or save order, and two rooms with the
  same distinct answers get identical views (tested). Spellings are normal
  forms, so a typed form can't hint that someone else wrote the same thing.
- `RoundResult(groups, steps, hive, struck, scores, final)`. `steps` are the
  reveal beats: all lone answers, then each group by ascending size, then the
  hive or tied hives. `Score(player, answer, group, size, unique, hive,
  multiplier, points, struck, line)`, where `line` reads like "Pepperoni, 3 of
  you: 6 + 3 for the hive = 9".

**Matching as built** (HIVE_MIND.md §5.2): spellings sharing a key or a
letters-only form always join. Typo merges go closest pair first, and two
groups join only if every pair across them is within the allowance and isn't
two real words, so a typo can never pull two real words together. Two real
spellings of one thing (`yoghurt`/`yogurt`, and `peperoni`/`pepperoni`, since
ENABLE has both) are **suggested**, one tap for the host, never merged on
their own. All-digit words are real, so `1984` and `1985` never merge;
`7up` is unknown, so it is marked. Grouping depends only on the set of
distinct spellings, never on who answered first or how many did, which is
what keeps the sort leak-free. 30 long answers group in under 100 ms.

**Owner, 18 December 2026: near spellings merge on their own.** New
`hmrules.variants(a, b)`: one letter added or removed inside the word (both
at least `HM_SUGGEST_MIN_LENGTH` letters, same numbers), or a final
British `re` for American `er`. So yoghurt/yogurt, colour/color,
peperoni/pepperoni and centre/center merge; other neighbour swaps
(dairy/diary, angel/angle) are only suggested; changed letters (plant/plane)
and end additions (plane/planet) stay apart. Known cost: some different words
merge too (planet/plant, choose/chose, desert/dessert, money/monkey); the
host's Split undoes it. 97 tests.

**Spec changes:** §0's Matching row wrongly said `beer`/`bear` would be
suggested; under the five-letter minimum they never are. It now names
`yoghurt`/`yogurt`.

### C. Read the Room rules

Done 18 December 2026. `.venv/bin/python -m pytest -q tests/test_rrrules.py`:
109 passed.

**Files:** `backend/rrrules.py`, `backend/data/readroom_deck.json` (156
prompts: 105 Split, 51 Scale; 21 spicy), `tests/test_rrrules.py`.

**API the room calls** (all pure; `Refused(ValueError)` carries a message
meant for the player):

- Prompts: `make_prompt(data) -> Prompt` (deck, player prompts and host edits
  all go through it), `prompt_problem(data) -> str | None`,
  `load_deck(path=DECK_PATH) -> tuple[Prompt, ...]` (ids `deck-001`… by
  position: add new deck prompts at the end).
- Locking: `make_entry(prompt, m, player, answer, prediction, doubled=False,
  doubles_left=0) -> Entry`, raising `Refused`. Pass `m` exactly as fixed at
  Open; check and deduct the Double at lock. `answer_problem`,
  `prediction_problem`, `double_problem` return `str | None`.
  `scale_prediction(value)` accepts int, float, Decimal, Fraction or "6.3",
  exact in tenths; exponent strings and non-finite values are refused.
- Scoring: `score_round(entries, m, prompt, final=False) -> RoundResult`.
  Helpers: `half_up`, `tenths_text`, `prediction_text`, `split_off`,
  `scale_off`, `round_points`, `score_line`, `winners(totals)`.

**Shapes** (frozen dataclasses):

- `Prompt(kind, text, a, b, low, high, tag, hide_names, id)`. `tag` is the
  deck's family or spicy, **not** the host's review tag, which the bank keeps.
- `Entry(player, answer, prediction, doubled)`. Split: "A"/"B" and an int
  0..m. Scale: an int 1..10 and a `Fraction` in tenths.
- `Score(player, answer, prediction, off, distance, points, bullseye,
  doubled, badges, line)`. **It pairs `answer` with `player`, so on a Hide
  names prompt the room must not send both.**
- `RoundResult(kind, m, n, final, void, counts, average, average_text,
  scores, spent)` and `with_badge(name)`. `counts` is `{"A": a, "B": b}` or
  `{1..10: heads}`.

**Spec changes** (READ_THE_ROOM.md): a void round can't cost a Double, since
nobody locked (§6, §12, §14); LONE VOICE needs at least three locked answers
(§7.3, §12); MIND READER compares the rounded `off`; Scale end labels are
capped at `RR_SIDE_MAX` and must differ (§4); Ama is also MIND READER in
Example C; the Scale result line gives the real distance ("+9: 0.3 off")
rather than half-points (§10.2).

### D. Short Fuse words and rules

Done 18 December 2026. `.venv/bin/python -m pytest -q tests/test_sfwords.py
tests/test_sfrules.py`: 95 passed in 1.6 s.

**Files:** `backend/sfwords.py`, `backend/sfrules.py`,
`backend/data/words/blocked.txt` (393 words), the blocked.txt section of
`backend/data/words/README.md`, `tests/test_sfwords.py`,
`tests/test_sfrules.py`.

**The block list.** Part 1 (275 words) is adapted from LDNOOBW's English list,
CC BY 4.0, Shutterstock 2012-2020, with the licence checked in its own
repository and the attribution at the top of the file. Part 2 (118 words) was
written here: the plural and verb forms ENABLE has, and a few slurs the list
lacks. It blocks some ordinary words (escort, eunuch, suck, snatch, rectum);
**the owner may want to prune those.**

**The prompt index.** `load()` takes about 0.6 s and about 3 MB; call it at
startup. 3,356 prompts (457 two-letter, 2,899 three-letter) in thirds: easy
1,118 (396 to 33,889 answers each), medium 1,119 (135 to 395), hard 1,119 (50
to 135).

**API the room calls:**

- `sfwords`: `load()`, `normalise(text)` (store played words in this form),
  `check(word, prompt, used) -> code | None` (`used` is a set or a dict of
  word to player), `refusal_text(code, prompt="", player="")`,
  `deal(mix, rng, avoid=())` (pass every prompt on a bomb now, this bomb's
  old one included), `example(prompt, used, rng)`, and the server-only
  `solutions(prompt)`, `tier_of(prompt)`, `letter_weights()`.
- `sfrules`, time: `RoundClock` (`start`, `elapsed`, `pause`, `resume`).
  Every fuse is stored as the round-clock time it goes off, so one pause
  freezes every fuse and the stage together. `stage_at(elapsed) -> Stage(index,
  name, starts, fuse, mix)`; `light(at, stage, rng) -> goes_off`;
  `on_arrival(goes_off, at)` (the minimum hold: call it on every pass and on
  New letters); `gone_off(goes_off, at)` (check before the word:
  at-the-moment is too late); `relight_at(boom_at)`.
- `sfrules`, the ring (a list of player ids; clockwise is rising index):
  `bomb_count`, `should_relight`, `starting_seats`, `next_free_seat(...) ->
  int | None`, `pass_seat(...)` (stays with the holder if nobody is free),
  `is_final`, `everyone_away`, `gone_too_long`.
- `sfrules`, players: `lose_heart`, `gain_heart`, `is_out`; `Spark(letters,
  lit)`, `deal_spark`, `light_spark`, `play_spark(card, word, lives, rng) ->
  SparkPlay(card, lives, completed)`.
- `sfrules`, scoring: `round_points(out_at, bets=None)` where `out_at` maps
  each player to the tick they went out (None for the survivor; equal values
  are the same tick), `round_winners`, `night_winners`, `bet_problem`;
  `badges(plays)` from `Play(player, word, held)`; `Bucket` and
  `take(bucket, now)` for the rate limit.

**Spec changes** (SHORT_FUSE.md): every example word checked out against the
dictionary. Added: BARB ties with ARBS, CARB, DARB and GARB as the shortest
answer to ARB (§6.3); the rate limiter (§5.1); the block list's source
(§5.2); how pause works (§6.4); the real tier sizes (§7); a new Spark card
starts unlit (§8); the badge tie rule (§10); a word arriving at the exact
moment is too late (§17); `SF_STAGE_NAMES` in §16.

**Where seats and prompts live.** `partyseats.py` and `partybank.py` (lane
A) hold seats and player prompts for all three games, so a game needs no
`<game>roster.py` of its own. A wave 2 lane writes one only for state that
neither shared module covers, and says why in its notes.

### Wave 2 (E, F, G)

**Paused at 22:40 (Sydney) on the owner's call, so one game finishes before
the usage allowance runs out:** E and G are paused; F (the furthest along)
carries on. To resume a paused lane, check its files, run its tests, and
continue its brief.

- E (Hive Mind) had written `hmroom.py`, `hmserver.py`, `hivemind.html`,
  `hivemind.js`, `hivemind-common.js` and was starting `hivemindhost.html`.
  Still to do: the host script, `hivemind.css`, and all three test files.
- G (Short Fuse) had written `sfroom.py`, `sfserver.py`, `tests/test_sfroom.py`
  (one test failing), the live-typing addition to `partyserver.py` and
  `party-common.js`, and `tests/test_partyserver_events.py`. Still to do: the
  server and leak tests, and every screen.

Started 18 December 2026, evening. All three stopped on a usage limit before
writing any files, and were resumed at 22:31 (Sydney) from where they
stopped. If this file still says In progress for any of them and no notes
follow, check which of its files exist and run its tests before carrying on.

### E. Hive Mind room, server, screens

Done 18 December 2026. Its tests: `.venv/bin/python -m pytest -q
tests/test_hmroom.py tests/test_hmserver.py tests/test_hm_snapshot_leaks.py`,
104 passed (201 with `tests/test_hmrules.py`).

**Files:** `backend/hmroom.py` (`HiveRoom`, `reveal_times`),
`backend/hmserver.py` (`store`, `bank`, `server`, `router`, `clean_prompt`,
`tonight`), `frontend/hivemind.html`, `hivemindhost.html`,
`hivemind-common.js` (`window.Hive`, inline SVG hexagons, honeycomb meter and
staged reveal), `hivemind.js`, `hivemindhost.js`, `hivemind.css`, and the
three test files.

**Flow:** lobby → start → prompt (with Skip from spares) → answering (autosave
with identical-text save-time preservation, early close when every online
player is Done, waiting fallback if fewer than `HM_MIN_PLAYERS` are online) →
sorting (distinct spellings only, no counts/names/saved flags; merge, split,
strike, unstrike, undo) → reveal (staged combs with hive pause, totals updated
once) → next → final (standings and joint winners). Leak tests compare two
rooms differing in secret data before sorting and in counts/authors/save order
during sorting, and caught deliberate leaks in both phases.

**Integration & verification:** `backend/main.py` imports `hmserver`, starts
and stops `hmserver.server` in its lifespan and includes `hmserver.router`;
`frontend/hub.html` adds the orange Hive Mind card and meta description.
Replayed real snapshots through both pages, played a 3-round game end to end
through the real FastAPI app, and verified every stage (host desktop and
390px phone width, including reduced motion) in headless Chromium with zero
console errors and zero horizontal overflow. Full suite passed: 2,756 passed,
3 skipped.

### F. Read the Room room, server, screens

Done 18 December 2026. Its tests: `.venv/bin/python -m pytest -q
tests/test_rrroom.py tests/test_rrserver.py tests/test_rr_snapshot_leaks.py`,
176 passed (285 with the rules).

**Files:** `backend/rrroom.py` (`ReadRoom`), `backend/rrserver.py` (`store`,
`bank`, `server`, `router`, `clean_prompt`), `frontend/readroom.html`,
`readroomhost.html`, `readroom-common.js` (`window.RR`, the drawing both
pages share), `readroom.js`, `readroomhost.js`, `readroom.css`, and the three
test files.

**Flow:** lobby → start → prompt → open (fixes `m`; too few online goes to
`waiting`, and next retries the same prompt) → answering (lock is final; a
closed round stays in `answering` with `clock.closed`) → reveal → room →
guesses → next. A void round skips the guesses. Hide names is
`hide_names` in the bank payload, ticked through the host's edit; on such a
prompt `reveal.answers` is left out entirely, and guesses never carry an
answer. Leak tests compare two rooms differing only in secret data, and caught
five deliberately injected leaks.

**Integration done:** `backend/main.py` imports `rrserver`, starts and stops
`rrserver.server` in its lifespan and includes `rrserver.router`; the hub has
the Read the Room card (green). Played end to end through the real app (a
host and four players, two rounds, Doubles and the final ×2 included), and
the full suite passed: 2,652 passed, 3 skipped.

**For later:** `party.css` lacks a few Bullshit Quiz components Read the Room
needed (the prompt card with sides, the rounds stepper, review tags, the host
clock row, the on/off toggle), so `readroom.css` has `rr-` copies; lifting
them into `party.css` would let it shrink. Not yet seen in a real browser.

### G. Short Fuse room, server, screens

Done 18 December 2026. Its tests: `.venv/bin/python -m pytest -q
tests/test_sfroom.py tests/test_sfserver.py tests/test_sf_snapshot_leaks.py
tests/test_partyserver_events.py`, 100 passed (195 with `tests/test_sfwords.py`
and `tests/test_sfrules.py`).

**Files:** `backend/sfroom.py` (`FuseRoom`, `LIMITS`), `backend/sfserver.py`
(`store`, `server`, `router`, `FuseServer.startup` loading `sfwords`),
`frontend/shortfuse.html`, `shortfusehost.html`, `shortfuse-common.js`
(`window.SF`, inline SVG bombs and hearts, Spark card, live feed, round-over
and final views), `shortfuse.js`, `shortfusehost.js`, `shortfuse.css`, and the
three test files.

**Fixes & security:** fixed the two test issues in `tests/test_sfroom.py`
(`NAMES` had 10 entries for a 13-player test; `run()` accumulated `+= 0.1`
float drift). Added `LIMITS` to `FuseRoom.public()` so the screens read all
ranges from `backend/config.py`. Snapshot-leak tests compare two rooms with
different fuses (and random fuse streams) across moves, live typing, pause,
resume and New letters up to the first boom, plus Ghost-bet privacy and
key/size scans, and caught a deliberately injected fuse leak.

**Integration & verification:** `backend/main.py` imports `sfserver`, starts
and stops `sfserver.server` in its lifespan and includes `sfserver.router`;
`frontend/hub.html` adds the yellow Short Fuse card and meta description.
Replayed real snapshots and typing events through both pages, played a full
round to a winner through the real FastAPI app, and verified every stage (host
ring + 390px phone screens, live typing across windows, word refusal and
defuse, Ghost bet, reduced motion) in headless Chromium with zero console
errors and zero horizontal overflow. Full suite passed: 2,744 passed,
3 skipped.

## How to resume

1. Read the status board. A lane marked **In progress** with no notes was
   interrupted: read its files, run its tests, and carry on from its spec
   section and its brief below.
2. A wave 2 lane may start only when the wave 1 lanes it waits for are Done.
3. When every lane is Done, do Integration: add the three routers to
   `backend/main.py`, the three hub cards (PARTY_GAMES.md §3.5), run
   `.venv/bin/python -m pytest -q`, then a smoke run: one host tab and three
   player tabs per game (`.venv/bin/python -m uvicorn backend.main:app
   --port 8000`).

## Open questions for the owner

- Hive Mind: an easier judge of right and wrong than the host, later? For
  example a room vote on any struck answer, or a language model asked "is
  this a fair answer to the prompt?". Neither is built; the host decides.
- Read the Room and Short Fuse: the specs' §0 tables are still proposals.
  They are being built as written.
