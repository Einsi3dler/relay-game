# Short Fuse — Game Definition and Handoff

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
| The core | **Hot potato with words.** A bomb shows two or three letters; type a real word containing them, in that order, side by side, and the bomb passes on. Hold it when it goes off and you lose a heart. §2 |
| Twenty people, one bomb? | **No: one bomb for every six players** (`SF_PLAYERS_PER_BOMB`), so 20 players start with four bombs going round at once. Fewer bombs as players drop out. §4 |
| The fuse | **Hidden and random**, drawn when a bomb is lit, and **never sent to any client**. It can't go off in your first four seconds of holding (`SF_MIN_HOLD_SECONDS`). §6 |
| Getting harder | **Three stages by the round's clock**: shorter fuses and harder letters, ending in SHORT FUSE. §6.2 |
| Hearts | **Two each** (`SF_LIVES`), at most three. Light all eight letters on your **Spark card** to earn one back. §8 |
| When you are out | **You become a Ghost**: you watch everything live and bet on who will survive. §9 |
| Scoring | **Three rounds a night.** A round pays one point for each player who went out before you. §10 |
| The dictionary | **ENABLE**, a public-domain English word list, kept on the server only. §5 |

## 0.1 Running a session

Where things live: rules `backend/sfrules.py`, the dictionary
`backend/sfwords.py` and `backend/data/words/`, room `backend/sfroom.py`, seats
`backend/sfroster.py`, routes `backend/sfserver.py`, screens
`frontend/shortfuse*.{html,js,css}`.

1. Set `RELAY_SHORTFUSE_HOST_KEY` and open `/shortfusehost`. Set **Rounds
   tonight** (default 3) and **Hearts** (2 or 3). Share the join link.
2. Players sign in and join. There is nothing to write in the lobby.
3. **Start the round** (at least two players) seats everybody in a random
   ring and lights the bombs.
4. The round runs itself. The host has **Pause** and **Resume** (every fuse
   freezes), **New letters** on a bomb whose prompt is broken, and **Mark
   gone**.
5. When one player is left, the round ends. The host presses **Next round**,
   and the ring is reshuffled.

With 20 players a round lasts about five minutes; three rounds and the gaps
fill 20 minutes.

## 1. Read this first

Short Fuse is a hot-potato word game. It belongs to a known genre: the board
game Pass the Bomb, and online, BombParty (jklm.fun) and Roblox's Word Bomb,
which plays in lobbies of about eight. Short Fuse is our own game in that
genre. It has its own name and look, it copies no prompts, assets or word
lists from those games, and it changes three things for a room of 20 on a
call:

1. **Several bombs at once.** With one bomb and 20 people, you would wait
   minutes between turns. With four, a bomb is always a few seats away.
2. **Being out is still playing.** Ghosts watch every word land live and bet
   on the survivor (§9).
3. **A night is three short rounds, with points**, so going out early in one
   round costs a little, not the evening.

The skill is spelling under pressure. A word only counts if it is spelled
right; nobody gets a near miss.

## 2. The concept

Everybody sits in a ring on the shared screen. Bombs are dotted round it, each
by the player holding it, each showing a few letters: **ARB**.

If you hold one, your phone goes loud: the letters, huge, and a field to type
in. Type any real word with those letters in it, in order and side by side
(CARBON, GARBAGE, BARB), and press Enter. If the word is good, the bomb jumps to
the next free player round the ring, with new letters. If it is not a word,
your phone shakes and tells you why, and you try again. The fuse is still
burning.

Nobody knows how long a fuse is. When one runs out, the bomb goes off on
whoever is holding it, and they lose a heart. Lose both and you are a Ghost.
The last player with a heart wins the round.

## 3. Game length and player count

- At least two players (`SF_MIN_PLAYERS`); designed for 8 to 30
  (`SF_MAX_PLAYERS`).
- A night is **R** rounds (`SF_ROUNDS_DEFAULT` 3). Each round is played until
  one player is left.
- Everybody starts every round with full hearts and a fresh Spark card. Only
  points carry over.

## 4. The ring and the bombs

**The ring.** At the start of each round, every player is given a seat in a
random order. Bombs pass clockwise.

**How many bombs.** With `alive` the number of players still in:

```text
bombs = ceil(alive / SF_PLAYERS_PER_BOMB)      SF_PLAYERS_PER_BOMB = 6
```

| Alive | Bombs |
| --- | --- |
| 25 to 30 | 5 |
| 19 to 24 | 4 |
| 13 to 18 | 3 |
| 7 to 12 | 2 |
| 2 to 6 | 1 |

At the start the bombs are lit on evenly spaced seats. When a bomb goes off
and the count above has dropped, that bomb is not lit again. Otherwise it is
lit again (§6.3).

**Passing.** A good word passes your bomb clockwise to the **next free
player**: still in, not already holding a bomb, and not reconnecting. Players
in between are skipped. If nobody else is free, the bomb stays with you, with
new letters.

Nobody ever holds two bombs.

## 5. Words

### 5.1 What counts

A word is accepted when all of these hold:

1. After case-folding it is letters `a` to `z` only: no spaces, hyphens or
   apostrophes.
2. It contains the prompt's letters **in order and side by side**: ARB is in
   CARBON, but not in BRA (wrong order) or ARMBAND (not side by side).
3. It is **longer than the prompt**, so the letters alone never count.
4. It is in the dictionary.
5. Nobody has played it **this round**. Plurals and other forms are separate
   words: CARBON and CARBONS are both playable.
6. It is not on the block list.

A refusal costs nothing but time, and says why:

| Refusal | Shown as |
| --- | --- |
| not letters only | "Letters only" |
| prompt missing | "Needs ARB in it" |
| too short | "Longer than the letters, please" |
| not in the dictionary | "Not in the dictionary" |
| played already | "Ben already played that" |
| blocked | "Pick another word" |

At most `SF_TRIES_PER_SECOND` (5) tries a second per player are checked.
Extras are dropped, which is invisible to a person typing and stops a script.
It is a token bucket: a burst of up to five tries at once, refilling at five
a second.

### 5.2 The dictionary

- **ENABLE**, a public-domain English word list of about 170,000 words in
  lower case, saved as `backend/data/words/enable.txt` with a note of where it
  came from and its licence.
- **A block list**, `backend/data/words/blocked.txt`: slurs and the like. They
  are refused, and never become prompts or appear on screen as an example.
  It is the English list of LDNOOBW (CC BY 4.0, Shutterstock) cut to single
  words, plus the plurals and other forms of those words that ENABLE
  carries, since every form is a separate word here (§5.1). Source, licence
  and changes are in `backend/data/words/README.md`. Matching is exact: a
  blocked word inside a longer word blocks nothing.
- Both are loaded once by `backend/wordlist.py`. `sfwords.load()` builds the
  prompt index (§7) at startup, in about half a second. Neither is ever sent
  to a client.

ENABLE is North American, but it already carries many British spellings
(*colour*, *harbour* and *yoghurt* are all in it). Whether to add a British
list for the rest is the owner's question (§14).

## 6. The fuse

### 6.1 Hidden and random

When a bomb is lit, the server draws its fuse at random from the current
stage's range and stores the moment it will go off. **That moment and the fuse
length are never sent to any client, on any key.** A phone never gets a
countdown. To make the bomb sound alive, the server only exposes a coarse
ticking `pace` (`0` steady, stepping `1` → `2` → `3` in the final seconds via
`SF_PACE_THRESHOLDS`) so the ticking sound speeds up right before detonation,
while the exact fuse length and deadline remain hidden on the server.

**The minimum hold.** When a bomb arrives, the holder always gets at least
`SF_MIN_HOLD_SECONDS` (4) before it can go off. If the fuse would end sooner,
it is pushed back to arrival + 4 s. Nobody is blown up by a bomb they have
not seen yet.

### 6.2 Stages

The round's clock sets the stage. The stage is public: the fuses change
colour, and the shared screen announces it.

| Stage | From | Fuse range | Letters | Fuse colour |
| --- | --- | --- | --- | --- |
| Slow burn | 0:00 | 15 to 30 s | easy | `--bs-green` |
| Burning | 1:30 | 10 to 22 s | easy or medium, half and half | `--bs-orange` |
| SHORT FUSE | 3:00 | 6 to 14 s | medium or hard, half and half | `--bs-pink`, with the burst **SHORT FUSE!** |

The stage's name is printed on the shared screen as well as shown by colour.

### 6.3 When a bomb goes off

1. The holder loses a heart. The burst **BOOM** lands on their seat, and their
   phone flashes and buzzes.
2. Their letters are shown with a word that would have worked: the shortest
   word containing them that nobody has played this round and that §5.1
   would accept (so never the letters alone, and never a blocked word), ties
   broken at random. "ARB: you could have played BARB." (BARB is one of five
   four-letter answers, with ARBS, CARB, DARB and GARB; ARB itself is a word,
   but not longer than its letters.)
3. If that took their last heart, they are out (§9).
4. After `SF_BOOM_SECONDS` (2), the bomb is lit again, with a new fuse and new
   letters, for the next free player clockwise from the seat where it went
   off, unless the bomb count has dropped (§4).

### 6.4 Pause

**Pause** freezes every fuse, the stage clock and all input. The server keeps
each fuse's remaining time. **Resume** starts them again from where they
stopped.

How: every fuse is kept as the moment it goes off on the **round clock**
(`sfrules.RoundClock`), which counts play time and stops while paused. So
Pause stops one clock and every fuse and the stage stop with it, and Resume
restarts it from exactly the time it stopped at, to the last bit.

## 7. Prompts

A prompt is two or three letters (`SF_PROMPT_LENGTHS`) that appear side by
side in at least `SF_PROMPT_MIN_SOLUTIONS` (50) dictionary words. Every prompt
dealt has dozens of answers at the very least.

**Difficulty.** At startup, `sfwords.py` counts the dictionary words
containing each candidate. The candidates are ranked by that count and cut
into thirds: the most common third is **easy** (`ER`, `ING`, `AN`), the middle
**medium**, the rarest **hard**. Cutting by rank, not by fixed counts, keeps
the tiers right whatever word list is loaded.

A word counts once for a prompt however often the letters appear in it, and
blocked words count for nothing. A candidate that is itself a blocked word is
dropped whatever its count (four three-letter ones would otherwise qualify).
With ENABLE and the block list that leaves 3,356 prompts, 457 of two letters
and 2,899 of three:

| Tier | Prompts | Answers each |
| --- | --- | --- |
| easy | 1,118 | 33,889 down to 396 |
| medium | 1,119 | 395 down to 135 |
| hard | 1,119 | 135 down to 50 |

Ties in count are ranked alphabetically, so the cut is the same everywhere.

**Dealing.** Every new holder gets new letters, drawn from the stage's mix
(§6.2). The same prompt never shows on two bombs at once.

## 8. Hearts and the Spark card

- Everyone starts the round with `SF_LIVES` (2) hearts; never more than
  `SF_LIVES_MAX` (3).
- **The Spark card.** Each player has eight different letters
  (`SF_SPARK_SIZE`), dealt in proportion to how often letters occur in the
  dictionary, never J, Q, X or Z (`SF_SPARK_EXCLUDE`). Every letter of the card
  that appears in a word you play lights up. Light all eight and you earn a
  heart, up to the maximum, and a new card. The new card starts unlit: the
  word that finished the old one lights nothing on it. At the maximum you
  still get the new card.
- The card is public: the shared screen shows each player's progress ("6/8")
  beside their hearts, and the phone shows the card itself. It gives the
  word you choose a second reason: a long word can light half your card.

## 9. Ghosts

A player with no hearts left is a **Ghost** for the rest of the round. Their
seat on the ring goes hollow and grey. They are skipped when bombs pass.

A Ghost's phone shows the whole round live: every bomb, its letters, and what
each holder is typing (§11). And once a round, a Ghost may **bet on the
survivor**: pick one player who is still in. If that player wins the round,
the Ghost scores `SF_GHOST_BET_POINTS` (3). A bet can't be changed once made.

## 10. Scoring

A round pays each player one point for every player who went out **strictly
before** them:

```text
round points = the number of players eliminated before you
             + SF_GHOST_BET_POINTS if your Ghost bet named the winner
```

With 20 players, the survivor takes 19, the first out takes 0. Players who go
out on the same tick (two bombs going off at once) share a place, and each
takes the points for it. If the last players all go out on the same tick,
they share the win.

Totals add across the night's rounds. The highest total wins; a tie gives
joint winners.

**Badges** at the end of each round, for the reveal and worth no points:
**LONGEST WORD**, **QUICKEST** (the fastest good word after a bomb arrived,
or after the host's New letters) and **MOST DEFUSED**. A tie goes to whoever
got there first, so each badge has one name.

## 11. Live typing

While you hold a bomb, what you type is shown to everybody as you type it:
under your seat on the shared screen, and in the feed on every phone.
Watching someone type "GARBGE" with two seconds left is half the fun of the
genre.

The phone sends the field's contents at most `SF_TYPING_HZ` (10) times a
second, only while holding, and at most `SF_WORD_MAX` (30) letters. The server
passes it on to every viewer. It is never checked or stored. Only a word
submitted with Enter is.

## 12. Visibility

| Everyone sees | Only you see | Nobody sees |
| --- | --- | --- |
| the ring, every heart, every Spark card's progress, who holds each bomb and its letters, live typing, every accepted word and who played it, the stage, the round clock, Ghost bets once the round ends | your own Spark card's letters, your own refusals, your Ghost bet until the round ends | when any fuse will go off, the dictionary, the prompt index and its difficulty counts |

The secret that matters is the fuse. The snapshot-leak test drives a room
through a whole round and checks that no snapshot, for any viewer, carries
the go-off time, the fuse length, or anything computed from them, such as a
"seconds left".

The phone's view is the real one. The shared screen reaches people through
the call's screen-share, a second or so late. Holders must never rely on it,
so every phone carries the live state of the round itself.

## 13. Screens

Everything is drawn from toon components (PARTY_GAMES.md §3). The header is
`.bs-bar` with the two-sticker logo **SHORT / FUSE**.

### 13.1 The phone

| Stage | What is on it |
| --- | --- |
| Sign in, join, lobby | As Bullshit Quiz. The lobby has nothing to write: the burst **YOU'RE IN!**, the player count, and "Warm up your spelling." |
| Waiting for a bomb | Your hearts, your Spark card (`.sf-spark`: eight letter tiles, lit tiles filled yellow with a tick), "Nearest bomb: 2 seats away", and the feed: each bomb's holder, letters and live typing. When a bomb is one seat away the card turns orange with **NEXT!** and the phone buzzes. |
| Holding | The whole stage turns pink. The letters in a giant tilted sticker, the word field under them, and the bomb sparking in the stage's colour. A refusal shakes the field (with the reason in `.bs-error`, so it is not motion alone). A good word: **DEFUSED!** and the bomb flies off the top. |
| Boom | The **BOOM** burst, a heart emptying, and "ARB: you could have played BARB." |
| Ghost | "You're out." The feed, and **Bet on the survivor**: the living players as chips; tap one, then **Lock it in**. |
| Round over | The burst **LAST ONE STANDING: AMA**, the badges, your points, the leaderboard. |
| Final | The standings and the burst. |

**The keyboard.** iOS only opens the keyboard on a tap, so the word field
stays on screen and focused for the whole round. It does not appear when a
bomb arrives. While you are not holding, what you type goes nowhere and the
field says "Wait for a bomb". The field sets `autocomplete="off"`,
`autocorrect="off"`, `autocapitalize="off"`, `spellcheck="false"` and
`enterkeyhint="send"`. Some phone keyboards still suggest words regardless.
Like a word-finder site on another device, that is left to the honour system,
as in any party game played over a call.

### 13.2 The shared screen (host page)

| Stage | What is on it |
| --- | --- |
| Lobby | The join card, the roster chips, **Rounds tonight**, **Hearts**, **Start the round**. |
| Playing | **The ring**: every player as a chip round an oval, with their name, their hearts (filled and hollow, so not colour alone) and their Spark progress. Each bomb is a round ink bomb with a sparking fuse, sitting by its holder, the holder's chip raised, the letters in a sticker and the live typing under it. In the middle: the stage name and its clock, "14 of 20 still in", and the last eight good words with who played them. **Pause**, **New letters** on each bomb. |
| Boom | **BOOM** on the seat, the heart emptying, the would-have-worked word. |
| Round over | The survivor's burst, the badges, the Ghost bets that came in, the leaderboard, **Next round**. |
| Final | The standings, the burst, **New game night**. |

Draw the bomb and the ring as inline SVG, with the 4px ink stroke and an
offset shadow, for the same reason as Hive Mind's hexagons. With 30 seats the
chips shrink to initials, and the full name shows on the holder's raised
chip.

**Sound.** Bullshit Quiz's `play` and `buzz`, with a mute button. The sizzle
loops at one steady rate per stage and never speeds up as a fuse runs down.
A sizzle that sped up would leak the fuse.

## 14. Not in this version (for the owner)

- **British spellings.** ENABLE already has many (*colour*, *harbour*). Add a
  British list for the ones it lacks? It needs one with a licence that allows
  it.
- **Teams.** Four teams of five, a bomb per team, any teammate may answer
  it, and the team shares its hearts. Nobody waits at all, but nobody owns a
  word either.
- **Spell it.** A round where the phone says a word out loud (the browser's
  speech synthesis) and the holder must spell it before the fuse goes. This is
  the closest thing to a spelling bee, and a different game.
- **The Ghost hex.** Once per round, a Ghost may give one living player hard
  letters on their next bomb. It gives Ghosts more to do, at the cost of
  spite.

## 15. Worked examples

### Example A: words against ARB

| Typed | Result |
| --- | --- |
| carbon | accepted |
| GARBAGE | accepted (case does not matter) |
| barb | accepted: four letters, longer than ARB |
| arb | "Longer than the letters, please" |
| bra | "Needs ARB in it": the letters are there, but not in order |
| car-boot | "Letters only" |
| carbon, again later in the round | "Ama already played that" |
| carbons | accepted: a different word |

### Example B: the fuse

Slow burn, a bomb lit on Ama at 0:00. The server draws a fuse of 17.0 s and
tells nobody.

- Ama plays CARBON at 0:05.2. The bomb goes to Ben with new letters, `OU`.
- Ben plays HOUSE at 0:11.0. The bomb goes to Chi with `PL`.
- Chi tries PLAY, already played this round, then APLE, not in the
  dictionary. The fuse runs out at 0:17.0: **BOOM**, and Chi loses a heart.
  "PL: you could have played PLY."
- The bomb is lit again at 0:19.0 for Dee, the next free player after Chi,
  with a new fuse.

The minimum hold: a bomb whose fuse runs out at 0:22.0 reaches Eli at 0:19.5.
That would leave Eli 2.5 seconds, so the fuse is pushed to 0:23.5.

### Example C: a round's points

Six players. Fay goes out first, then Eli. Then two bombs go off on the same
tick, on Dee and Chi, both on their last heart. Ben goes out next, and Ama is
the last one standing.

```text
Fay  0 before                = 0   + Ghost bet on Ama (won) +3 = 3
Eli  1 before (Fay)          = 1   + Ghost bet on Ben (lost)   = 1
Dee  2 before (Fay, Eli)     = 2
Chi  2 before (Fay, Eli)     = 2
Ben  4 before                = 4
Ama  5 before                = 5
```

### Example D: the Spark card

Ama's card is `A E L N O R S T`. CARBON lights A, N, O and R. STEEL lights E,
L, S and T: all eight. Ama has one heart left of two, so goes back up to two,
and gets a new card.

## 16. Config (`backend/config.py`)

```python
# --- SHORT FUSE (docs/SHORT_FUSE.md) ------------------------------------
SF_MIN_PLAYERS = 2
SF_MAX_PLAYERS = 30
SF_ROUNDS_DEFAULT = 3
SF_LIVES = 2
SF_LIVES_MAX = 3
SF_PLAYERS_PER_BOMB = 6
SF_STAGES = (                  # (starts at second, fuse range in s, letters mix)
    (0,   (15, 30), {"easy": 1.0}),
    (90,  (10, 22), {"easy": 0.5, "medium": 0.5}),
    (180, (6, 14),  {"medium": 0.5, "hard": 0.5}),
)
SF_STAGE_NAMES = ("Slow burn", "Burning", "SHORT FUSE")
SF_MIN_HOLD_SECONDS = 4
SF_BOOM_SECONDS = 2
SF_PROMPT_LENGTHS = (2, 3)
SF_PROMPT_MIN_SOLUTIONS = 50
SF_WORD_MAX = 30
SF_SPARK_SIZE = 8
SF_SPARK_EXCLUDE = "jqxz"
SF_GHOST_BET_POINTS = 3
SF_TRIES_PER_SECOND = 5
SF_TYPING_HZ = 10
SF_TICK_SECONDS = 0.1          # a fuse is checked ten times a second
SF_GRACE_SECONDS = 30
SF_UNDO_SECONDS = 10
SF_CODE_LENGTH = 4
```

## 17. Edge cases and rulings

- **Two holders play the same word at once.** The server takes them in the
  order they arrive. The second is refused: "Ama already played that".
- **A word arrives after the fuse ran out**, even by a hair, or at the very
  moment it runs out: too late. The
  server's clock is the only clock. A fuse is random anyway, so a few
  milliseconds of network decide nothing that luck had not already.
- **A holder's phone drops.** The fuse keeps burning. Dropping the connection
  never saves you from a bomb you hold. A reconnecting player is skipped when
  bombs pass, until they are back.
- **A player gone longer than `SF_GRACE_SECONDS`** is out of the round, as if
  they had lost their last heart at that moment. They are back in for the
  next round if they return.
- **Everyone left is reconnecting.** The round pauses itself and resumes when
  somebody is back.
- **The host's New letters** on a bomb deals new letters to the same holder
  and gives them a fresh minimum hold. Meant for a prompt that turns out to
  be unfair, not for rescuing a friend.
- **Two players left, one bomb**: it passes back and forth between them.
  That is the final, and the shared screen says so.

## 18. Acceptance checklist

- [x] Each worked example in §15 is a test in `tests/test_sfrules.py`.
- [x] No snapshot, for any viewer and in any phase, carries a fuse's go-off
      time, its length, or anything derived from either.
- [x] The dictionary and the prompt index are never sent to a client.
- [x] The minimum hold holds: no bomb goes off within `SF_MIN_HOLD_SECONDS`
      of reaching a player, including after New letters.
- [x] The bomb count follows §4 as players go out, and no player ever holds
      two bombs.
- [x] Passing skips Ghosts, holders and reconnecting players.
- [x] Pause freezes every fuse and the stage clock, and Resume restores the
      exact remaining times.
- [x] Rate limiting drops tries beyond `SF_TRIES_PER_SECOND` without an
      error to the player.
- [x] Same-tick eliminations share a place and its points.
- [x] The sizzle and every animation run at a rate fixed by the stage alone.
- [x] The phone works for a full round with the keyboard open, on iOS and
      Android (persistent in-place input field with mobile keyboard hints).
- [x] The guard test: nothing Short Fuse uses (`partyseats.py`, `sfroom.py`,
      `sfserver.py`, `sfrules.py`, `sfwords.py`) ever imports the mailer.
- [x] The word list's source and licence are recorded next to it.
