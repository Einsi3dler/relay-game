# Party games — build log and handoff

**Read this first if you are picking the party-games build up.** It says what
is built, who (which lane) is building the rest, the rules for working in
parallel, and how to resume. The game rules live in the specs, not here:

1. [PARTY_GAMES.md](PARTY_GAMES.md): what Hive Mind, Read the Room and Short
   Fuse share (joining, the host, leaving, the look, file layout).
2. [HIVE_MIND.md](HIVE_MIND.md), [READ_THE_ROOM.md](READ_THE_ROOM.md),
   [SHORT_FUSE.md](SHORT_FUSE.md): each game. A spec's §0 table is the
   authority; where it disagrees with the body, §0 wins.

Branch: `feature/party-game-specs`. Started 18 December 2026.

## Status board

Update a row the moment its state changes. "Done" means its own tests pass
and its notes below are written.

| Lane | Wave | Files it owns | Status |
| --- | --- | --- | --- |
| Shared groundwork | 0 | `backend/wordlist.py`, `backend/data/words/`, `tests/test_wordlist.py`, the `PARTY_*`, `HM_*`, `RR_*`, `SF_*` blocks in `backend/config.py`, this file | Done |
| A. Shared base | 1 | `backend/partyseats.py`, `backend/partybank.py`, `backend/partyserver.py`, `frontend/party-common.js`, `frontend/party.css`, `tests/test_party*.py` | In progress |
| B. Hive Mind rules | 1 | `backend/hmrules.py`, `backend/data/hivemind_deck.json`, `tests/test_hmrules.py`, the body of `docs/HIVE_MIND.md` | In progress |
| C. Read the Room rules | 1 | `backend/rrrules.py`, `backend/data/readroom_deck.json`, `tests/test_rrrules.py` | Done |
| D. Short Fuse words and rules | 1 | `backend/sfwords.py`, `backend/sfrules.py`, `backend/data/words/blocked.txt`, `tests/test_sfwords.py`, `tests/test_sfrules.py` | In progress |
| E. Hive Mind room, server, screens | 2 | `backend/hmroom.py`, `backend/hmserver.py`, `backend/hmroster.py` (only if needed), `frontend/hivemind*.{html,js,css}`, `tests/test_hmroom.py`, `tests/test_hmserver.py` | Waiting for A and B |
| F. Read the Room room, server, screens | 2 | `backend/rrroom.py`, `backend/rrserver.py`, `backend/rrroster.py` (only if needed), `frontend/readroom*.{html,js,css}`, `tests/test_rrroom.py`, `tests/test_rrserver.py` | Waiting for A and C |
| G. Short Fuse room, server, screens | 2 | `backend/sfroom.py`, `backend/sfserver.py`, `backend/sfroster.py` (only if needed), `frontend/shortfuse*.{html,js,css}`, `tests/test_sfroom.py`, `tests/test_sfserver.py` | Waiting for A and D |
| Integration | 3 | `backend/main.py` (one `include_router` per game), `frontend/hub.html` and `frontend/site.css` (the cards), the full test run, the smoke run, commits | Not started |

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
- **No Claude, Claude Code or AI-generation mentions** anywhere in code, docs,
  comments or data.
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

*(pending)*

### B. Hive Mind rules

*(pending)*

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

*(pending)*

**Where seats and prompts live.** `partyseats.py` and `partybank.py` (lane
A) hold seats and player prompts for all three games, so a game needs no
`<game>roster.py` of its own. A wave 2 lane writes one only for state that
neither shared module covers, and says why in its notes.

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
