# Read the Room — Game Definition and Handoff

Version: 0.1 draft, for the owner's decisions  
Date: 18 December 2026  
Purpose: give a builder the complete game: rules, scoring, what each screen
shows, what each viewer may know, and the numbers to start from.

Read [PARTY_GAMES.md](PARTY_GAMES.md) first. It covers what this game shares
with Bullshit Quiz (joining, the host, leaving, the look) and is not repeated
here.

## 0. Decisions proposed, awaiting the owner

| Question | Proposal |
| --- | --- |
| What a round asks | **Two kinds of prompt.** A **Split** has two sides ("Pineapple on pizza?" Yes / No). A **Scale** runs from 1 to 10 ("How scary are geese?"). §4 |
| What each player does | **Answers, and predicts the room**: how many will pick side A, or where the room's average will land. §5 |
| What scores | **Only the prediction.** Ten points, minus one for every person you were off by (Split) or every half-point (Scale). Your own answer is never wrong. §7 |
| Bullseye | **Exactly right is worth 5 more** (`RR_BULLSEYE_BONUS`). §7 |
| A decision with stakes | **Two Doubles per game** (`RR_DOUBLES`): spend one to double a round's points, before you lock. §6 |
| The final round | **Counts double** (`RR_FINAL_MULTIPLIER`). |
| Names on the reveal | **Shown**, because who said what is the fun. A prompt the host marks **Hide names** reveals only the numbers. §9 |
| Where prompts come from | **The shared prompt bank** (PARTY_GAMES.md §2.6). Player-written prompts about the group are the best ones. |
| Timers | **A 40-second clock** (`RR_ANSWER_SECONDS`) to answer and predict. The host presses every other step, including both halves of the reveal. |

## 0.1 Running a session

Where things live: rules `backend/rrrules.py`, room `backend/rrroom.py`, seats
and prompts the shared `backend/partyseats.py` and `backend/partybank.py`, routes `backend/rrserver.py`, screens
`frontend/readroom*.{html,js,css}`, the deck `backend/data/readroom_deck.json`.

1. Set `RELAY_READROOM_HOST_KEY` and open `/readroomhost`. Set **Rounds
   tonight** (default 12) and **Spicy prompts**. Share the join link.
2. Players sign in, join, and may write up to two prompts, choosing Split or
   Scale for each.
3. Open **Review the prompts** (folded; not while screen-sharing). Tag them,
   tidy them, and tick **Hide names** on any that are too personal to show who
   said what.
4. **Start the game** (at least three players).
5. Each round the host presses **Open** (after reading the prompt out), and the
   clock runs. Then **Reveal the room** (the real answers), **Show the
   guesses** (the predictions and the points) and **Next round**. **+15 s** and
   **Close now** on the clock.

A round runs about 90 seconds. Twelve rounds fill about 20 minutes.

## 1. Read this first

Read the Room is a game about knowing your friends. Every round asks
something everybody has an opinion on, and the opinion scores nothing. The
score is for guessing how everybody else answered.

It works better the bigger the room is. With 20 people the split on
"Pineapple on pizza?" is a real number worth predicting, and the reveal
settles arguments the group has been having for years.

## 2. The concept

A prompt goes up: "Pineapple on pizza?" Everyone answers on their phone
(**A: Yes, obviously** or **B: Absolutely not**), and then predicts the room
by dragging a divider along a bar with one cell for each player: "7 of us say
YES, 11 say NO."

When everyone has locked in, the host reveals the room. The bar fills with
the real answers, a named cell per person, and the numbers land. Then the
guesses drop onto the bar as pins, the closest one is crowned **MIND
READER**, and everybody's points go up.

Scale prompts work the same way on a number line. Each answer stacks above
its number from 1 to 10, the room's average slides into place, and the pins
drop around it.

## 3. Game length and player count

- At least three players (`RR_MIN_PLAYERS`); designed for 8 to 30
  (`RR_MAX_PLAYERS`).
- The host sets the number of rounds, **R** (`RR_ROUNDS_DEFAULT` 12, at most
  `RR_ROUNDS_MAX` 40).
- The last round counts double, and its prompt screen says so.

## 4. Prompts

**Split.** A question and two sides, each a short label of at most
`RR_SIDE_MAX` (30) characters. The sides are always labelled A and B as well,
so colour is never the only way to tell them apart.

- "Pineapple on pizza?" A: Yes, obviously. B: Absolutely not.
- "Would you rather fight one horse-sized duck, or a hundred duck-sized
  horses?" A: One big duck. B: A hundred tiny horses.
- "Have you ever pretended to be on the phone to avoid someone?" A: Yes.
  B: Never.

**Scale.** A question and labels for the two ends of 1 to 10.

- "How scary are geese?" 1: Not at all. 10: Terrifying.
- "How good is Tunde's jollof, honestly?" 1: Tragic. 10: Award-winning.

At most `RR_PROMPT_MAX` (100) characters for the question. A Scale's two end
labels have the same limit as a Split's sides, `RR_SIDE_MAX`. Both sides (or
both ends) are needed, and they must say different things.

## 5. A round, from a player's side

1. **Answer.** Split: tap A or B. Scale: tap a number from 1 to 10.
2. **Predict.**
   - Split: "How many of us will say A?" The bar has one cell per player in
     the round. Drag the divider, or use − and +. The labels under it say
     "7 say YES · 11 say NO".
   - Scale: "Where will the room's average land?" A slider from 1.0 to 10.0
     in steps of 0.1, with − and +.
3. **Double**, optionally: "Double this round (2 left)".
4. **Lock it in.** Both an answer and a prediction are needed. A lock is
   final, as in Bullshit Quiz: an answer can't be changed once anybody could
   have seen that you locked.

Your own answer is part of the room you are predicting. You count yourself.

## 6. Doubles

Each player has `RR_DOUBLES` (2) for the whole game. Spending one doubles
that round's points, the Bullseye bonus included. It is spent when you lock,
whatever happens next. A void round (§12) never costs anybody a Double: it is
void only when nobody locked in, so nobody can have spent one on it. The
rules list the Doubles each scored round used (`RoundResult.spent` in
`backend/rrrules.py`), and the room charges for exactly those.

It is the game's one decision with stakes: you spend a Double on the prompt
you think you can read best.

## 7. Scoring

All arithmetic is exact (`fractions.Fraction`). "Rounded" means rounded half
up, never Python's `round`, which rounds halves to even.

### 7.1 Split

```text
m      = players in the round when it opened (the cells on the bar you predicted on)
n      = players who locked in
a      = how many of them chose A
p      = your prediction: how many of m say A

off    = | p/m − a/n | × n, rounded           (the people you were off by)
points = max(0, RR_MAX_POINTS − off)          (RR_MAX_POINTS = 10)
         + RR_BULLSEYE_BONUS if off = 0       (5)
         × 2 if you spent a Double
         × 2 in the final round
```

Usually `m` and `n` are the same, and `off` is simply the difference between
your guess and the real count. They differ only when somebody was in the
round when it opened but did not lock in (Example B).

### 7.2 Scale

```text
avg    = the mean of the locked answers
p      = your prediction, 1.0 to 10.0

off    = | p − avg | × 2, rounded             (each half-point off costs one)
points = max(0, RR_MAX_POINTS − off)
         + RR_BULLSEYE_BONUS if off = 0
         × 2 for a Double, × 2 in the final round
```

The average is shown to one decimal. The score uses the exact value.

### 7.3 Badges

Badges are for the reveal. They are worth no points.

- **BULLSEYE**: on every pin with `off` = 0.
- **MIND READER**: on the pin or pins with the smallest `off` in the round
  (the whole number, after rounding, so a tie shares it), if anybody scored
  at all.
- **LONE VOICE**: Split, the only player on their side. Scale, the answer or
  answers furthest from the average, if at least `RR_OUTLIER_GAP` (4) away.
  Not awarded on a Hide names prompt, nor with fewer than three answers
  locked (§12).

### 7.4 Totals

Round points add to a running total. Nothing is deducted. The highest total
after the last round wins; a tie gives joint winners.

## 8. Round flow

The room's phases:

```text
lobby      players join and may write prompts; the host reviews and starts
prompt     the prompt is up; nothing can be answered yet
answering  the clock runs; players answer, predict and lock
room       the real answers are shown; predictions are not
guesses    every prediction, every badge, every score
final      no rounds left: the standings and the winner(s)
waiting    fewer than three players online; the host retries
```

1. **Prompt.** The host reads it out and presses **Open**. That fixes `m`,
   the players online at that moment.
2. **Answering.** `RR_ANSWER_SECONDS` (40). The clock closes early once every
   online player has locked.
3. **Room.** The host presses **Reveal the room**. Split: the bar fills, A
   from the left and B from the right, a cell per player with their name, and
   the counts land. Scale: each answer drops into the column above its number,
   then the average marker slides into place.
4. **Guesses.** The host presses **Show the guesses**. Every prediction drops
   onto the bar or the line as a pin with its owner's name. Then the badges,
   and each phone shows its own points.
5. The leaderboard, and **Next round**.

Revealing in two steps is the Bullshit Quiz order (its §8: the votes before
the truth). The room gets a beat to react to the answers before anyone is
scored.

## 9. Visibility

| Phase | Everyone sees | Only you see | Nobody sees |
| --- | --- | --- | --- |
| prompt | the prompt, the round number, the leaderboard | how many Doubles you have left | |
| answering | who has locked in | your answer, your prediction, your Double | anybody else's answer, prediction or Double, and any running split |
| room | every answer, with names (counts only on a Hide names prompt) | | every prediction |
| guesses | every prediction, Double, badge and score | | |

The live split is the secret that matters most. A snapshot that leaked
"9 A, 4 B so far" would turn the game into reading the screen. The
snapshot-leak test drives a room through every phase and checks that no
answer or prediction appears before its phase, on any key, for any viewer,
the host included.

**Hide names** hides the names on answers only, everywhere, including the
reveal snapshots. Predictions are always shown with names, since a guess
about the room says nothing about the guesser.

## 10. Screens

Everything is drawn from toon components (PARTY_GAMES.md §3). The header is
`.bs-bar` with the two-sticker logo **READ THE / ROOM**.

### 10.1 The split bar

The game's signature, used in three places: the phone's prediction, the
shared screen's reveal, and each phone's result.

- One cell per player, in a row, inside a `.bs-card` outline. Side A's cells
  are `--bs-yellow` with an A in them; side B's are `--bs-cyan` with a B.
- The divider is an ink bar with a round handle and the hard shadow. On a
  phone it is dragged, and − and + nudge it one cell.
- Pins are small stickers on stalks above the bar, each with a name, tilted
  like `.bs-sticker`. Close pins stack upwards instead of overlapping.
- The real split is the bar filling. A prediction is a pin. Those are never
  the same shape, so the two can't be mistaken for each other.

The scale's number line is the same idea: ten columns with the numbers under
them, answers stacking as cells, the average a tall ink marker with the value
in a sticker, and the guesses as pins.

### 10.2 The phone

| Stage | What is on it |
| --- | --- |
| Sign in, join, lobby | As Hive Mind: the burst **YOU'RE IN!**, up to two optional prompts (with a Split / Scale toggle and the side or end labels), the player count. |
| Prompt | The prompt card, and the sticker SPLIT, SCALE or FINAL ×2. "Get ready…" |
| Answering | The prompt and the clock. Two big option tiles for a Split (`.bs-option--yellow`, `.bs-option--cyan`, lettered A and B as Bullshit Quiz's options are) or a 1-to-10 grid for a Scale. Then the prediction bar or slider, the Double toggle with how many are left, and **Lock it in**, disabled until both parts are done. |
| Locked | "Locked in." Your answer and your guess, and the meter of who else has. |
| Room | The real split, as on the shared screen, with your own cell raised. |
| Guesses | Your pin against the truth, then your points in a `.bs-card--line`: "+15: bullseye" or "+8: two off" (people, on a Split). A Scale says how far out the guess was on the scale: "+8: 1.0 off". A Double and the final round are named: "+32: two off, doubled, final ×2". |
| Final | The leaderboard and the burst. |

### 10.3 The shared screen (host page)

| Stage | What is on it |
| --- | --- |
| Lobby | The join card, the roster chips, **Rounds tonight**, **Spicy prompts**, the folded review, **Start the game**. |
| Prompt | The prompt as the title, its two sides or end labels, the kind sticker, **Open**. |
| Answering | The prompt, the big clock, and a `.bs-meter` with "12 of 18 locked in". Under it the roster chips light up as each player locks. Nothing about which way anyone went. |
| Room | The split bar filling, or the number line stacking. The counts land with `bs-boing`. **Show the guesses**. |
| Guesses | The pins dropping, the badges stamped on (`.bs-stamp`, `bs-spin-in`), then the leaderboard and **Next round**. |
| Final | The standings, the burst, **New game night**. |

## 11. Worked examples

### Example A: a Split

"Pineapple on pizza?" 18 players online when it opens (`m` = 18), all 18
lock in (`n` = 18), and 7 say A (YES).

| Player | Guessed | Off by | Points |
| --- | --- | --- | --- |
| Ama | 7 | 0 | 10 + 5 = **15** (BULLSEYE, MIND READER) |
| Ben | 9, Doubled | 2 | 8 × 2 = **16** |
| Chi | 14 | 7 | **3** |
| Dee | 0 | 7 | **3** |
| Eli | 18 | 11 | **0** |

Ben scored more than Ama while being further off. That is what spending a
Double well looks like.

### Example B: somebody does not lock in

The same prompt, but two of the 18 never lock: `m` = 18, `n` = 16, and 6 say A.

```text
Fay guessed 7:  | 7/18 − 6/16 | × 16 = 0.22  → 0 off → 15 (bullseye)
Gus guessed 6:  | 6/18 − 6/16 | × 16 = 0.67  → 1 off →  9
```

Gus guessed the A count exactly, and still was not a bullseye. Gus also
predicted that 12 would say NO, and only 10 did. As a share of the room, Fay's
7 of 18 was almost exactly the real 6 of 16. Comparing shares is what keeps
the prediction fair when the room shrinks after it was made.

### Example C: a Scale

"How scary are geese?" Ten players answer 3, 7, 8, 5, 9, 2, 6, 7, 4 and 9.
The average is 6.0.

| Player | Guessed | Off by | Points |
| --- | --- | --- | --- |
| Ama | 6.2 | 0.4 → 0 | **15** (BULLSEYE, MIND READER) |
| Ben | 6.3 | 0.6 → 1 | **9** |
| Chi | 5.0 | 2 | **8** |
| Dee | 8.5 | 5 | **5** |

The player who answered 2 is 4.0 from the average and gets LONE VOICE.

## 12. Edge cases and rulings

- **Nobody locks in**: the round is void and scores nothing. It costs nobody
  a Double: a Double is spent by locking, and nobody locked.
- **One player locks in**: the split is one side, entirely. It scores
  normally.
- **Only two lock in**: nobody gets LONE VOICE, on either kind. One on each
  side of a Split, or two answers either side of a Scale's average, are
  mirror images, so neither stands out. LONE VOICE needs three answers or
  more.
- **Everyone on one side**: the bar fills with one colour. Nobody gets LONE
  VOICE.
- **A player who goes away** after locking still counts, in the room and in
  the scores. One who had not locked is not waited on and is not in `n`.
- **A player who comes back mid-round** can still answer before the clock
  closes. They predict on the same bar of `m` cells as everybody else, even
  if they were not counted in `m`.
- **A Double with no points to double** (off by 10 or more) is still spent.
- **The final round and a Double** both apply: × 4.

## 13. Config (`backend/config.py`)

```python
# --- READ THE ROOM (docs/READ_THE_ROOM.md) ------------------------------
RR_MIN_PLAYERS = 3
RR_MAX_PLAYERS = 30
RR_PROMPT_MAX = 100
RR_SIDE_MAX = 30
RR_PROMPTS_PER_PLAYER = 2      # optional, reviewed blind
RR_ANSWER_SECONDS = 40
RR_EXTEND_SECONDS = 15
RR_ROUNDS_DEFAULT = 12
RR_ROUNDS_MAX = 40
RR_MAX_POINTS = 10
RR_BULLSEYE_BONUS = 5
RR_SCALE_COST_PER_POINT = 2    # a whole point off costs 2, so a half-point costs 1
RR_DOUBLES = 2
RR_FINAL_MULTIPLIER = 2
RR_OUTLIER_GAP = 4
RR_GRACE_SECONDS = 30
RR_UNDO_SECONDS = 10
RR_CODE_LENGTH = 4
RR_TICK_SECONDS = 0.5
```

## 14. Acceptance checklist

- [x] Each worked example in §11 is a test in `tests/test_rrrules.py`, with
      the exact scores, including Gus's 9.
- [x] Rounding is half up on exact fractions; a test pins `off` = 0.5 → 1.
- [x] No snapshot shows anyone's answer before the room phase, or anyone's
      prediction or Double before the guesses phase, the host's included.
- [x] A Hide names prompt never sends a name against an answer, in any
      phase.
- [x] `m` is fixed when the host presses Open; `n` counts locks at the close.
- [x] Doubles: two per game, spent on lock; a void round spends none.
- [ ] The split bar works with − and + alone, without dragging. (Built;
      not yet tried in a real browser.)
- [ ] Every stage reads correctly with animation off: the final frame of each
      reveal shows every count, pin and badge. (Built; not yet tried in a
      real browser.)
- [x] The guard test: nothing Read the Room imports reaches the mailer
      (`tests/test_rrserver.py`, `tests/test_party_guards.py`).
