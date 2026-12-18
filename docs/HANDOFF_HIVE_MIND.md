# Hive Mind — implementation handoff

For whoever finishes Hive Mind: a person, or an agent given this file. It
says where the build stopped, what is left in order, and how to know you are
done. The game's rules are in [HIVE_MIND.md](HIVE_MIND.md) (its §0 is the
owner's and wins over everything else); this file is only about finishing the
build.

Branch: `feature/hive-mind`. State as of 18 December 2026.

- `feature/hive-mind` was cut from `feature/party-game-specs`, which holds the
  specs, the shared base, the dictionary and the finished Read the Room. The
  unfinished Hive Mind files listed below exist only on `feature/hive-mind`.
- Open your pull request against `main` if `feature/party-game-specs` has
  merged by then; if not, open it against `feature/party-game-specs`. This
  repo merges with merge commits, so either way the pull request shows only
  your work.
- To pick up later changes, merge `main` (or `feature/party-game-specs`) into
  your branch. Don't rebase a branch that is already pushed, and never
  force-push.

## 1. Where it stands

**Done, tested and committed. Build on these; don't rewrite them.**

| Piece | Files | Tests |
| --- | --- | --- |
| The rules: matching, the sort, scoring | `backend/hmrules.py`, `backend/data/hivemind_deck.json` (151 prompts) | `tests/test_hmrules.py`, 97 pass |
| The shared base every party game uses | `backend/partyseats.py`, `backend/partybank.py`, `backend/partyserver.py`, `frontend/party-common.js`, `frontend/party.css` | `tests/test_party*.py` |
| The shared dictionary | `backend/wordlist.py`, `backend/data/words/` | `tests/test_wordlist.py` |
| Settings | the `HM_*` block in `backend/config.py` | |
| **Read the Room, finished end to end**: your closest model | `backend/rrroom.py`, `backend/rrserver.py`, `frontend/readroom*`, `tests/test_rr*.py` | 285 pass |

**Written but never run or tested** (committed as work in progress). Treat
it as a first draft to check, not as finished code:

| File | State |
| --- | --- |
| `backend/hmroom.py` (492 lines) | The whole state machine, written against the spec. Its docstring is a good summary of the design. No tests exist for it yet. |
| `backend/hmserver.py` (168 lines) | Wires `PartyServer`. Imports cleanly. |
| `frontend/hivemind.html`, `hivemind.js`, `hivemind-common.js` | The phone page. Passes `node --check`; never run against a snapshot. |
| `frontend/hivemindhost.html`, `hivemindhost.js` | The shared screen, including the sort. Passes `node --check`; never run. |
| `HM_HIVE_PAUSE_SECONDS` in `config.py` | Added by the same work. |

**Missing:**

1. `frontend/hivemind.css`. The pages link to it, and the scripts already
   use these classes: `hm-board hm-btn--quiet hm-burst hm-burst--long
   hm-cell hm-chip hm-chip--mine hm-comb hm-final hm-group hm-group--lone
   hm-headline hm-hex hm-hex--* hm-hiveline hm-honeycomb hm-hostrow
   hm-legend hm-meter hm-mychip hm-online hm-pickbar hm-prompt
   hm-promptcard hm-promptfield hm-reveal hm-review hm-rounds hm-scatter
   hm-slot hm-spelling hm-spelling--still hm-sr hm-step hm-step--hive
   hm-struck hm-suggest hm-tagbtn hm-tagbtn--* hm-toggle`. Grep the scripts
   for the exact modifiers.
2. `tests/test_hmroom.py`, `tests/test_hmserver.py`,
   `tests/test_hm_snapshot_leaks.py`.
3. Wiring it in: `backend/main.py` and the hub card (§5).
4. A run through the real app, then in a browser.

## 2. Read first, in this order

1. `CLAUDE.md` (the repo's rules) and `docs/CONTRIBUTING.md`.
2. [PARTY_GAMES.md](PARTY_GAMES.md): what the party games share, and **§3,
   the design language**. The owner cares about this: the games must look
   like Bullshit Quiz (thick ink outlines, hard offset shadows, flat toon
   colours, Lilita One and Nunito, the halftone purple field).
3. [HIVE_MIND.md](HIVE_MIND.md) in full: §0 decisions, §8 round flow, §9
   visibility, §10 screens, §11 examples, §12 edge cases, §14 checklist.
4. [PARTY_GAMES_BUILD.md](PARTY_GAMES_BUILD.md): the build log, with the
   API notes for `hmrules` (lane B) and the shared base (lane A).
5. The docstring of `backend/partyserver.py`: the full contract a game server
   and room implement, with a wiring sketch of `hmserver.py`.
6. Read the Room, which is finished: `backend/rrroom.py`,
   `backend/rrserver.py`, `frontend/readroom.css`,
   `tests/test_rrroom.py`, `tests/test_rrserver.py`,
   `tests/test_rr_snapshot_leaks.py`. Copy its patterns.
7. Then the Hive Mind draft: `backend/hmroom.py`, `backend/hmserver.py`, and
   the four frontend files.

## 3. Rules while you work

- `git pull --rebase origin feature/hive-mind` before you start; work on the branch above; small
  commits. **No co-author trailers, "Generated with" footers or tool
  credits in commits, pull requests, code or docs: the owner's standing
  rule.**
- Don't edit Bullshit Quiz, Guess Who or The Relay files, or `toon.css`. Avoid
  changing the shared base (`party*.py`, `party-common.js`, `party.css`).
  If you must, keep it additive, keep `tests/test_partyserver.py` passing,
  and say so in the PR.
- Every number comes from the `HM_*` block in `backend/config.py`.
- Player-written text goes into the page through `textContent`, never
  `innerHTML`.
- The environment: `.venv` with the project installed (`python3 -m venv
  .venv && .venv/bin/pip install -e ".[test]"` if it is missing). Tests:
  `.venv/bin/python -m pytest -q <files>`. The full suite takes about a
  minute.

## 4. The work, in order

### 4.1 Review the draft room against the spec

Read `hmroom.py` beside HIVE_MIND.md §8, §9 and §12. Look hardest at:

- **What `public()` sends.** Check against the §9 table, for each phase and
  each viewer (the host is a viewer too, because their screen is shared on
  the call):
  - **Before sorting:** no other player's answer.
  - **While sorting:** only `Sort.public()`, plus the viewer's own answer and
    its chip (`chip_of`). No saved or done flags; the docstring explains why.
  - **At the reveal:** everything.
- **The clock.** It closes early once every online player is Done. An answer
  at or after the deadline is refused.
- **The scoring call:** `hmrules.score_round(answers, sort, final=..., players=...)`.
- **The reveal steps**, `RoundResult.steps`, and the hive pause.

### 4.2 Tests

- **`tests/test_hmroom.py`**: every phase and every host step. That covers
  start (needs `HM_MIN_PLAYERS`), skip, open, saving and re-saving, Done,
  the early close, +15 s, Close now, the sort moves, reveal, next, the final
  round ×2, totals and joint winners. Also the leaving rules: a reconnecting
  player is still waited on, a gone one is not, and a returning player can
  keep typing.
- **`tests/test_hm_snapshot_leaks.py`**: copy `test_rr_snapshot_leaks.py`'s
  method. Build two rooms that differ only in secret data, drive both through
  every phase, and assert that every viewer's snapshots are identical
  wherever the spec says nothing may differ. Then check the test by injecting
  a deliberate leak and seeing it fail.
- **`tests/test_hmserver.py`**: copy `test_rrserver.py`. It should cover the
  pages, the host key, joining, prompts through the bank, and one full round
  over sockets.

Fix the room wherever the tests show it is wrong.

### 4.3 The stylesheet

Write `frontend/hivemind.css` for the classes listed in §1. Use only what the
game adds: toon tokens (`--bs-line`, `--bs-shadow`, `--bs-radius`, the
colour tokens), no literal colours, and the classes prefixed `hm-`. Copy
`readroom.css`'s structure.

The signature visuals (HIVE_MIND.md §10):

- **The honeycomb meter:** one hexagon per player, hollow until they save,
  half-filled once they have, yellow with a tick when Done.
- **The reveal combs:** one hexagon per player in each group, lone answers
  scattered first, the hive last with the burst.

Draw the hexagons as inline SVG with a 4px ink stroke and an offset shadow
hexagon. `clip-path` cuts off the outline.

Every reveal must end in a still frame that says everything, because
`toon.css` turns animation off under reduced motion.

### 4.4 Run the scripts

The JS has never run. Replay real snapshots through both pages before
trusting them. Read the Room's lane did this with a small stub DOM kept
outside the repo. Look for thrown errors, stray `undefined`, `NaN` or `null`
in the text, and host buttons that send the wrong action.

### 4.5 Wire it in

In `backend/main.py`, mirror the `rrserver` lines exactly:

```python
from backend import (..., rrserver, hmserver)            # the import list

rrserver.server.startup()
hmserver.server.startup()                                 # in lifespan, before yield
...
rrserver.server.shutdown()
hmserver.server.shutdown()                                # after yield

app.include_router(hmserver.router)       # HIVE MIND (docs/HIVE_MIND.md)
```

In `frontend/hub.html`, add this card after Read the Room's.
`hub-game--orange` already exists in `site.css`.

```html
      <li class="hub-game hub-game--orange">
        <a class="hub-game__hit" href="/hivemind">
          <span class="hub-game__tag">Everyone</span>
          <h2 class="hub-game__name">Hive Mind</h2>
          <p class="hub-game__blurb">One prompt, one answer each. Say what nobody else will, or what everybody will. The middle pays least.</p>
          <span class="hub-game__go">Join with a code</span>
        </a>
      </li>
```

Add Hive Mind to the hub's `<meta name="description">` as well.

### 4.6 Play it

1. **The full suite:** `.venv/bin/python -m pytest -q`. It must all pass.
2. **A game through the real app**, in a throwaway script outside the repo:
   - Start `TestClient(backend.main.app)`, with `RELAY_DB_PATH` and
     `RELAY_HIVEMIND_DB` set to `:memory:`.
   - Create three or four accounts with `accounts.create_user(...)` and
     `accounts.create_session(...)`.
   - Each player joins with `POST /api/hivemind/join {"code": ...}`; the
     host's snapshot carries the code. The host connects to
     `/ws/hivemind?as=host&host_key=dev`.
   - Play every round to the final. Read the Room was checked exactly this
     way.
3. **In a browser:**
   - Run `.venv/bin/python -m uvicorn backend.main:app --port 8000`, with
     `RELAY_DB_PATH` and `RELAY_HIVEMIND_DB` pointing somewhere throwaway.
   - Open `/hivemindhost?key=dev` as the host, and `/hivemind?code=…` in other
     windows signed in as other accounts.
   - Check every stage on a phone-width window.

### 4.7 Finish

- Tick HIVE_MIND.md §14.
- In PARTY_GAMES_BUILD.md, mark lane E Done and add its notes.
- Commit, push the branch, and open a pull request. The owner reviews it
  before anything merges.

## 5. Things that are easy to get wrong

- **The host is a viewer.** Their page is screen-shared, so they get no more
  than a player before the reveal.
- **The sort view is built from distinct spellings only.** Never add counts,
  names, save order, or ids that encode them.
- **Near spellings merge on their own** (owner's decision): `yoghurt` and
  `yogurt` arrive as one chip. Some different words merge too
  (`money`/`monkey`); the host's Split is the fix.
- **One answer per player.** Saving again replaces it, but keeps the
  original save time.
- **Scoring is settled.** `max(0, 10 − 2 × (s − 1))`, plus `s` for the hive
  (the largest group, size ≥ 2, ties all count), × 2 in the final round. It
  is already in `hmrules`; don't re-derive it in the room.

## 6. Done means

- [ ] `.venv/bin/python -m pytest -q` passes, with the three new test files.
- [ ] The leak test fails when a leak is injected on purpose.
- [ ] A full game plays through the real app.
- [ ] It is wired into `main.py`, with its card on the hub.
- [ ] Every stage has been looked at in a browser at phone width.
- [ ] HIVE_MIND.md §14 is ticked, the build log is updated, and the PR is open.
