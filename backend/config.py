"""All gameplay tunables live here (timers, team size, levels, currency, perks).

Single source of truth per docs/ARCHITECTURE.md §2 — nothing else in the
codebase may hard-code these values.
"""

from __future__ import annotations

# --- Teams ---
# A team never fields two players on the same game (RelayEngine.assign_game),
# so the registry is what caps a team: one seat per registered game, plus the
# single Duelist seat whose game the server picks from the duel catalogue.
# Registering a game raises the ceiling on its own — there is no hand-kept
# number here to fall out of step with the games that actually exist.
DUEL_SEATS_PER_TEAM = 1      # a duel has two sides, so one champion per team
MIN_PLAYERS_PER_TEAM = 4     # both teams need this many players to start
TEAM_IDS = ("alpha", "bravo")
TEAM_NAME_MAX = 20           # longest host-set team name


def max_players_per_team(game_count: int) -> int:
    """The most PLAYING members one team can hold (the leader is extra).

    `game_count` is the number of registered game modules. Every playing member
    but the Duelist needs a game of their own, and the Duelist's comes from the
    duel catalogue instead, so the ceiling is one seat per game plus the duel
    seat. Below this a match is merely small; above it `start_blocker` could
    never be satisfied, because somebody would have no game left to be given.
    """
    return game_count + DUEL_SEATS_PER_TEAM

# --- Levels, timers & currency (docs/REDESIGN_PLAN.md) ---
# The timer/currency/perk values below are PROVISIONAL pending the V6 playtest
# (docs/TASK_LIST.md V7, docs/PLAYTEST_GUIDE.md). They are reasoned starting
# points, not yet tuned from real play data — adjust them from the playtest.
# Rounds each team must clear to win. This is the *default*; the host picks the
# length of their own match (MIN_LEVEL_COUNT..max_level_count()).
LEVEL_COUNT = 10
MIN_LEVEL_COUNT = 3          # shorter than this is not a race

# How deep every game's difficulty table is (docs/GAME_MODULE_SPEC.md: each
# table has LEVEL_COUNT + BONUS_LEVEL_OFFSET rows, tiers 11..13 being bonus-only
# headroom). This is a fixed contract with the game modules and does NOT move
# when a host shortens their match — a short match plays *fewer* rungs of the
# same ladder, not a shorter ladder.
DIFFICULTY_TIERS = 13
WAIT_SECONDS = 180           # cleared-status hold before it lapses back to solving
CURRENCY_PER_CLEAR = 1       # paid once per player per level, on the first clear
CURRENCY_BONUS_FIRST = 3     # first successful bonus of a level
CURRENCY_BONUS_REPEAT = 1    # each later bonus that level (diminishing returns)
BONUS_LEVEL_OFFSET = 3       # bonus puzzle = own game at level + this offset


def max_level_count() -> int:
    """The longest match the game tables can serve.

    The finale still owes a bonus board harder than itself, so the top
    BONUS_LEVEL_OFFSET tiers are reserved and the last *main* rung is what is
    left. Deepen every game's table and this rises with it.
    """
    return DIFFICULTY_TIERS - BONUS_LEVEL_OFFSET


def difficulty_tier(round_number: int, rounds: int) -> int:
    """Which rung of the 13-row table round `round_number` of `rounds` plays.

    A shorter match is a quicker race, not an easier one: the rungs are spread
    so every match length starts at tier 1 and finishes at the hardest main
    tier, with the bonus reaching the top of the table either way. At the
    default length this is the identity — round 7 of 10 is tier 7.

        3 rounds ->  1  5 10
        4 rounds ->  1  4  7 10
       10 rounds ->  1  2  3  4  5  6  7  8  9 10
    """
    top = max_level_count()
    if rounds <= 1:
        return top
    clamped = min(max(round_number, 1), rounds)
    return 1 + round((clamped - 1) * (top - 1) / (rounds - 1))

# A game may cap its own board with `payload["time_limit_seconds"]`
# (docs/GAME_MODULE_SPEC.md). The engine publishes that deadline to the player
# and kills the board this many seconds later — slack the player never sees,
# covering an answer already in flight when the deadline passes. Games without
# the key are unlimited, which is still the default.
PUZZLE_GRACE_SECONDS = 5

# --- Duels (the Duelist role; docs/DUEL_MODULE_SPEC.md) ---
# A Duelist earns green for their team by beating the opposing Duelist. These
# are the engine-side costs; the move set and the per-round choice window come
# from the duel module itself, so different duel games cost different time.
DUELS_PER_LEVEL = 2          # duels a Duelist plays per level: the main, then
                             # one bonus. After the last the series is over and
                             # both champions go green until the level advances.
DUEL_INTERVAL_SECONDS = 30   # gap from one duel resolving to the next starting
DUEL_REVEAL_SECONDS = 3      # reveal beat between rounds of the same duel
DUEL_PENALTY_SECONDS = 60    # advance lock on the losing team, once per level
DUEL_WIN_CURRENCY = 2        # paid to the winning team, doubling per...
DUEL_CURRENCY_CAP = 8        # ...consecutive win, capped here
# --- Staked duels (BID WAR) ---
# A staked duel is bought, not given: the Duelist asks their Grandmaster for
# coins out of the team purse, and bids with exactly what they are handed. The
# grant is spent whether they win or lose, so funding a champion is a real
# trade against the perk shop.
# Below this in EITHER purse the server deals a free duel instead: teams open
# a match on nothing, and a staked duel fought with two empty hands is decided
# by a tiebreak neither side paid for.
DUEL_STAKE_MIN_PURSE = 8
DUEL_STAKE_REQUEST_SECONDS = 25  # the window a Grandmaster has to answer
DUEL_STAKE_DEFAULT = 10          # auto-granted when they never do (capped by
                                 # what the purse actually holds, including 0)
# The sale is funded by the two stakes and paid out at a multiple of them, so
# money does enter the game but only in proportion to what was actually risked:
#
#     pool = 2 * min(stake_a, stake_b) * DUEL_STAKE_POOL_MULTIPLIER
#
# `min`, not the sum, and that is the load-bearing part. Sizing the pool off the
# combined stake means out-staking your opponent inflates the prize you are
# bidding for, and staking everything becomes the only correct move — the exact
# degenerate shape the first version of this had. Off the smaller stake, out-
# staking only buys bidding power: it cannot grow the pot, so there is a best
# stake to find and going past it burns coins. Matching your opponent is what
# makes the sale worth having, which is a decision two Grandmasters make about
# each other without ever speaking.
DUEL_STAKE_POOL_MULTIPLIER = 4   # 3-5 is the intended band; higher = more money
DUEL_STAKE_POOL_FLOOR = 20       # a backstop so two poor teams still have a sale
DUEL_STAKE_LOTS = 5              # lots the pool is cut into

# The per-round choice window. Each duel module declares its own natural cost
# (`choice_seconds`: 5s to throw a hand, 10s to read a hand of cards), and the
# host may override it for the whole match so every duel runs at the pace their
# group wants. `None` on the match means each duel keeps its own.
DUEL_ROUND_SECONDS_MIN = 3   # below this nobody reads the board, they guess
DUEL_ROUND_SECONDS_MAX = 30
# What the host's picker offers, inside those bounds.
DUEL_ROUND_SECONDS_CHOICES = (3, 5, 8, 10, 12, 15, 20, 30)

# --- Link duels (/explore rooms; backend/duelroom.py) --------------------
# Two people, one link, one duel, outside any match. A room has no teams, no
# purses and no levels, so the two numbers a duel would normally read off a
# match have to come from somewhere: here.
#
# BID WAR is the only staked duel, and a room's grant is EQUAL to both sides —
# unlike a match's, which is unequal by design because a Grandmaster chooses
# how much to back their champion and that choice is the game. Nobody makes
# that choice in a room, so an unequal grant would not be a decision, only an
# unfair sale. Through `pool_for`, 20 a side buys a 160-coin sale in
# DUEL_STAKE_LOTS pieces, which is roughly the shape a well-funded match duel
# has. Deliberately not derived from DUEL_STAKE_DEFAULT: the auto-grant a
# silent Grandmaster gets and the fixed grant a room hands out are answers to
# different questions, and tying them together would hide that.
DUEL_ROOM_STAKE = 20
DUEL_ROOM_REVEAL_SECONDS = 3     # the beat before the next round, as in a match
# A room with nobody in it aged out. Its link stops resolving at that point, so
# this is really "how long a link is good for once everyone has stopped
# looking at it" — a tab left open keeps touching the room and it lives on.
DUEL_ROOM_TTL_SECONDS = 1800

# Perk catalogue: leader-only purchases from the team currency pool.
#   "seconds" — the effect duration/extension where the perk has one.
#   "amount"  — currency moved, for the perks that move currency.
#   "effect"  — marks a SCREEN-EFFECT perk: the server stamps a deadline on the
#               victim and the client renders it. These are cosmetic and
#               therefore *unenforceable* — a determined player can disable one
#               in devtools — so they are priced as annoyances, not counters.
#               Every other attack is enforced server-side.
# An attack that would land on nobody is rejected, not wasted (see
# RelayEngine._apply_attack), so a perk never costs currency for no effect.
# Costs run 1..8 rather than the old 1..4. The spread is the point: with
# everything inside a coin or two of everything else, a Grandmaster could hold
# the whole shop and never trade one purchase against another. Now the cheap
# plays stay impulse buys and the two that decide fights — Reflect, which
# bounces an attack back at its buyer, and Silence, which blinds a Grandmaster
# outright — cost enough to be worth saving for. PROVISIONAL: see
# docs/PLAYTEST_GUIDE.md.
PERKS: dict[str, dict] = {
    # --- attacks: enforced ---
    "freeze":      {"name": "Freeze",      "kind": "attack",  "cost": 4, "seconds": 10,
                    "desc": "A random opponent can't submit for 10s."},
    "scramble":    {"name": "Scramble",    "kind": "attack",  "cost": 3,
                    "desc": "A random solving opponent gets a fresh board."},
    "clock_burn":  {"name": "Clock Burn",  "kind": "attack",  "cost": 4, "seconds": 30,
                    "desc": "Burn 30s off a random cleared opponent's wait."},
    # Skim costs more than it takes on purpose: it is attrition that hurts you
    # too (net -1 each), a way to deny a purchase, never a way to farm.
    "skim":        {"name": "Skim",        "kind": "attack",  "cost": 2, "amount": 1,
                    "desc": "Steal 1 from the opponent's pool."},
    "silence":     {"name": "Silence",     "kind": "attack",  "cost": 7, "seconds": 30,
                    "desc": "Blind the enemy Grandmaster for 30s: roster, "
                            "feed and bomb manual."},
    # --- attacks: screen effects (cosmetic) ---
    "wobble":      {"name": "Wobble",      "kind": "attack",  "cost": 2, "seconds": 12,
                    "effect": "wobble",
                    "desc": "A random opponent's board wobbles for 12s."},
    "static":      {"name": "Static",      "kind": "attack",  "cost": 2, "seconds": 10,
                    "effect": "static",
                    "desc": "Screen noise over a random opponent's board."},
    "mirror":      {"name": "Mirror",      "kind": "attack",  "cost": 3, "seconds": 10,
                    "effect": "mirror",
                    "desc": "Flip a random opponent's board for 10s."},
    "blackout":    {"name": "Blackout",    "kind": "attack",  "cost": 3, "seconds": 4,
                    "effect": "blackout",
                    "desc": "Black out a random opponent's board for 4s."},
    # --- defense ---
    "shield":      {"name": "Shield",      "kind": "defense", "cost": 3,
                    "desc": "Blocks the next incoming attack."},
    "reflect":     {"name": "Reflect",     "kind": "defense", "cost": 8,
                    "desc": "Bounces the next attack back at its buyer."},
    "insurance":   {"name": "Insurance",   "kind": "defense", "cost": 3,
                    "desc": "A failed bonus keeps its earnings this level."},
    "extend_wait": {"name": "Extend Wait", "kind": "defense", "cost": 1, "seconds": 60,
                    "desc": "+60s on a chosen cleared teammate's wait."},
}

# Screen-effect ids the client knows how to render. Kept here so the engine can
# reject a mistyped `effect` in the catalogue rather than stamping a deadline
# no renderer will ever pick up.
SCREEN_EFFECTS = ("wobble", "static", "mirror", "blackout")

# Avatar catalogue. A player picks a face at the join screen; a signed-in
# player's pick is remembered on their account (`accounts.set_avatar`).
#
# An avatar is *not* stored as markup — it is a code, one base-36 digit per
# slot below, in this order, and the client draws the face from it. That split
# matters for two reasons:
#
# * A code travels in `Player.public()`, so it reaches every other client over
#   the WebSocket. The client draws SVG with `innerHTML`, so anything that got
#   into this field and then into that markup would be script injection. A
#   fixed-length string of digits, bounds-checked here, cannot be.
# * The drawings live in the client (`AVATAR_VARIANTS` in frontend/app.js) and
#   this dict is what they are allowed to vary. `tests/test_avatars.py` asserts
#   the two agree, so adding a hat means editing both on purpose.
#
# A slot whose variant 0 means "nothing" (hat, extra) is why plain faces are
# still reachable: code "0000000" is a bare face, not an error.
AVATAR_SLOTS: dict[str, int] = {
    "back":  8,   # ground colour behind the head
    "skin":  8,   # head fill
    "eyes":  8,   # googly, squint, spiral, winking, ...
    "mouth": 8,   # grin, gawp, squiggle, tongue, ...
    "brow":  5,   # 0 = none, then angry/surprised/unibrow/...
    "hat":   8,   # 0 = none, then tophat/cap/antenna/crown/...
    "extra": 7,   # 0 = none, then glasses/moustache/eyepatch/...
}

# One base-36 digit per slot, lower case. Fixed length, so a code is either the
# right shape or it is rejected outright.
AVATAR_CODE_LENGTH = len(AVATAR_SLOTS)
_AVATAR_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def avatar_digit(value: int) -> str:
    """The base-36 digit for a variant index."""
    return _AVATAR_DIGITS[value]


def avatar_decode(code: str) -> list[int] | None:
    """A code as one variant index per slot, or None if it is not a valid code.

    Rejects rather than clamps: a code the client did not mean is a bug worth
    seeing, and the caller already has a good fallback (the seeded face).
    """
    if not isinstance(code, str) or len(code) != AVATAR_CODE_LENGTH:
        return None
    out: list[int] = []
    for digit, count in zip(code.lower(), AVATAR_SLOTS.values()):
        at = _AVATAR_DIGITS.find(digit)
        if at < 0 or at >= count:
            return None
        out.append(at)
    return out


def avatar_normalise(code: str | None) -> str | None:
    """A valid code in canonical (lower-case) form, or None.

    None is the answer for both "nothing was picked" and "that was not a code",
    because both mean the same thing downstream: fall back to the face seeded
    from the player's id.
    """
    if code is None:
        return None
    decoded = avatar_decode(code)
    if decoded is None:
        return None
    return "".join(avatar_digit(value) for value in decoded)


# Role catalogue (docs/TASK_LIST.md V8): the Grandmaster (team leader) assigns
# each player a role in the lobby; the game picker then only offers that
# role's games.
#   games=None    -> any registered game (Generalist).
#   games=[]      -> reserved, not assignable (no matching game shipped yet).
#   duel=True     -> the Duelist: the *server* picks the game, the role is
#                    mirrored (both teams field one or neither does), and the
#                    player duels the opposing Duelist instead of solving.
#   fixed=True    -> the role carries exactly one game and assigns it itself;
#                    the Grandmaster picks *who* holds the role, never what
#                    they play. `assign_game` is refused for these.
#   required=True -> every team must field exactly one, or the match can't
#                    start. Only the Defuser: the bomb is the game no team
#                    opts out of.
ROLES: dict[str, dict] = {
    "logician":         {"name": "Logician",         "games": ["sweep", "threadline"]},
    "technocrat":       {"name": "Technocrat",       "games": ["rewire", "lane_shift"]},
    "spatial_reasoner": {"name": "Spatial Reasoner", "games": ["mirror_run", "shadow_cast"]},
    "puzzle_master":    {"name": "Puzzle Master",    "games": ["decant", "stackdrop"]},
    "spymaster":        {"name": "Spymaster",        "games": ["echo", "overprint"]},
    "generalist":       {"name": "Generalist",       "games": None},
    "defuser":          {"name": "Defuser",          "games": ["bomb_defuse"],
                         "fixed": True, "required": True},
    "duelist":          {"name": "Duelist",
                         "games": ["rps_duel", "crown_duel", "number_clash",
                                   "bid_war"],
                         "duel": True},
}


def role_allows(role_id: str, game_id: str) -> bool:
    """True if the role may be assigned `game_id` (Generalist allows all)."""
    games = ROLES[role_id]["games"]
    return games is None or game_id in games


def role_assignable(role_id: str) -> bool:
    """True if the role can be given to a player at all (reserved roles can't)."""
    games = ROLES[role_id]["games"]
    return games is None or bool(games)


def role_is_duel(role_id: str | None) -> bool:
    """True for a role whose player duels instead of solving puzzles."""
    return bool(role_id) and bool(ROLES.get(role_id, {}).get("duel"))


def role_fixed_game(role_id: str | None) -> str | None:
    """The one game a `fixed` role assigns itself, or None.

    The Duelist is deliberately *not* one of these: the server picks its game
    from the duel catalogue at random, so there is no single id to return.
    """
    if not role_id:
        return None
    role = ROLES.get(role_id, {})
    if not role.get("fixed"):
        return None
    return role["games"][0]


def required_roles() -> list[str]:
    """Roles every team must field exactly one of."""
    return [role_id for role_id, role in ROLES.items() if role.get("required")]

# --- Server behaviour ---
SUBMIT_MIN_INTERVAL_MS = 300     # reject submissions arriving faster than this
MATCH_TTL_SECONDS = 1800         # evict finished/idle matches after this long

# --- Rejoin codes ---
# A player who loses their browser recovers their seat by typing this code, so
# it has to survive being read aloud across a noisy room: no 0/O, 1/I/L, or the
# lowercase half of the alphabet. Six characters over 31 symbols is ~9x10^8
# combinations, far past guessing a live match dry before it ends.
REJOIN_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
REJOIN_CODE_LENGTH = 6

# --- Accounts (backend/accounts.py, backend/auth.py) ----------------------
# Accounts are OPTIONAL: guest join is still the fast path into a match, and
# nothing in the engine knows an account exists. What an account buys is a
# durable identity — a seat you can reclaim from a new device, or after the
# browser storage that holds a rejoin code is gone.
#
# Unlike everything else in this file, accounts DO touch disk. They have to:
# an in-memory account is deleted by the next deploy, which is strictly worse
# than the rejoin code it replaces. This is the one exception to the
# in-memory-only rule in CLAUDE.md, and it is confined to accounts — match
# state stays in memory exactly as it was.
ACCOUNTS_DB_PATH = "var/relay.db"   # relative to the repo root; override with
                                    # RELAY_DB_PATH

# Field limits. Deliberately generous: a name field that rejects real names is
# a bug, not a security control.
NAME_MAX = 60                # first name / last name, each
EMAIL_MAX = 254              # the RFC 5321 ceiling on an address
USERNAME_MIN = 3
USERNAME_MAX = 24
USERNAME_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789_-"
PASSWORD_MIN = 8             # length is the only rule; see accounts.py on why
PASSWORD_MAX = 200           # scrypt cost is paid on the server, so cap input

# scrypt work factors (hashlib.scrypt). n=2**15 lands around 100ms on a modest
# box: slow enough to make an offline guess expensive, fast enough that a login
# does not stall the event loop. Raise `SCRYPT_N` as hardware improves; stored
# hashes carry their own parameters, so old ones keep verifying.
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_SALT_BYTES = 16
SCRYPT_KEY_BYTES = 32
# scrypt needs 128*n*r bytes (~33.5MB at these settings) and OpenSSL refuses to
# allocate more than 32MB unless asked, so the limit has to be stated or every
# hash raises. Headroom is deliberate: it is a ceiling, not an allocation, and
# it lets SCRYPT_N be raised here without tripping over a second knob.
SCRYPT_MAXMEM = 128 * 1024 * 1024

# Session cookie. A session is a random opaque token in the database, not a
# signed blob: logging out has to actually revoke it, and a signed cookie
# cannot be revoked without a server-side list anyway.
SESSION_COOKIE = "relay_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 30   # 30 days; a league runs for weeks

# One-time email tokens. Short lives, because every one of them is a way into
# an account that skips the password.
VERIFY_TTL_SECONDS = 60 * 60 * 24    # 24h — a verification mail can wait a day
RESET_TTL_SECONDS = 60 * 60          # 1h — a password reset should not
MAGIC_TTL_SECONDS = 15 * 60          # 15m — a login link is used immediately
TOKEN_BYTES = 32                     # 256 bits of url-safe randomness

# Throttling. Crude on purpose: one in-memory counter per address, which is all
# a single-worker MVP can honestly offer. It exists to stop a loop hammering
# somebody's inbox, not to defeat a botnet.
EMAIL_SEND_MIN_INTERVAL_SECONDS = 60   # per address, per kind of mail
LOGIN_MAX_ATTEMPTS = 10                # failures before an address is paused
LOGIN_LOCKOUT_SECONDS = 15 * 60

# --- ROLL CALL, the room quiz (docs/QUIZ_ROLL_CALL.md) --------------------
# A quiz has no levels, no currency and no clock, so none of the above applies
# to it. What it does have is a score, and the shape of that score is the only
# tuning this game takes.
QUIZ_BASE_POINTS = 100        # a correct guess
QUIZ_SPEED_MAX = 50           # the first correct answer's bonus on top
QUIZ_SPEED_DECAY = 0.8        # and it decays down the order: 50, 40, 32, 26…
QUIZ_MIN_PLAYERS = 2          # fewer than two and there is nothing to guess
QUIZ_NAME_MIN = 2
QUIZ_NAME_MAX = 18            # fits a card on a phone at two columns
QUIZ_TOKEN_BYTES = 24         # a participant's personal link
QUIZ_SAT_OUT = "__sat_out"    # what the subject of a question locks instead

# --- BULLSHIT QUIZ (docs/BULLSHIT_QUIZ.md) ---------------------------------
# Most of this game's numbers are not tunables: the wager range (1..N-1) and
# the truthful reward (N or N // 2) are functions of the player count, and
# live in backend/bsquiz.py as such. What is left is the shape of the room.
BS_MIN_PLAYERS = 3            # an author, one bullshitter and one guesser
BS_MAX_BULLSHITTERS = 3       # so a round shows 2, 3 or 4 options
BS_QUESTION_MAX = 140
BS_OPTION_MAX = 60
BS_EXPLANATION_MAX = 280      # the optional line shown on the reveal
BS_NAME_MIN = 2
BS_NAME_MAX = 18
BS_GRACE_SECONDS = 30         # a dropped socket counts as "left" only after this:
                              # phones drop the connection when the screen locks
BS_UNDO_SECONDS = 10          # how long the host can take back "Reset the room"
BS_CODE_LENGTH = 4            # the join code the host shares in the group chat

# The question bank (docs/BULLSHIT_QUIZ.md §0, 27 October 2026). Everybody
# writes a few questions; the host tags every one, blind to who wrote it, and
# sets how many rounds the night has; bsquiz.plan_rounds fills them. The
# weights are provisional until a playtest.
BS_QUESTIONS_PER_PLAYER = 3
BS_ROUNDS_DEFAULT = 12
BS_ROUNDS_MAX = 90            # every question a full room of 30 could write
BS_TAGS = ("fascinating", "mid", "bland", "out")   # "out" is never played
BS_TAG_WEIGHTS = {"fascinating": 9, "mid": 3, "bland": 1}   # best first
BS_REPEAT_WEIGHTS = (1.0, 0.5, 0.2)   # an author's first, second, third pick

# The discussion runs on a clock and the ballot stays shut until it ends, so
# the speaking perks reach everybody (docs/BULLSHIT_QUIZ_PERKS.md §0).
BS_TALK_SECONDS_PER_SPEAKER = 60      # two to four minutes a round
BS_OPENING_SECONDS_PER_SPEAKER = 30   # the openings: no Mute Button yet
BS_TALK_EXTEND_SECONDS = 30           # the host's "+30 s"
BS_TICK_SECONDS = 0.5                 # how often the server checks the clocks

# Perks (docs/BULLSHIT_QUIZ_PERKS.md). One unique perk per player for the
# game, chosen in a draft before the quiz. Values are provisional until a
# playtest.
BS_DRAFT_PICK_SECONDS = 15            # each player's turn to pick
BS_DRAFT_MAX_OFFERS = 5               # open trade offers one player may have out
BS_FLOOR_SECONDS = 20                 # Hot Seat, Mute Button, Last Word
BS_REACTION_SECONDS = 8               # time to answer with Objection! or Not My Problem
BS_FORBIDDEN_MAX_SLIPS = 5            # Forbidden Words stops costing after this many
BS_PERK_POINTS = {
    "ride_or_die": 5,
    "terrible_judgement": 5,
    "lone_wolf": 10,
    "call_bullshit": 5,
    "victory_lap": 10,
    "target_audience": 5,
    "honourable_mention": 5,
    "damage_control": 5,      # the most it wins back
    "pickpocket": 3,
    "forbidden_words": 2,     # per slip
}

# --- PARTY GAMES: what Hive Mind, Read the Room and Short Fuse share ---------
# (docs/PARTY_GAMES.md). The prompt bank reuses Bullshit Quiz's four review
# tags and weights on purpose, so a host who has tagged one bank has tagged
# them all. Deck tags say whether a built-in prompt is fit for any room.
PARTY_TAGS = BS_TAGS
PARTY_TAG_WEIGHTS = BS_TAG_WEIGHTS
PARTY_DECK_TAGS = ("family", "spicy")
PARTY_REPEAT_WEIGHTS = BS_REPEAT_WEIGHTS   # an author's first, second, third pick
PARTY_DEFAULT_TAG = "mid"      # built-in and host-written prompts, until retagged
PARTY_SPICY_DEFAULT = False    # spicy built-in prompts stay out unless the host allows them
PARTY_NAME_MAX = 18            # the in-game name, as BS_NAME_MAX
PARTY_HOST_COOKIE_SECONDS = 60 * 60 * 24 * 30   # how long the host door stays open

# --- HIVE MIND (docs/HIVE_MIND.md) -------------------------------------------
# Scoring settled by the owner, 18 December 2026 (HIVE_MIND.md §0): one answer
# each; an answer nobody else wrote is worth HM_UNIQUE_POINTS, and every other
# player who wrote it takes HM_SHARE_PENALTY off for each of them, down to 0;
# the biggest group (the hive) also scores one point per player in it.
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
HM_HIVE_PAUSE_SECONDS = 2.0    # the beat before the hive lands (HIVE_MIND.md §8)
HM_GRACE_SECONDS = 30
HM_UNDO_SECONDS = 10
HM_CODE_LENGTH = 4
HM_TICK_SECONDS = 0.5

# --- READ THE ROOM (docs/READ_THE_ROOM.md) -----------------------------------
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

# --- SHORT FUSE (docs/SHORT_FUSE.md) -----------------------------------------
SF_MIN_PLAYERS = 2
SF_MAX_PLAYERS = 30
SF_ROUNDS_DEFAULT = 3
SF_LIVES = 2
SF_LIVES_MAX = 3
SF_PLAYERS_PER_BOMB = 6
SF_STAGES = (                  # (starts at second, fuse range in s, letters mix)
    (0, (15, 30), {"easy": 1.0}),
    (90, (10, 22), {"easy": 0.5, "medium": 0.5}),
    (180, (6, 14), {"medium": 0.5, "hard": 0.5}),
)
SF_STAGE_NAMES = ("Slow burn", "Burning", "SHORT FUSE")
SF_MIN_HOLD_SECONDS = 4
SF_PACE_THRESHOLDS = (5.5, 3.0, 1.4)  # seconds left -> ticking pace 1, 2, 3 (0 above)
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
SF_ROUNDS_MAX = 10             # the host's Rounds tonight, 1 to this
SF_LIVES_MIN = 2               # the host's Hearts: SF_LIVES_MIN to SF_LIVES_MAX
SF_RECENT_WORDS = 8            # good words in the middle of the ring
SF_STALL_SECONDS = 1.0         # unticked longer than this (Reset then Undo): the gap is a pause
