# Hive Mind — Game Definition and Handoff

Version: 0.3, rules built (`backend/hmrules.py`); scoring settled by the owner (§0)  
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
| The hive | **The most common answer also scores by the original rule**: one point per player in its group, *on top of* its uniqueness points. Only a group of two or more can be the hive; groups tied for biggest are all the hive. Confirmed by the owner: in addition, not instead. |
| The final round | **Counts double** (`HM_FINAL_MULTIPLIER`), as drafted. |
| Matching | **Fuzzy matching groups answers on its own**, typos included. Two different real words are never merged automatically (`beer` and `bear`). Owner, 18 December 2026: near spellings of one word merge on their own (`yoghurt` and `yogurt`). §5.2 |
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

Where things live: rules `backend/hmrules.py` and the deck
`backend/data/hivemind_deck.json` (both built, with `tests/test_hmrules.py`);
room `backend/hmroom.py`, routes `backend/hmserver.py`, screens
`frontend/hivemind*.{html,js,css}`. Seats and the prompt bank come from the
shared party modules (`backend/partyseats.py`, `backend/partybank.py`;
PARTY_GAMES.md §2).

1. Set `RELAY_HIVEMIND_HOST_KEY` and open `/hivemindhost`. Set **Rounds
   tonight** (default 12) and **Spicy prompts** on or off. The lobby shows the
   join code and link with a Copy button.
2. Share the link in the group chat. Players sign in, join with the code, and
   may write up to two prompts of their own.
3. Open **Review the prompts** (folded; the players' prompts are in it, so
   not while screen-sharing). Tag each one, or leave the built-in ones at Mid
   ground. **Edit** tidies wording.
4. **Start the game** (at least three players). It draws tonight's prompts
   and freezes the seats.
5. Each round, the host presses: **Open answers** (once they have read the
   prompt out), then the clock runs; **Reveal** once the sort is done; **Next
   round** after the scores. The host can **+15 s** or **Close now** on the
   clock, and **Skip** a prompt before opening it.
6. The sort (§8) happens on the host page, in front of everyone.

A round runs about a minute and a half: 30 seconds of answers, up to a minute
of sorting, and a reveal of about 15 seconds. Twelve rounds fill about 20
minutes.

## 1. Read this first

Hive Mind is a game about guessing how the room thinks. Everyone answers the
same prompt at the same time, one answer each. An answer nobody else wrote
scores best. The answer most people wrote, the hive, scores a point per head
on top. The middle pays least.

It has no right answers, nothing to look up and no way to be bad at it. The
laugh is the reveal: the seven people who all said "milk", and the one who
said "a sense of regret".

## 2. The concept

A prompt goes up: "Name something you find in a fridge." Every player has 30
seconds to write one answer on their phone. Nobody sees anybody else's.

When the clock runs out, the server groups the answers that are the same:
`Milk`, `milk.` and `MILK`, and the typo `mlik`. The room's answers go on the
shared screen, each once, with no names and no counts. The host checks the
ones marked as worth a look, strikes the nonsense and merges anything the
server missed, and the room argues about it out loud.

Then the reveal. Answers stack into combs, one cell per player who wrote
them. The lone answers land first, then the groups from the smallest up, and
the biggest comb lands last: **THE HIVE SAYS: MILK**.

So every round is a bet. Go somewhere nobody else will and score 10. Go where
everybody will, and the hive pays one per head, which with a dozen players
can beat 10. Anywhere in between scores less.

## 3. Game length and player count

- At least three players (`HM_MIN_PLAYERS`); designed for 8 to 30
  (`HM_MAX_PLAYERS`). More players make a bigger hive, which is the point.
- The host sets the number of rounds, **R** (`HM_ROUNDS_DEFAULT` 12, at most
  `HM_ROUNDS_MAX` 40).
- The last round counts double (`HM_FINAL_MULTIPLIER`). Every other round
  is the same.

## 4. Prompts

A prompt names a category with many fair answers: "Name something you find in
a fridge", "Name a famous singer", "Name an excuse for being late". A good
prompt has a few obvious answers and a long tail. The obvious ones make the
hive; the tail is where the 10s are.

Prompts about the group work best of all: "Name something Tunde says every
game night". Those come from the players (PARTY_GAMES.md §2.6).

A prompt is at most `HM_PROMPT_MAX` (100) characters
(`hmrules.prompt_problem`). The built-in deck,
`backend/data/hivemind_deck.json`, holds 151 prompts in the form
`{"text": "...", "tag": "family"}`: 129 tagged `family` and 22 `spicy`. Spicy
ones are cheeky, never explicit ("Name a bad place to fall asleep"). None
assumes a country. `hmrules.load_deck()` reads it and refuses a bad file: an
unknown tag, a prompt too long, or the same prompt twice.

## 5. Answers

### 5.1 Writing it

- One answer per prompt. No answer scores nothing.
- At most `HM_ANSWER_MAX` (40) characters, with at least one letter or digit
  in it (`hmrules.answer_problem`). It is kept as typed, with the ends trimmed
  and runs of spaces made one (`hmrules.tidy`).
- **The answer saves as you type it**: on Enter, on leaving the field, and
  after a short pause in typing. There is no submit. Whatever the server holds
  when the clock runs out is what counts.
- **Done** tells the room you are finished. When every player who is online is
  done, the clock closes at once; nobody waits for time that nobody needs.

### 5.2 What counts as the same answer

All of this is in `backend/hmrules.py`, and it runs on its own when the clock
closes. The host only fixes what it gets wrong (§8).

**The normal form.** The server makes each answer's spelling:

1. Unicode NFKD, with the combining marks dropped (`jalapeño` → `jalapeno`).
2. Case-folded.
3. `&` becomes ` and `.
4. Every character that is not a letter or a digit becomes a space
   (`Pepperoni!` → `pepperoni`).
5. Runs of spaces collapse; the ends are trimmed.
6. A leading `a`, `an` or `the` is dropped, if words follow it (`the Beatles`
   → `beatles`; `The` on its own stays `the`).

**Keys.** An answer's keys are its normal form plus the singulars of its last
word: drop a final `s` (not after another `s`), drop a final `es` (after `s`,
`x`, `z`, `ch` or `sh`), and turn a final `ies` into `y` (in a word longer
than four letters). Nothing shorter than two characters is a key.

| Answer | Keys |
| --- | --- |
| `mushrooms` | `mushrooms`, `mushroom` |
| `cheeses` | `cheeses`, `cheese`, `chees` |
| `boxes` | `boxes`, `box`, `boxe` |
| `glasses` | `glasses`, `glasse`, `glass` |
| `berries` | `berries`, `berrie`, `berry` |

The wrong guesses (`boxe`, `chees`) do no harm unless somebody wrote one. A
key's **letters-only form** is the key with its spaces taken out
(`ice cream` → `icecream`).

**Real answers.** An answer is **real** when every word in its normal form is
in the dictionary (`wordlist.is_word`: ENABLE, less the blocked words). Two
more kinds of word count as known:

- A number on its own (`1984`, `24`). A number is never a misspelling, so
  `1984` and `1985` are two real answers and are never merged.
- A single letter (`plan b`, `vitamin c`, and the `s` that `mother's` leaves).

A word that mixes letters and digits (`7up`, `b52`) is not known, so it is
marked, like the brand names it usually is.

**The automatic grouping.** It works on the distinct spellings, in
alphabetical order, in two steps.

1. **The same answer, written differently.** Spellings that share a
   letters-only key are always one answer: `Mushrooms` and `mushroom`,
   `ice cream` and `icecream`, `glass` and `glasses`. This sometimes
   over-groups (`news` and `new`); the host splits those.
2. **Near pairs.** Two spellings are near in either of two ways.
   - **A typo apart, and not two real words.** Their keys are within the
     allowed Damerau-Levenshtein distance (an insertion, a deletion, a
     substitution or a swap of neighbours each count one). The shorter
     answer's letters-only length sets the allowance: none below
     `HM_FUZZY_MIN_LENGTH` (4) letters, one below `HM_FUZZY_LONG_LENGTH` (8),
     two from there. So `mushrom` joins `mushroom` and `burna boi` joins
     `burna boy`, but `cat` and `cot` stay apart.
   - **Two spellings of one word**, even when both are real words (the
     owner, 18 December 2026). Either one letter in or out inside the word,
     not at either end (`yoghurt`/`yogurt`, `colour`/`color`,
     `peperoni`/`pepperoni`, `travelling`/`traveling`,
     `judgement`/`judgment`), or the British `re` for the American `er` at the
     end of a word (`centre`/`center`, `theatre`/`theater`, `metre`/`meter`,
     `fibre`/`fiber`). Both words need at least `HM_SUGGEST_MIN_LENGTH` (5)
     letters. It is checked between keys, so `centres` meets `center` too.

   Either way, the numbers in the two must be the same, so `iphone 15` and
   `iphone 16` stay apart.

**Other real words are never merged on their own**, however close: a changed
letter (`beer`/`bear`, `plant`/`plane`, `night`/`light`, `grey`/`gray`),
letters added at an end (`plane`/`planet`, `range`/`orange`), or any other
swap of neighbours (`dairy`/`diary`, `angel`/`angle`, `trial`/`trail`,
`causal`/`casual`). Those are usually different words.

**The known cost.** A few different words are also one inner letter apart,
and they merge as if they were two spellings: `planet` and `plant`, `choose`
and `chose`, `desert` and `dessert`, `money` and `monkey`. The host's
**Split** undoes it (§8). The sort screen shows every spelling a merged chip
holds, so the room sees the merge happen and can shout.

Near pairs merge closest first, ties alphabetically, and two groups join only
when *every* pair across them is near. This is the **chain guard**. Without
it, `planr` could pull `plane` and `plant` into one group, `planet` could
bring `plane` along when it joins `plant`, or a run of drifting typos could
chain different names together. With it, `plane`, `planet` and `plant` end
as two groups, `plane` and `planet + plant`. The price is that a spelling two
typos from one member of a group stays out of it: of `wizkid`, `wizkd` and
`whizkid`, the first and last join, and `wizkd` is suggested instead.

The grouping sees only the set of distinct spellings. It comes out the same
whatever order the answers arrived in and however many people wrote each.

**Suggestions.** Some near pairs the grouping did not merge are offered to the
host as a one-tap merge: "casual + causal? **Merge**". A wrong one sits on the
shared screen, so they are kept conservative:

- One edit apart the way two spellings of one word can be: a letter in or out
  inside the word, or two neighbours swapped. In practice, with the spelling
  variants already merged, what is left is the swaps (`casual`/`causal`,
  `trial`/`trail`) and typos the chain guard kept out (`wizkd`).
- Never a changed letter (`plant`/`plane`, `night`/`light`), and never letters
  added at an end (`plane`/`planet`, `range`/`orange`). That is how different
  words neighbour each other.
- The shorter at least `HM_SUGGEST_MIN_LENGTH` (5) letters, so `beer` and
  `bear` are neither merged nor suggested.
- The same numbers in both.
- Never a merge that would put two real words together that are not a
  suggestion themselves.

A swap is as often two words as one (`dairy`/`diary`, `angel`/`angle`). A
suggestion is only an offer, and the host can ignore it.

**Marks.** A group where no spelling is real is marked **worth a look**. A
mark means "check this one", never "wrong": names are not in the dictionary
(`Burna Boy`, `halloumi`), and a real word can still be a joke (`Coke` as a
dairy product carries no mark). Every answer counts unless the host strikes
it.

Everything else ("Coke" and "Coca-Cola", "the Queen" and "Elizabeth II") is
the host's call in the sort (§8).

### 5.3 Group size

A group's **size** is the number of players with an answer in it. With one
answer each, that is the number of answers.

A **struck** answer (nonsense, or a joke the host will not allow) is in no
group. It scores nothing and cannot make a group the hive.

## 6. The hive

The **hive** is the biggest group of the round, if it has at least two
players. Groups tied for biggest are all the hive: "THE HIVE IS SPLIT". A
round where nobody shares an answer has no hive.

The hive is the other half of the bet. Uniqueness pays 10 and falls by 2 for
every player who joins you, down to nothing at six. The hive pays one point
per head on top, so the biggest group always scores at least its size: a
hive of seven scores 7 each, more than a group of three. A pair can be the
hive too, when nobody shares more: 8 + 2 = 10, the same as a lone answer.

## 7. Scoring

### 7.1 A round

For each player, with `s` the size of their answer's group (§0):

```text
unique = max(0, HM_UNIQUE_POINTS − HM_SHARE_PENALTY × (s − 1))
hive   = s if the group is the hive, else 0
points = (unique + hive) × HM_FINAL_MULTIPLIER   in the final round
       = unique + hive                           in every other round
```

A struck answer, or no answer, scores 0. You count yourself: an answer two
people wrote is in a group of 2.

| `s` | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 10 | 20 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Not the hive | 10 | 8 | 6 | 4 | 2 | 0 | 0 | 0 | 0 |
| The hive | | 10 | 9 | 8 | 7 | 6 | 7 | 10 | 20 |

`hmrules.score_round` gives every player their points, the two parts
(`unique` and `hive`, before the multiplier), the multiplier, the size of
their group, whether their answer was struck, and a line for the phone:

```text
Pepperoni, 3 of you: 6 + 3 for the hive = 9
Mushrooms, 2 of you: 8
jalapeño, nobody else: 10
Apple, 3 of you: (6 + 3 for the hive) × 2 = 18
asdfgh: struck, 0
No answer: 0
```

### 7.2 The final round

The last round counts double: every score in it, the hive's points included,
is multiplied by `HM_FINAL_MULTIPLIER` (2). The prompt screen says so.

### 7.3 Totals

Round scores add to a running total. Nothing is ever deducted. After the last
round the highest total wins; a tie gives joint winners.

## 8. Round flow

The room's phases:

```text
lobby      players join and may write prompts; the host reviews and starts
prompt     the round's prompt is up; nothing can be typed yet
answering  the clock runs; answers save as they are typed
sorting    answers are in; the host merges, splits and strikes
reveal     the combs, the scores; the reveal plays itself
final      no rounds left: the standings and the winner(s)
waiting    fewer than three players online; the host retries
```

1. **Prompt.** The host sees the prompt, with a FINAL ×2 sticker in the last
   round, and reads it out. **Skip** draws the next prompt instead. **Open
   answers** starts the clock.
2. **Answering.** `HM_ANSWER_SECONDS` (30). Answers save as typed. The clock
   closes early when every online player is done. **+15 s** and **Close now**
   for the host.
3. **Sorting.** The room builds a `hmrules.Sort` from the answers
   (`Sort.of`), which has already grouped what it can (§5.2). The shared
   screen shows `Sort.public()`: **each chip once, alphabetically, with its
   spellings, its mark and whether it is struck, and no counts and no
   names**, with the open suggestions at the top. The host:
   - **Merges** two chips by tapping one, then the other, or taps **Merge** on
     a suggestion.
   - **Splits** a chip: takes one spelling out of it, or breaks it into all
     its spellings.
   - **Strikes** a chip, or unstrikes it. A struck chip cannot be merged until
     it is unstruck, and the parts of a struck chip that is split stay struck.
   - **Undo** takes back the last sort action, as many times as they like,
     back to the server's own grouping.

   A move that does not apply (merging a chip with itself, splitting a chip
   with one spelling) is refused with a reason (`hmrules.SortRefused`) and
   changes nothing.

   The sort is built from the distinct spellings only, never the players. A
   chip's id is its alphabetically first spelling. Its label is its first real
   spelling, or failing that its first spelling. Its spellings are shown as
   normal forms (`jalapeno`; the reveal shows `jalapeño`). None of that
   depends on who wrote what, how many did, or in what order. That is what
   keeps the reveal a reveal: the room can see that somebody wrote "a sense
   of regret", but not how many people wrote "milk".
4. **Reveal.** The host presses **Reveal**, and the room scores the sort as
   it stands (`hmrules.score_round`). The reveal plays by itself, in the order
   of `RoundResult.steps`: first every lone answer at once, with their names,
   as a scatter of single cells; then each other group, smallest first, one
   every `HM_REVEAL_STEP_SECONDS` (1.2 s); then a two-second pause and the
   hive, with the burst. Groups of the same size go alphabetically. Groups
   tied for the hive land together. Struck answers are in no comb.
5. **Scores.** Each phone shows its own line (§7.1); the shared screen shows
   the leaderboard. The host presses **Next round**.

At the reveal a group is labelled with its most common real spelling, or
failing that its most common spelling, shown the way it was most often typed.
Every tie goes to the answer saved first (`hmrules.reveal_label`). So
`mushrom`, `mushrom`, `mushroom` shows as `mushroom`, and `Pepperoni`,
`pepperoni` shows as `Pepperoni` if that was saved first.

## 9. Visibility

| Phase | Everyone sees | Only you see | Nobody sees |
| --- | --- | --- | --- |
| prompt | the prompt, the round number, the leaderboard | | |
| answering | who has saved an answer and who is done (cells on the meter) | your own answer | anybody else's answer |
| sorting | each distinct spelling once, grouped, struck and marked as the host rules, and the suggestions | which chip holds your answer | who wrote what, how many wrote it |
| reveal | everything: every group, every name, every score | | |

The server never sends another player's answer before the sorting phase. In
the sorting phase it sends `Sort.public()` and nothing else about the
answers. Two rooms with the same distinct answers get exactly the same sort
screen, whoever wrote them and however many times; `tests/test_hmrules.py`
checks that. The spellings are shown as normal forms because the typed form
could give a count away: a player who typed `Pepperoni` and sees `pepperoni`
on the screen would know somebody else wrote it too. The room's
snapshot-leak test checks the rest.

## 10. Screens

Everything is drawn from toon components (PARTY_GAMES.md §3). The header is
`.bs-bar` with the two-sticker logo **HIVE / MIND**.

### 10.1 The phone

| Stage | What is on it |
| --- | --- |
| Sign in, join | Exactly as Bullshit Quiz. |
| Lobby | Burst: **YOU'RE IN!** A `.bs-card` with up to two prompt fields ("Name something…" as the placeholder) and the line "Optional. The host picks the best; nobody sees who wrote them." A sticker with how many players are in. |
| Prompt | The prompt in a `.bs-card--prompt`, a FINAL ×2 sticker in the last round, and "Get ready…". |
| Answering | The prompt card, the clock (`.bs-clock--talk`), one `.bs-field` with a small tick when it is saved, and **Done**. A refused answer shows its reason in `.bs-error` under the field. |
| Sorting | "The host is sorting." Your own answer as a chip, so you can shout when it is merged or struck wrongly. |
| Reveal | The combs as they land, with your cell raised (`.is-you`, the toon small shadow). Then your line in a `.bs-card--line`: the points big, the breakdown under them ("Pepperoni, 3 of you: 6 + 3 for the hive = 9"). |
| Final | The leaderboard, and the burst for the winner(s). |

### 10.2 The shared screen (host page)

| Stage | What is on it |
| --- | --- |
| Lobby | The join card (`.bs-joincard`: code, link, Copy), the roster chips, **Rounds tonight**, **Spicy prompts**, the folded review, **Start the game**. |
| Prompt | The prompt as the title, the FINAL ×2 sticker in the last round, **Skip** and **Open answers**. |
| Answering | The prompt, the big clock (`.bs-clock--big`), and **the honeycomb meter**: one hexagon per player with their name. It is hollow until they save an answer, half-filled once they have, and filled yellow with a tick when they press Done. **+15 s**, **Close now**. |
| Sorting | The suggestions row ("casual + causal? **Merge**"), the chips in a wrap, **Undo** and **Reveal**. A merged chip shows its spellings stacked, each one tappable to split it out. A struck chip is crossed out and faded. A marked chip carries a "Worth a look" sticker, so the mark is not colour alone. |
| Reveal | Lone answers as a scatter of single cells, then the combs: a row of hexagons per group, one per player with their name, its label in a sticker. The hive lands with the burst **THE HIVE SAYS: MILK**, or **THE HIVE IS SPLIT** when groups tie. Then the leaderboard and **Next round**. |
| Final | The standings, the burst, **New game night**. |

**Drawing the hexagons.** Draw them as inline SVG with a 4px `--bs-ink`
stroke and a second hexagon offset by the shadow distance behind it.
`clip-path` would cut off the ink outline and the hard shadow, and the
hexagon would stop looking like toon.

## 11. Worked examples

Each one is a test in `tests/test_hmrules.py`, with these exact numbers.

### Example A: a round

Six players, prompt "Name a pizza topping".

| Player | Answer |
| --- | --- |
| Ama | Pepperoni |
| Ben | pepperoni |
| Chi | PEPPERONI! |
| Dee | Mushrooms |
| Eli | mushrom |
| Fay | jalapeño |

The server groups them on its own. The three pepperonis share the normal form
`pepperoni`. `mushrom` is not a real word and is one typo from `mushroom`, a
key of `Mushrooms`, so it joins. Nothing needs the host.

| Group | Size | Who | Points each |
| --- | --- | --- | --- |
| Pepperoni (the hive) | 3 | Ama, Ben, Chi | 6 + 3 = 9 |
| Mushrooms | 2 | Dee, Eli | 8 |
| jalapeño | 1 | Fay | 10 |

Fay went where nobody else did, and wins the round. The reveal lands
jalapeño, then Mushrooms, then the burst: THE HIVE SAYS: PEPPERONI. The
mushroom group is labelled "Mushrooms" because that is its only real
spelling.

### Example B: a big hive, and a strike

Twelve players, prompt "Name something you find in a fridge".

| Answers | Who |
| --- | --- |
| Milk, milk, MILK, milk., Milk!, milk, milk | Ama, Ben, Chi, Dee, Eli, Fay, Gus |
| butter, Butter, buter | Hal, Ife, Jo |
| a sense of regret | Kai |
| asdfgh | Lu |

`asdfgh` is not a word, so its chip is marked worth a look. The host looks,
and strikes it.

```text
milk (the hive)     7 players   0 + 7 = 7 each
butter              3 players   6 each
a sense of regret   1 player    10
asdfgh              struck      0
```

The hive of seven scores more than the group of three: the middle pays
least. The group is labelled "milk" because three of the seven typed it that
way.

### Example C: the final round, and a split hive

Eight players, prompt "Name a fruit", in the last round.

| Answers | Who |
| --- | --- |
| Apple, apples, aple | Ama, Ben, Chi |
| Banana, banana, bananna | Dee, Eli, Fay |
| mango | Gus |
| durian | Hal |

`apples` joins `apple` through its singular key. `aple` and `bananna` are
not real words and are one typo from one. Two groups of three tie for
biggest, so both are the hive.

```text
Apple (the hive)    (6 + 3) × 2 = 18 each
Banana (the hive)   (6 + 3) × 2 = 18 each
mango               10 × 2 = 20
durian              10 × 2 = 20
```

The reveal lands durian and mango together, then Apple and Banana together,
with the burst THE HIVE IS SPLIT.

### Example D: the sort

Twelve players, prompt "Name a dairy product".

| Player | Answer | Player | Answer |
| --- | --- | --- | --- |
| Ama | butter | Gus | milk |
| Ben | Cheese | Hal | yoghurt |
| Chi | Coke | Ife | yogurt |
| Dee | cream | Jo | halloumi |
| Eli | ice cream | Kai | asdf |
| Fay | Icecream | Lu | Milk |

The sort screen shows, alphabetically and without counts: `asdf`, `butter`,
`cheese`, `coke`, `cream`, `halloumi`, `ice cream` (with `icecream` stacked
under it, because they share a letters-only form), `milk`, and `yoghurt`
(with `yogurt` stacked under it: one letter inside the word apart, so two
spellings of one word). `asdf` and `halloumi` are marked worth a look. There
are no suggestions.

The host looks at `halloumi` and keeps it: it is a cheese, and the
dictionary just does not know it. They strike `asdf`, and strike `coke` too,
which carries no mark because "coke" is a word. `cream` and `ice cream` stay
apart after the room shouts about it.

Three groups of two tie for biggest: ice cream, milk and yoghurt. All three
are the hive, and each of their six players scores 8 + 2 = 10. Butter,
Cheese, cream and halloumi score 10 each. Chi and Kai score 0. The yoghurt
group is labelled "yoghurt": each spelling was written once, and Hal saved
first.

## 12. Edge cases and rulings

- **A player who answers nothing** scores nothing ("No answer: 0").
- **A player who goes away mid-round** keeps whatever the server saved before
  they left. Nobody waits for them to press Done.
- **A player who comes back mid-round** can carry on typing while the clock
  runs.
- **Every answer struck, or nobody answered**: no groups and no hive. The
  round scores nothing, and the reveal says so.
- **Nobody shares an answer**: no hive. Everybody who answered scores 10, or
  20 in the final round.
- **Two or more groups tied for biggest** are all the hive and land together:
  "THE HIVE IS SPLIT".
- **A struck chip** cannot be merged until it is unstruck. Splitting it
  leaves every part struck.
- **The host merges, then the room changes its mind**: Split or Undo, any
  number of times, until **Reveal**. After the reveal the sort is final.
- **An answer the sort never saw** stands alone as its own group. It should
  not happen: the sort is built when the clock closes, and anything arriving
  after that is refused.
- **A group's label**: at the reveal, §8. On the sort screen, its first real
  spelling alphabetically, never the most common one, which would tell the
  room which spelling more people wrote.

## 13. Config (`backend/config.py`)

```python
# --- HIVE MIND (docs/HIVE_MIND.md) -------------------------------------------
HM_MIN_PLAYERS = 3
HM_MAX_PLAYERS = 30
HM_ANSWER_MAX = 40
HM_PROMPT_MAX = 100
HM_PROMPTS_PER_PLAYER = 2      # optional, reviewed blind
HM_ANSWER_SECONDS = 30
HM_EXTEND_SECONDS = 15         # the host's "+15 s"
HM_ROUNDS_DEFAULT = 12
HM_ROUNDS_MAX = 40
HM_UNIQUE_POINTS = 10
HM_SHARE_PENALTY = 2           # 10, 8, 6, 4, 2, then 0 from six players
HM_FINAL_MULTIPLIER = 2
HM_FUZZY_MIN_LENGTH = 4        # shorter answers only ever match exactly
HM_FUZZY_LONG_LENGTH = 8       # from here, two typos still match
HM_SUGGEST_MIN_LENGTH = 5      # shorter real words never merge as spellings or get suggested
HM_REVEAL_STEP_SECONDS = 1.2
HM_GRACE_SECONDS = 30
HM_UNDO_SECONDS = 10
HM_CODE_LENGTH = 4
HM_TICK_SECONDS = 0.5
```

The deck's tags come from `PARTY_DECK_TAGS` and the review tags from
`PARTY_TAGS` (PARTY_GAMES.md §2.6).

## 14. Acceptance checklist

- [x] Each worked example in §11 is a test in `tests/test_hmrules.py`, with
      the exact scores.
- [x] Normal forms and keys behave as §5.2 says, including the `Pepperoni!`,
      `jalapeño`, `the Beatles`, `cheeses`, `boxes`, `glasses` and `berries`
      cases.
- [x] `mushrom` joins `mushroom`, `burna boi` joins `burna boy` and
      `icecream` joins `ice cream`; `yoghurt`/`yogurt`, `peperoni`/`pepperoni`,
      `colour`/`color` and `centre`/`center` merge on their own;
      `angel`/`angle` and `dairy`/`diary` are only suggested; `beer`/`bear`,
      `plant`/`plane` and `plane`/`planet` stay apart and are not suggested.
- [x] The chain guard: a typo or a spelling variant never pulls two
      unrelated real words into one group.
- [x] The points table of §0, the hive (ties included), struck answers and
      the final round's ×2 are tested.
- [x] Merge, split, strike and undo are all reversible until the reveal, and
      the reveal is computed from the sort as it stands.
- [x] The sort's public view is the same for any two rounds with the same
      distinct answers, and carries no names, counts or save order.
- [x] The deck loads, and a bad deck is refused.
- [ ] No snapshot before the sorting phase carries another player's answer;
      none before the reveal carries a name or a count against an answer.
- [ ] The clock closes early when every online player is done, and never
      waits on a player who is away.
- [ ] Answers saved before the close count; anything arriving after is
      refused.
- [ ] The phone and the shared screen work with three players and with
      thirty.
- [ ] Every stage reads correctly with animation off.
- [ ] The guard test: nothing Hive Mind uses can send mail (PARTY_GAMES.md
      §2.2).
