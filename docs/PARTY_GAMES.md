# Party games — what Hive Mind, Read the Room and Short Fuse share

Version: 0.1 draft, for the owner's decisions  
Date: 18 December 2026  
Purpose: the common shape of three new Game Night games for a room of 15 to 20
people, so each game's own spec only has to say what is different.

| Game | One line | Spec |
| --- | --- | --- |
| **HIVE MIND** | A prompt, three answers each, and you score for every person who thought the same thing. | [HIVE_MIND.md](HIVE_MIND.md) |
| **READ THE ROOM** | Answer a question, then guess how the room answered it. Your answer is never wrong; your guess can be. | [READ_THE_ROOM.md](READ_THE_ROOM.md) |
| **SHORT FUSE** | Bombs go round the circle. Type a real word containing the letters on yours, or it goes off in your hands. | [SHORT_FUSE.md](SHORT_FUSE.md) |

Nothing here is built. Every number is a proposal, and every rule a game's
spec marks **Proposed** is waiting for the owner, the way Bullshit Quiz's open
questions were settled in [BULLSHIT_QUIZ.md](BULLSHIT_QUIZ.md) §0.

---

## 1. Why these three, for this many people

With 15 to 20 players, a game that takes turns leaves nineteen people
watching one. All three games are built around one rule instead:

**Everybody acts at once.** Every phone has something to do in every round,
and the shared screen turns what everyone did into one moment the call reacts
to together.

Four more rules follow from it, and each game's spec checks itself against
them:

1. **Nobody sits out a round.** Hive Mind and Read the Room have no
   elimination at all. Short Fuse has elimination, because the genre does, and
   gives the people who are out something to do (its §9).
2. **A round is short.** About a minute of input, then a reveal. A clock
   closes every input step, so the room never waits on its slowest phone.
3. **The game is about the people in the room.** Hive Mind and Read the Room
   reveal *who* answered *what*; that is the laugh. Neither has a right answer
   to look up.
4. **No skill floor.** Nobody needs to know anything to score in Hive Mind or
   Read the Room. Short Fuse rewards a good vocabulary, but every prompt it
   deals has hundreds of answers.

They also cover different ground from the games already on the site: Guess Who
is "who is this about?", Bullshit Quiz is "who is lying?", The Relay is a
puzzle race. These three are "think alike", "predict the room" and "think
fast".

## 2. The shape they share with Bullshit Quiz

Each game is built the way Bullshit Quiz is. Read `backend/bsroom.py`'s
docstring and [BULLSHIT_QUIZ.md](BULLSHIT_QUIZ.md) §0.1 first; this section
lists only what carries over.

### 2.1 A room, not a Match

Each game is its own room module, deliberately not a `Match`, for the reasons
`backend/quizroom.py`, `backend/duelroom.py` and `backend/bsroom.py` give: no
teams, no levels, no currency, no Grandmaster. One room per game, one game
night at a time.

The room is a state machine and nothing else. It keeps no clock: everything
time-based takes `now` from the caller, and the server calls `tick(now)` on a
short interval so clocks run out on their own.

### 2.2 Joining: an account and a code

Exactly as Bullshit Quiz does it (its §0, "Who plays", 21 October 2026):

- Players sign up or sign in to Game Night (`backend/accounts.py`) and join
  with the host's four-character **join code**. A shared link
  (`/hivemind?code=K7QM`) fills the code in.
- The account is the seat. Signing in on any device and opening the game
  resumes it.
- The in-game name is the player's first name, plus a last initial when two
  players share one.
- No roster file, no email addresses, no invitation links, and nothing that
  can send mail. Each game's seat module carries the same guard test as
  `tests/test_bsroster_guards.py`: it never imports `backend/mailer.py`.
- The code, and any settings the host chose, survive a restart. Only **New
  game night** makes a new code.
- Once the game has started, the code lets nobody else in. A latecomer sees
  "The game has started", as in Bullshit Quiz.

### 2.3 A host who does not play

A separate, non-playing host runs each game from its host page, behind a host
key (`RELAY_HIVEMIND_HOST_KEY`, `RELAY_READROOM_HOST_KEY`,
`RELAY_SHORTFUSE_HOST_KEY`; the default is `dev`, which is no secret in a
public repo).

**The host page is the shared screen.** Game Night is played on a group call,
and the host shares this page. So, as in Bullshit Quiz, **the host gets no
more than a player** until the reveal. Anything only the host may see (a
review panel, a history) is folded away by default and labelled as unsafe to
show while screen-sharing.

The host presses every step of a round. Clocks are the only thing that move
on their own: an answer clock running out, or a fuse.

Every game has the same core host tools, named and behaving as in Bullshit
Quiz's §0.1 step 7:

- **Remove** on a lobby chip, for somebody who joined by mistake.
- **Mark gone** on a player's chip mid-game: the leaving rule, applied now.
- **New game night**: everyone cleared and a new code. Not undoable.
- **Reset the room**, with **Undo** for 10 seconds.
- **+15 s** and **Close now** on any answer clock (Short Fuse has **Pause**
  instead: its §6.4).

### 2.4 Leaving never stalls the game

The Bullshit Quiz rule, unchanged. A dropped socket first marks the seat
*reconnecting*, because phones drop it whenever the screen locks. Only after
the grace period (`*_GRACE_SECONDS`, 30 seconds) is the player *gone*. Nobody
waits on a gone player. They keep their seat and score, and they are back the
moment they reopen the page. Each game's spec says what "not waited on"
means for its own rounds.

### 2.5 `public()` is the security boundary

Every snapshot is built per viewer by the room's `public(viewer)`, and the
client draws only what it is sent. Hiding something with CSS is not hiding it.
Each spec lists its own secrets: other players' answers before the reveal in
Hive Mind and Read the Room; the fuse time and the dictionary in Short Fuse.
Each game ships a test that drives a room through every phase and scans every
viewer's snapshot for them.

### 2.6 The prompt bank (Hive Mind and Read the Room)

Both games need a stream of prompts, and both get it the same way:

- **A built-in deck** in a data file, about 150 prompts, each tagged
  `family` or `spicy`. The host chooses whether spicy prompts are in tonight.
- **The host's own prompts**, typed in the lobby.
- **Players' prompts, optional.** Each player may write up to two. They are
  the best prompts, because they are about the group ("Name something Tunde
  says every single game night").
- **The host reviews blind**, with Bullshit Quiz's four tags and its weighted
  draw (`bsquiz.plan_rounds`, `BS_TAG_WEIGHTS`): Fascinating, Mid ground, Bland,
  Leave out. Player prompts are shown with no author, as in `bsroster.review()`.
- **Start the game** draws tonight's rounds from the tagged pool. Built-in
  prompts count as tagged Mid ground unless the host retags them.

Short Fuse needs no bank: its prompts are letter sequences drawn from the
dictionary.

### 2.7 Scores and the end

A running leaderboard after every reveal (`.bs-board`), and a final screen
with the standings. A final tie gives joint winners. None of the three games
takes points away, so no total goes below zero.

## 3. The design language

The three games are drawn in **TOON**, the house style in `frontend/toon.css`
that Bullshit Quiz and the hub already use. A new screen should look like it
belongs to the same evening as Bullshit Quiz without anybody being told so.

### 3.1 The rules of the look

- Pages opt in with `<body class="bs">` and load the same fonts, then
  `toon.css`, then their own stylesheet. The game's stylesheet only **adds**;
  it never restyles a toon component.
- Every surface takes its outline, shadow and corners from the three tokens:
  `--bs-line`, `--bs-shadow` (or `--bs-shadow-sm`) and `--bs-radius`. A new
  card that invents its own border is a bug.
- Colours come from the tokens only: `--bs-yellow`, `--bs-cyan`, `--bs-pink`,
  `--bs-green`, `--bs-orange` on `--bs-paper`, inked with `--bs-ink`, on the
  halftone `--bs-field`. No literal hex values in a game's stylesheet.
- Display text in Lilita One (`--bs-display`), everything else in Nunito
  (`--bs-body`) at weight 800 and up.
- **Colour is never the only carrier of meaning** (CONTRIBUTING.md §2b). Two
  sides are also labelled A and B; a struck answer is also crossed out; a
  player who is away is also hollow, as on `.bs-roster__dot`.
- Motion uses the toon keyframes: `bs-pop` for a stage arriving, `bs-boing`
  for a number landing, `bs-spin-in` for a stamp. `toon.css` switches all
  animation off under `prefers-reduced-motion`, so no fact may exist only as
  an animation. A reveal that animates must also end in a still frame that
  says everything.
- Every string a player wrote goes in through `textContent`, never
  `innerHTML`.

### 3.2 Components to reuse, not rebuild

| Need | Use |
| --- | --- |
| The page header | `.bs-bar` with a two-sticker `.bs-logo` (top sticker yellow, bottom pink) and a `.bs-chip` for the player's name |
| One screen of the flow | `<section class="bs-stage">`, one per state, swapped by `hidden` |
| Headline and line under it | `.bs-title`, `.bs-sub` |
| A count or a label that should pop | `.bs-sticker` (tilted 5°) |
| Anything grouped | `.bs-card` with a `.bs-label` |
| The main action | `.bs-btn--go` (green). Secondary: `.bs-btn--ghost`. Inline: `.bs-btn--inline` |
| A typed answer | `.bs-field` |
| An error or a nudge | `.bs-error` under the field, or the `.bs-toast` |
| A big moment | the comic burst (`.bs-burst`, "IN THE BANK!") |
| A clock | `.bs-clock--talk` in a card, `.bs-clock--big` on its own |
| How many have locked in | `.bs-meter` |
| Standings | `.bs-board` |
| The host's player chips | `.bs-roster`, solid dot when connected, hollow when away |

Classes a game adds are prefixed with its own initials, so they never collide
with toon's `bs-` or each other: `hm-` (Hive Mind), `rr-` (Read the Room),
`sf-` (Short Fuse).

### 3.3 The voice

Copy reads the way Bullshit Quiz's does: short, second person, plain, a
little cheeky. Buttons say what happens ("Lock it in", "Put it in the bank").
Titles shout in sentence case, and the bursts shout in capitals ("IN THE
BANK!"). Explanations come in one line, under the thing they explain.

### 3.4 Each game's signature

Each game gets one visual that is its own, built from the same ink outlines
and hard shadows:

- **Hive Mind**: the honeycomb. The lock-in meter is a cell per player that
  fills yellow, and the reveal stacks the room's answers into combs.
- **Read the Room**: the split bar. The same bar is the input (drag the
  divider to predict the split) and the reveal (the real split fills it, and
  everybody's guess is a pin).
- **Short Fuse**: the ring. Every player is a chip around the shared screen,
  and the bombs sit by whoever holds them, fuses sparking.

### 3.5 On the hub

Each game gets a `.hub-game` card on `frontend/hub.html`, tagged "Everyone".
The hub has colour modifiers for yellow, cyan and pink. Proposed: add
`hub-game--orange` (Hive Mind, for honey) and `hub-game--green` (Read the
Room), and let Short Fuse take yellow for its spark. That is six cards on five
colours, so one repeat cannot be avoided; yellow repeats furthest from The
Relay's card.

## 4. Where things live

Each game is four backend files, five frontend files and a guard test,
following Bullshit Quiz's split:

| Part | Bullshit Quiz | Hive Mind | Read the Room | Short Fuse |
| --- | --- | --- | --- | --- |
| Rules (pure functions) | `bsquiz.py` | `hmrules.py` | `rrrules.py` | `sfrules.py` |
| Room (state machine, `public()`) | `bsroom.py` | `hmroom.py` | `rrroom.py` | `sfroom.py` |
| Seats and saved settings | `bsroster.py` | `partyseats.py`, `partybank.py` (shared) | `partyseats.py`, `partybank.py` (shared) | `partyseats.py`, `partybank.py` (shared) |
| Pages, REST, socket | `bsserver.py` | `hmserver.py` | `rrserver.py` | `sfserver.py` |
| Player page | `/bullshit` | `/hivemind` | `/readroom` | `/shortfuse` |
| Host page | `/bullshithost` | `/hivemindhost` | `/readroomhost` | `/shortfusehost` |
| Socket | `/ws/bullshit` | `/ws/hivemind` | `/ws/readroom` | `/ws/shortfuse` |
| Config block | `BS_*` | `HM_*` | `RR_*` | `SF_*` |

Frontend, per game: `<game>.html`, `<game>host.html`, `<game>.js`,
`<game>host.js`, `<game>.css` and `<game>-common.js`.

Short Fuse adds the dictionary: `sfwords.py` and a word list under
`backend/data/` (its §5).

### 4.1 Lift the shared half once (proposed)

Three more games would mean three more copies of the game-agnostic half of
`bsroster.py` (account, code, seat) and of `bullshit-common.js` (`h`,
`connect`, `play`, `buzz`, `muteButton`, `clock`, `meter`, `leaderboard`).
Proposed: when Hive Mind is built, lift those pieces into
`backend/partyseats.py` and `frontend/party-common.js` in their own PR, with
Bullshit Quiz moved onto them and its tests unchanged. That PR touches
Bullshit Quiz's files, so it needs that lane's owner to sign it off.

### 4.2 The sanctioned shared edits

Each game touches three shared files, one small edit each, called out in its
PR as CONTRIBUTING.md §2 asks: its config block in `backend/config.py`, one
`include_router` line in `backend/main.py`, and its card on
`frontend/hub.html`.

## 5. Build order

1. **Hive Mind first.** It has the least new machinery: text in, grouping,
   one reveal. It is also where §4.1's shared pieces get lifted.
2. **Read the Room second.** It reuses the prompt bank and the shared
   pieces; what is new is the split bar and its scoring.
3. **Short Fuse last.** It is the only one that runs in real time, and it
   needs the dictionary.

## 6. What every game ships with

- Unit tests for its rules module, with each worked example in its spec as a
  test.
- State-machine tests for its room, every phase and every host step.
- The snapshot-leak test (§2.5).
- The mailer guard test (§2.2).
- Server tests for join, the host key and the socket.
- `python3 -m pytest` passing, and a smoke run with a host tab and three
  player tabs.
