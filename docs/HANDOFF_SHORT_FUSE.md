# Short Fuse — implementation handoff

For whoever finishes Short Fuse: a person, or an agent given this file. It
says where the build stopped, what is left in order, and how to know you are
done. The game's rules are in [SHORT_FUSE.md](SHORT_FUSE.md); this file is
only about finishing the build.

Branch: `feature/short-fuse`. State as of 18 December 2026.

- `feature/short-fuse` was cut from `feature/party-game-specs`, which holds the
  specs, the shared base, the dictionary and the finished Read the Room. The
  unfinished Short Fuse files listed below exist only on `feature/short-fuse`.
- Open your pull request against `main` if `feature/party-game-specs` has
  merged by then; if not, open it against `feature/party-game-specs`. This
  repo merges with merge commits, so either way the pull request shows only
  your work.
- To pick up later changes, merge `main` (or `feature/party-game-specs`) into
  your branch. Don't rebase a branch that is already pushed, and never
  force-push.

Short Fuse is the only real-time game of the three: several bombs go round a
ring of players at once, each burning a hidden random fuse. That makes it the
hardest to finish, and the one whose security rule matters most:
**no client may ever learn when a fuse will go off.**

## 1. Where it stands

**Done, tested and committed. Build on these; don't rewrite them.**

| Piece | Files | Tests |
| --- | --- | --- |
| The words: prompt index, word checks, examples, block list | `backend/sfwords.py`, `backend/data/words/blocked.txt` | `tests/test_sfwords.py` |
| The pure rules: round clock, fuses, the ring, hearts, Spark cards, points, badges, rate limit | `backend/sfrules.py` | `tests/test_sfrules.py`, 95 pass with the words |
| Live typing as lightweight events: `server.emit(...)` and a hook returning `False` to skip the snapshot | `backend/partyserver.py`, `frontend/party-common.js` | `tests/test_partyserver_events.py` |
| The shared base every party game uses | `backend/partyseats.py`, `backend/partyserver.py`, `frontend/party-common.js`, `frontend/party.css` | `tests/test_party*.py` |
| Settings | the `SF_*` block in `backend/config.py` | |
| **Read the Room, finished end to end**: your model for structure | `backend/rrroom.py`, `backend/rrserver.py`, `frontend/readroom*`, `tests/test_rr*.py` | 285 pass |

**Written, partly tested** (committed as work in progress):

| File | State |
| --- | --- |
| `backend/sfroom.py` (802 lines) | The whole state machine: phases `lobby`, `playing`, `paused`, `over`, `final`; a boom is a per-bomb beat, not a phase. Its docstring summarises the design. |
| `backend/sfserver.py` (114 lines) | Wires `PartyServer` with no prompt bank. Player moves are `word`, `typing` and `bet`. Host actions are `rounds`, `hearts`, `start`, `pause`, `resume`, `letters` and `next`. |
| `tests/test_sfroom.py` (750 lines) | 52 pass, **2 fail**; see §4.1. |
| `SF_ROUNDS_MAX`, `SF_LIVES_MIN`, `SF_RECENT_WORDS`, `SF_STALL_SECONDS` in `config.py` | Added by the same work. |

**Missing:**

1. The two failing tests, fixed (room or test, whichever is wrong).
2. `tests/test_sfserver.py` and `tests/test_sf_snapshot_leaks.py`.
3. **Every screen:** `frontend/shortfuse.html`, `shortfusehost.html`,
   `shortfuse.js`, `shortfusehost.js` and `shortfuse.css`. A
   `shortfuse-common.js` is fine if both pages share drawing code, as Read
   the Room's does.
4. Wiring it in: `backend/main.py` and the hub card (§4.6).
5. A run through the real app, then in a browser.

## 2. Read first, in this order

1. `CLAUDE.md` (the repo's rules) and `docs/CONTRIBUTING.md`.
2. [PARTY_GAMES.md](PARTY_GAMES.md): what the party games share, and **§3,
   the design language**. The owner cares about this: the games must look
   like Bullshit Quiz (thick ink outlines, hard offset shadows, flat toon
   colours, Lilita One and Nunito, the halftone purple field).
3. [SHORT_FUSE.md](SHORT_FUSE.md) in full, especially §4 (ring and bombs), §6
   (the fuse), §11 (live typing), §12 (visibility), §13 (screens) and §17
   (edge cases).
4. [PARTY_GAMES_BUILD.md](PARTY_GAMES_BUILD.md): the build log, with the API
   notes for `sfwords`/`sfrules` (lane D) and the shared base (lane A).
5. The docstring of `backend/partyserver.py`, including the **lightweight
   events** section.
6. Read the Room, which is finished: `rrroom.py`, `rrserver.py`, the
   `frontend/readroom*` files and the `tests/test_rr*.py` files. Copy its
   patterns.
7. Then the Short Fuse draft: `backend/sfroom.py`, `backend/sfserver.py`,
   `tests/test_sfroom.py`.

## 3. Rules while you work

- `git pull --rebase origin feature/short-fuse` before you start; work on the branch above; small
  commits. **No co-author trailers, "Generated with" footers or tool
  credits in commits, pull requests, code or docs: the owner's standing
  rule.**
- Don't edit Bullshit Quiz, Guess Who or The Relay files, or `toon.css`.
  Keep any change to the shared base additive, and keep
  `tests/test_partyserver.py` passing.
- Every number comes from the `SF_*` block in `backend/config.py`.
- Player text goes into the page through `textContent`, never `innerHTML`.
- The environment: `.venv` with the project installed (`python3 -m venv
  .venv && .venv/bin/pip install -e ".[test]"` if it is missing). Tests:
  `.venv/bin/python -m pytest -q <files>`. The full suite takes about a
  minute.

## 4. The work, in order

### 4.1 The two failing tests

`.venv/bin/python -m pytest -q tests/test_sfroom.py`:

- `test_pause_freezes_every_fuse_and_the_stage_and_resume_restores_them_exactly`
  fails with an `IndexError: list index out of range`.
- `test_a_full_round_to_a_winner` fails with `assert ... lives == ... lives
  == 1`, where one player still has 2.

Work out whether the room or the test is wrong. SHORT_FUSE.md and
`sfrules` are the authority. Pause must store each fuse's remaining time on
the round clock (`sfrules.RoundClock`), so Resume restores it exactly.

### 4.2 Review the room against the spec

Look hardest at these:

- **What `public()` sends (§12).**
  - **Never, for any viewer:** a fuse's go-off time, its length, or anything
    derived from them, such as seconds left.
  - **Public:** the round clock and the stage.
  - **Only to the player they belong to:** their own refusals and their
    Spark letters.
  - **Ghost bets:** private until the round ends.
- **The minimum hold:** `sfrules.on_arrival` must be called on every pass
  and on New letters.
- **Passing (§4):** skips Ghosts, holders and reconnecting players; no player
  ever holds two bombs; the bomb count drops as players go out.
- **Leaving (§17):** a holder who drops keeps burning; anyone gone longer
  than the grace period is out for the round; the round pauses itself if
  everyone still in is reconnecting.
- **Live typing:** goes out through `server.emit({"type": "typing", ...})`
  with the hook returning `False`, so no full snapshot is broadcast. It
  carries only what everyone may see.

### 4.3 Tests

- **`tests/test_sf_snapshot_leaks.py`**: copy `test_rr_snapshot_leaks.py`'s
  method. Build two rooms identical except for their fuse draws, drive both
  through a whole round with the same moves until one of them booms, and
  assert that every viewer's snapshots and every emitted event are identical
  up to that moment. Also assert that no snapshot carries a word list or
  prompt counts. Then check the test by injecting a deliberate leak (for
  example, a "left" field on a bomb) and seeing it fail.
- **`tests/test_sfserver.py`**: copy `test_rrserver.py`. Cover the pages,
  the host key, joining, a word played over the socket with its refusal
  reasons, and typing events reaching other sockets.

### 4.4 The screens

These are the biggest job. SHORT_FUSE.md §13 lists every stage.

**The phone** (`shortfuse.html`, `shortfuse.js`):

- **The keyboard:** the word field stays on screen and focused for the whole
  round. iOS opens the keyboard only on a tap, so it must not wait for a bomb
  to arrive. It sets `autocomplete="off" autocorrect="off"
  autocapitalize="off" spellcheck="false" enterkeyhint="send"`. While you are
  not holding a bomb, typing goes nowhere and the field says so.
- **Holding a bomb:** the stage turns pink, with the letters in a giant
  tilted sticker. A refusal shakes the field and shows the reason as text.
  Then DEFUSED! on a good word; on a boom, the BOOM burst and "you could have
  played …".
- **Waiting:** "Nearest bomb: N seats away", then NEXT! with a buzz one seat
  out.
- **The Spark card:** eight letter tiles, the lit ones filled with a tick.
- **The feed:** each bomb's holder, letters and live typing.
- **As a Ghost:** the bet picker.

**The shared screen** (`shortfusehost.html`, `shortfusehost.js`):

- **The lobby:** join card, roster, Rounds, Hearts, Start.
- **The ring:** every player as a chip round an oval, with their name,
  hearts (filled and hollow, so not colour alone) and Spark progress. Chips
  shrink to initials at large counts; the holder's chip is raised with the
  full name.
- **The bombs:** round ink bombs with sparking fuses in the stage colour,
  with the letters sticker and live typing beside the holder.
- **The middle:** the stage name and clock, "N of M still in", and the last
  eight good words.
- **Controls and endings:** Pause, New letters per bomb, the BOOM, the end
  of a round with badges, bets and the leaderboard, and the final.

**The stylesheet** (`shortfuse.css`):

- Only `sf-` classes and toon tokens, no literal colours.
- The ring and the bombs drawn as inline SVG, with 4px ink strokes and
  offset shadows.
- The stage colours go green, orange, then pink with the SHORT FUSE! burst.
  The stage name is always printed as well.
- **The sizzle, and every animation, runs at one steady rate per stage and
  never speeds up as a fuse runs down.** A speed-up would leak the fuse.
- Every moment ends in a still frame that says everything (reduced motion).

Replay real snapshots and events through both pages before trusting them.
Read the Room's lane used a small stub DOM kept outside the repo. Check for
thrown errors, stray `undefined`, `NaN` or `null` in the text, and buttons
that send the wrong action.

### 4.5 Startup

`sfserver` should call `sfwords.load()` when it starts (about 0.6 s, about
3 MB), so the first deal is instant. Check that it does.

### 4.6 Wire it in

In `backend/main.py`, mirror the `rrserver` lines:

```python
from backend import (..., rrserver, sfserver)            # the import list

sfserver.server.startup()                                 # in lifespan, before yield
sfserver.server.shutdown()                                # after yield

app.include_router(sfserver.router)       # SHORT FUSE (docs/SHORT_FUSE.md)
```

In `frontend/hub.html`, add this card last. `hub-game--yellow` exists.

```html
      <li class="hub-game hub-game--yellow">
        <a class="hub-game__hit" href="/shortfuse">
          <span class="hub-game__tag">Everyone</span>
          <h2 class="hub-game__name">Short Fuse</h2>
          <p class="hub-game__blurb">Bombs go round the circle. Type a real word with the letters on yours before it goes off in your hands.</p>
          <span class="hub-game__go">Join with a code</span>
        </a>
      </li>
```

Add Short Fuse to the hub's `<meta name="description">` as well.

### 4.7 Play it

1. **The full suite:** `.venv/bin/python -m pytest -q`. It must all pass.
2. **A game through the real app**, in a throwaway script outside the repo:
   - Start `TestClient(backend.main.app)`, with `RELAY_DB_PATH` and
     `RELAY_SHORTFUSE_DB` set to `:memory:`.
   - Create accounts with `accounts.create_user(...)` and
     `accounts.create_session(...)`.
   - Players join with `POST /api/shortfuse/join`; the host connects to
     `/ws/shortfuse?as=host&host_key=dev`.
   - Bots that play a word from `sfwords` when they hold a bomb, and
     sometimes don't, make a round run to a winner.
3. **In a browser:**
   - Run `uvicorn` on a throwaway database, with `/shortfusehost?key=dev` as
     the host and players in other windows.
   - Check the phone layout at phone width, and that typing on one window
     shows live on the others.

### 4.8 Finish

- Tick SHORT_FUSE.md §18.
- In PARTY_GAMES_BUILD.md, mark lane G Done and add its notes.
- Commit, push the branch, and open a pull request. The owner reviews it
  before anything merges.

## 5. Things that are easy to get wrong

- **The fuse is the secret.** That rules out a countdown, a "seconds left",
  a fuse length in a payload, and an animation or sound that speeds up near
  the end. The client shows sparks at a steady rate for the stage.
- **The server's clock is the only clock.** A word arriving at or after the
  go-off moment is too late (`sfrules.gone_off`, checked before the word).
- **Pause is the round clock stopping.** Every fuse is stored as a
  round-clock time, so one pause freezes every fuse and the stage together.
- **The dictionary never leaves the server**, nor do the prompt index or
  its difficulty counts.
- **The host is a viewer.** Their page is screen-shared, so it gets no secret
  a player wouldn't.
- **The shared screen lags** behind a call's screen-share by about a second.
  Every phone must carry the round's live state itself.

## 6. Done means

- [ ] `.venv/bin/python -m pytest -q` passes, with `test_sfroom.py` fully
      passing and the two new test files.
- [ ] The leak test fails when a fuse leak is injected on purpose.
- [ ] A full round plays to a winner through the real app.
- [ ] It is wired into `main.py`, with its card on the hub.
- [ ] Every stage has been looked at in a browser at phone width, including
      live typing across two windows.
- [ ] SHORT_FUSE.md §18 is ticked, the build log is updated, and the PR is
      open.
