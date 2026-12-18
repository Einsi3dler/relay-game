# Hive Mind — Game Definition and Handoff

Version: 0.2, scoring settled by the owner (§0)  
Date: 18 December 2026  
Purpose: give a builder the complete game: rules, scoring, what each screen
shows, what each viewer may know, and the numbers to start from.

Read [PARTY_GAMES.md](PARTY_GAMES.md) first. It covers what this game shares
with Bullshit Quiz (joining, the host, leaving, the look) and is not repeated
here.

## 0. Decisions settled by the owner (18 December 2026)

These replace the first draft's proposals. **Where this section and anything
later in the document disagree, this section wins.**

| Question | Decision |
| --- | --- |
| How many answers each | **One answer per prompt.** The Queen and the Lone Wolf rounds of the first draft are gone: the scoring below already rewards a unique answer. |
| What scores | **Uniqueness.** An answer nobody else wrote is worth `HM_UNIQUE_POINTS` (10). Every other player in your group takes `HM_SHARE_PENALTY` (2) off, for each of you: two of you score 8 each, three score 6, then 4, 2, and 0 from six players up. |
| The hive | **The most common answer also scores by the original rule**: one point per player in its group, *on top of* its uniqueness points. Only a group of two or more can be the hive; groups tied for biggest are all the hive. (Read as "in addition"; if the owner meant "instead", it is one line in `hmrules.score_round`.) |
| The final round | **Counts double** (`HM_FINAL_MULTIPLIER`), as drafted. |
| Matching | **Fuzzy matching groups answers on its own**, typos included. Two different real words are never merged automatically (`beer` and `bear`); those are suggested to the host instead. §5.2 |
| Spelling | **A basic dictionary is part of matching** (ENABLE, through `backend/wordlist.py`): it tells a typo from a real word, picks the spelling a group is shown under, and marks answers it does not know. |
| Right and wrong | **The host decides**, the easy way: **every answer counts unless the host strikes it.** The sort screen marks answers worth a look (a word the dictionary does not know) so the host checks those, not all twenty. Proper nouns are not in the dictionary, so a mark means "look", never "wrong". |

The score for one player, with `s` the number of players in their answer's
group (struck answers are in no group and score 0):

```text
points = max(0, HM_UNIQUE_POINTS − HM_SHARE_PENALTY × (s − 1))
       + s                       if the group is the hive (largest, s ≥ 2)
       × HM_FINAL_MULTIPLIER     in the final round
```

| Players in your group | 1 | 2 | 3 | 4 | 5 | 6+ |
| --- | --- | --- | --- | --- | --- | --- |
| Uniqueness points | 10 | 8 | 6 | 4 | 2 | 0 |
| If it is the hive, add | | +2 | +3 | +4 | +5 | +s |

So a night of Hive Mind is a bet every round: go somewhere nobody else will
(10), or go where *everybody* will (the hive pays one per head, and with 20
players that can beat 10). The middle pays least.

Because a unique answer now pays best, nonsense and off-topic answers are the
obvious cheat. The host's **Strike** is the defence, and the reveal shows
every name next to every answer.

## 0.1 Running a session

Where things live: rules `backend/hmrules.py`, room `backend/hmroom.py`, seats
and prompts `backend/hmroster.py`, routes `backend/hmserver.py`, screens
`frontend/hivemind*.{html,js,css}`, the deck `backend/data/hivemind_deck.json`.

1. Set `RELAY_HIVEMIND_HOST_KEY` and open `/hivemindhost`. Set **Rounds
   tonight** (default 10) and **Spicy prompts** on or off. The lobby shows the
   join code and link with a Copy button.
2. Share the link in the group chat. Players sign in, join with the code, and
   may write up to two prompts of their own.
3. Open **Review the prompts** (folded; the players' prompts are in it, so
   not while screen-sharing). Tag each one, or leave the built-in ones at Mid
   ground. **Edit** tidies wording. Flip any round between Herd and Lone Wolf.
4. **Start the game** (at least three players). It draws tonight's prompts
   and freezes the seats.
5. Each round, the host presses: **Open answers** (once they have read the
   prompt out), then the clock runs; **Reveal** once the sort is done; **Next
   round** after the scores. The host can **+15 s** or **Close now** on the
   clock, and **Skip** a prompt before opening it.
6. The sort (§8) happens on the host page, in front of everyone.

A round runs about two minutes: 45 seconds of answers, up to a minute of
sorting, and a reveal of about 20 seconds. Ten rounds fill 20 to 25 minutes.

## 1. Read this first

Hive Mind is the game where agreeing is the point. Everyone answers the same
prompt at the same time, and the score is how many people you thought like.
It has no right answers, nothing to look up, and no way to be bad at it, and
the laugh is the reveal: the eleven people who all said "milk", and the one
who said "a sense of regret".

## 2. The concept

A prompt goes up: "Name something you find in a fridge." Every player has 45
seconds to write three answers on their phone. Nobody sees anybody else's.

When the clock runs out, the room's answers go on the shared screen, with no
names and no counts. The host merges the ones that are the same answer ("Coke"
and "Coca-Cola"), and the room argues about it out loud.

Then the reveal. Answers are stacked into combs, one cell per person who wrote
them, smallest first, and the biggest comb lands last: **THE HIVE SAYS: MILK**.
You score one point for every person in each of your answers' combs, and your
Queen counts twice.

Every fourth round is a **Lone Wolf** round, and the rule turns over: one
answer each, and it only scores if nobody else thought of it.

## 3. Game length and player count

- At least three players (`HM_MIN_PLAYERS`); designed for 8 to 30
  (`HM_MAX_PLAYERS`). More players make bigger combs, which is the point.
- The host sets the number of rounds, **R** (`HM_ROUNDS_DEFAULT` 10, at most
  `HM_ROUNDS_MAX` 30).
- Rounds whose number is a multiple of `HM_LONE_WOLF_EVERY` (4) are Lone Wolf
  rounds, except the last, which is always a normal round and counts double.
  So a 10-round game has Lone Wolf at rounds 4 and 8.

## 4. Prompts

A prompt names a category with many fair answers: "Name something you find in
a fridge", "Name a famous Nigerian musician", "Name something people lose at
parties". A good prompt has a few obvious answers and a long tail.

Prompts about the group work best of all: "Name something Tunde says every
game night". Those come from the players (PARTY_GAMES.md §2.6).

At most `HM_PROMPT_MAX` (100) characters. The built-in deck carries about 150
prompts, each tagged `family` or `spicy`.

## 5. Answers

### 5.1 Writing them

- Up to three answers in a normal round, exactly one in a Lone Wolf round.
  Fewer is allowed; an empty field scores nothing.
- Each answer at most `HM_ANSWER_MAX` (40) characters.
- **Answers save as you type them**: on Enter, on leaving the field, and
  after a short pause in typing. There is no submit. Whatever the server holds
  when the clock runs out is what counts.
- **Done** tells the room you are finished. When every player who is online is
  done, the clock closes at once; nobody waits for time that nobody needs.
- Two of your own answers that would be grouped together (§5.2) are refused:
  "You already said that."

### 5.2 What counts as the same answer

The server makes each answer's **normal form**:

1. Unicode NFKD, with the combining marks dropped (`jalapeño` → `jalapeno`).
2. Case-folded.
3. `&` becomes ` and `.
4. Every character that is not a letter or a digit becomes a space.
5. Runs of spaces collapse; the ends are trimmed.
6. A leading `a`, `an` or `the` is dropped, if words follow it.

An answer's **keys** are its normal form plus the singulars of its last word:
drop a final `s` (not after another `s`), drop a final `es` (after `s`, `x`,
`z`, `ch` or `sh`), and turn a final `ies` into `y` (if the word is longer than
four letters). `Mushrooms` has the keys `mushrooms` and `mushroom`; `boxes` has
`boxes`, `box` and `boxe`.

Answers that share any key are **grouped automatically**. This sometimes
over-groups ("news" and "new"), so the host can split any group.

Answers whose normal forms are one edit apart (an insertion, deletion,
substitution or swap of neighbours), both at least `HM_FUZZY_MIN_LENGTH` (5)
characters long, are **suggested** to the host as a merge but never merged on
their own: `yoghurt` and `yogurt` are the same, `beer` and `bear` are not.

Everything else ("Coke" and "Coca-Cola", "the Queen" and "Elizabeth II") is
the host's call in the sort (§8).

### 5.3 Group size

A group's **size** is the number of **players** with an answer in it, not the
number of answers. If two of one player's answers end up in the same group
after a manual merge, they count once (§12).

A **struck** answer (nonsense, or a joke the host will not allow) is in no
group and scores nothing.

## 6. The Queen

In a normal round, each player may crown one of their answers as their
**Queen**. Its points count twice (`HM_QUEEN_MULTIPLIER`).

The crown is the round's one real decision. A lone answer is worth nothing
crowned or not, so the Queen goes on the answer you are surest the room
shares, and a crown on the wrong one shows at the reveal.

The Queen can move until the clock closes. A player who crowns nothing just
scores their answers once. Lone Wolf rounds have no Queen.

## 7. Scoring

### 7.1 A normal round (Herd)

For each of a player's answers, with `s` the size of its group:

```text
answer points = s    if s ≥ 2
              = 0    if s = 1, or the answer is struck

Queen answer  = 2 × its answer points

round score   = the sum over the player's answers
```

You count yourself: an answer two people wrote is worth 2 to each of them.

### 7.2 A Lone Wolf round

One answer each. With `n` the number of players who answered this round:

```text
round score = n    if nobody else's answer is in your group, and it is not struck
            = 0    otherwise
```

Worth `n` because a herd round in a big room pays a lot: with 20 players a
unique answer is worth 20, about what a good herd round earns. The host's
strike matters most here, because "asdfgh" is unique too.

### 7.3 The final round

The last round is always a normal round, and every score in it is multiplied
by `HM_FINAL_MULTIPLIER` (2), after the Queen. The prompt screen says so.

### 7.4 Totals

Round scores add to a running total. Nothing is ever deducted. After the last
round the highest total wins; a tie gives joint winners.

## 8. Round flow

The room's phases:

```text
lobby      players join and may write prompts; the host reviews and starts
prompt     the round's prompt and kind are up; nothing can be typed yet
answering  the clock runs; answers save as they are typed
sorting    answers are in; the host merges, splits and strikes
reveal     the combs, the scores; the reveal plays itself
final      no rounds left: the standings and the winner(s)
waiting    fewer than three players online; the host retries
```

1. **Prompt.** The host sees the prompt and the round's kind (a sticker:
   HERD, LONE WOLF, or FINAL ×2) and reads it out. **Skip** draws the next
   prompt instead. **Open answers** starts the clock.
2. **Answering.** `HM_ANSWER_SECONDS` (45). Answers save as typed. The clock
   closes early when every online player is done. **+15 s** and **Close now**
   for the host.
3. **Sorting.** The server has grouped what it can (§5.2). The shared screen
   shows **each distinct answer once, alphabetically, with no counts and no
   names**, plus the suggested merges at the top. The host:
   - **Merges** two chips by tapping one, then the other.
   - **Splits** a merged chip back into the answers it was made of.
   - **Strikes** a chip, or unstrikes it.
   - **Undo** takes back the last sort action, as many times as they like.

   Showing no counts is what keeps the reveal a reveal: the room can see that
   somebody wrote "a sense of regret", but not how many people wrote "milk".
4. **Reveal.** The host presses **Reveal**. It plays by itself: first the lone
   answers, all at once, with their names, as a scatter of single cells; then
   each group of two or more, smallest first, one every
   `HM_REVEAL_STEP_SECONDS` (1.2 s); then a two-second pause and the biggest,
   with the burst. Groups tied for biggest land together. In a Lone Wolf round
   the order turns over: the big groups first (scoring nothing), the lone
   wolves last.
5. **Scores.** Each phone shows its own line (§10.1); the shared screen shows
   the leaderboard. The host presses **Next round**.

## 9. Visibility

| Phase | Everyone sees | Only you see | Nobody sees |
| --- | --- | --- | --- |
| prompt | the prompt, its kind, the round number, the leaderboard | | |
| answering | who has saved an answer and who is done (cells on the meter) | your own answers and your Queen | anybody else's answers |
| sorting | each distinct answer once, merged and struck as the host rules | which answers are yours | who wrote what, how many wrote it, any Queen |
| reveal | everything: every group, every name, every Queen, every score | | |

The server never sends another player's answers before the sorting phase.
In the sorting phase it sends the distinct answers with no counts, no names
and no Queens. The order is alphabetical, so the order of the list does not
reveal the order in which answers were written. The snapshot-leak test checks
all of it.

## 10. Screens

Everything is drawn from toon components (PARTY_GAMES.md §3). The header is
`.bs-bar` with the two-sticker logo **HIVE / MIND**.

### 10.1 The phone

| Stage | What is on it |
| --- | --- |
| Sign in, join | Exactly as Bullshit Quiz. |
| Lobby | Burst: **YOU'RE IN!** A `.bs-card` with up to two prompt fields ("Name something…" as the placeholder) and the line "Optional. The host picks the best; nobody sees who wrote them." A sticker with how many players are in. |
| Prompt | The prompt in a `.bs-card--prompt`, the kind sticker, and "Get ready…". |
| Answering | The prompt card, the clock (`.bs-clock--talk`), three `.bs-field` rows each with a crown toggle (`.hm-crown`, a sticker reading QUEEN when on, so not by colour alone), a small tick when saved, and **Done**. A refused answer shows its reason in `.bs-error` under the field. |
| Sorting | "The host is sorting." Your own answers as chips, so you can shout when one of yours is being merged wrongly. |
| Reveal | The combs as they land, with your cells raised (`.is-you`, the toon small shadow). Then your line in a `.bs-card--line`: the delta big, the parts under it: "pepperoni 5 × 2 (Queen) + mushroom 3 + olives 0". |
| Final | The leaderboard, and the burst for the winner(s). |

### 10.2 The shared screen (host page)

| Stage | What is on it |
| --- | --- |
| Lobby | The join card (`.bs-joincard`: code, link, Copy), the roster chips, **Rounds tonight**, **Spicy prompts**, the folded review, **Start the game**. |
| Prompt | The prompt as the title, the kind sticker, **Skip** and **Open answers**. |
| Answering | The prompt, the big clock (`.bs-clock--big`), and **the honeycomb meter**: one hexagon per player with their name. It is hollow until they save an answer, half-filled once they have, and filled yellow with a tick when they press Done. **+15 s**, **Close now**. |
| Sorting | The answer chips in a wrap, the suggestions row ("yoghurt + yogurt? **Merge**"), and **Undo** and **Reveal**. A merged chip shows its spellings stacked; a struck one is crossed out and faded. |
| Reveal | Lone answers as a scatter of single cells, then the combs: a row of hexagons per group, one per player with their name, its label in a sticker. The biggest lands with the burst **THE HIVE SAYS: MILK**. Then the leaderboard and **Next round**. |
| Final | The standings, the burst, **New game night**. |

**Drawing the hexagons.** Draw them as inline SVG with a 4px `--bs-ink`
stroke and a second hexagon offset by the shadow distance behind it.
`clip-path` would cut off the ink outline and the hard shadow, and the
hexagon would stop looking like toon.

## 11. Worked examples

### Example A: a normal round

Six players, prompt "Name a pizza topping". The Queen is marked ♛.

| Player | Answers |
| --- | --- |
| Ama | Pepperoni ♛, mushroom, olives |
| Ben | pepperoni ♛, extra cheese, pineapple |
| Chi | Mushrooms, pepperoni, ham ♛ |
| Dee | Pineapple ♛, anchovies, PEPPERONI |
| Eli | Pepperoni!, sausage ♛, mushroom |
| Fay | ham ♛, pineapple, jalapeño |

The server groups them on its own: `Pepperoni`, `pepperoni`, `PEPPERONI` and
`Pepperoni!` share the normal form `pepperoni`; `Mushrooms` joins `mushroom`
through its singular key. Nothing needs the host.

| Group | Size | Who |
| --- | --- | --- |
| pepperoni | 5 | Ama, Ben, Chi, Dee, Eli |
| mushroom | 3 | Ama, Chi, Eli |
| pineapple | 3 | Ben, Dee, Fay |
| ham | 2 | Chi, Fay |
| olives, extra cheese, anchovies, sausage, jalapeno | 1 each | |

```text
Ama  pepperoni 5 × 2 + mushroom 3 + olives 0          = 13
Ben  pepperoni 5 × 2 + extra cheese 0 + pineapple 3   = 13
Chi  mushroom 3 + pepperoni 5 + ham 2 × 2             = 12
Dee  pineapple 3 × 2 + anchovies 0 + pepperoni 5      = 11
Eli  pepperoni 5 + sausage 0 × 2 + mushroom 3         =  8
Fay  ham 2 × 2 + pineapple 3 + jalapeno 0             =  7
```

Eli crowned a lone answer and it cost them 5: the same answers with the crown
on pepperoni would have scored 13.

### Example B: a Lone Wolf round

The same six, prompt "Name a fruit", one answer each. All six answered. Fay's
answer was struck, but a struck answer still counts as answering, so `n` = 6.

| Player | Answer | Group | Score |
| --- | --- | --- | --- |
| Ama | apple | apple (2) | 0 |
| Ben | Apples | apple (2) | 0 |
| Chi | durian | durian (1) | 6 |
| Dee | banana | banana (1) | 6 |
| Eli | star fruit | star fruit (1) | 6 |
| Fay | asdfgh | struck | 0 |

Dee's banana was unique, which is the kind of thing the room will not let
them forget.

### Example C: the sort

Prompt "Name a dairy product". The sort screen shows, alphabetically and
without counts: `butter`, `cheese`, `Coke` (somebody's joke), `cream`,
`ice cream`, `milk`, `yoghurt`, `yogurt`, plus the suggestion
"yoghurt + yogurt? **Merge**".

The host merges the yoghurts, leaves `cream` and `ice cream` apart after the
room shouts about it, and strikes `Coke`. The reveal labels the merged group
with its most common spelling.

## 12. Edge cases and rulings

- **Two of one player's answers in one group** (a manual merge put "cream" and
  "ice cream" together and one player wrote both): the group counts that
  player once, and they score it once, with the Queen's double if either was
  crowned.
- **A player who answers nothing** scores nothing, and does not count
  towards `n` in a Lone Wolf round, which counts only players with a saved
  answer.
- **A player who goes away mid-round** keeps whatever the server saved before
  they left. Nobody waits for them to press Done.
- **A player who comes back mid-round** can carry on typing while the clock
  runs.
- **Every answer struck, or nobody answered**: the round scores nothing and
  the reveal says so.
- **Two groups tied for biggest** both land with the burst: "THE HIVE IS
  SPLIT".
- **The display label of a group** is its most common original spelling;
  ties go to the answer saved first.
- **The host merges, then the room changes its mind**: Split or Undo, any
  number of times, until **Reveal**. After the reveal the sort is final.

## 13. Config (`backend/config.py`)

```python
# --- HIVE MIND (docs/HIVE_MIND.md) --------------------------------------
HM_MIN_PLAYERS = 3
HM_MAX_PLAYERS = 30
HM_ANSWERS_PER_PROMPT = 3
HM_ANSWER_MAX = 40
HM_PROMPT_MAX = 100
HM_PROMPTS_PER_PLAYER = 2      # optional, reviewed blind
HM_ANSWER_SECONDS = 45
HM_EXTEND_SECONDS = 15         # the host's "+15 s"
HM_ROUNDS_DEFAULT = 10
HM_ROUNDS_MAX = 30
HM_LONE_WOLF_EVERY = 4         # rounds 4, 8, ... (never the last)
HM_QUEEN_MULTIPLIER = 2
HM_FINAL_MULTIPLIER = 2
HM_FUZZY_MIN_LENGTH = 5        # shorter answers are never suggested as merges
HM_REVEAL_STEP_SECONDS = 1.2
HM_GRACE_SECONDS = 30
HM_UNDO_SECONDS = 10
HM_CODE_LENGTH = 4
HM_TICK_SECONDS = 0.5
```

## 14. Acceptance checklist

- [ ] Each worked example in §11 is a test in `tests/test_hmrules.py`, with
      the exact scores.
- [ ] Normal forms and keys behave as §5.2 says, including the `cheeses`,
      `boxes`, `glasses` and `jalapeño` cases, and `beer`/`bear` is never
      suggested.
- [ ] No snapshot before the sorting phase carries another player's answer;
      none before the reveal carries a name, a count or a Queen against an
      answer.
- [ ] The clock closes early when every online player is done, and never
      waits on a player who is away.
- [ ] Answers saved before the close count; anything arriving after is
      refused.
- [ ] Merge, split, strike and undo are all reversible until the reveal, and
      the reveal is computed from the sort as it stands.
- [ ] Lone Wolf rounds land where `HM_LONE_WOLF_EVERY` puts them, the last
      round is never one, and it counts double.
- [ ] The phone and the shared screen work with three players and with
      thirty.
- [ ] Every stage reads correctly with animation off.
- [ ] The guard test: `hmroster.py` never imports the mailer.
