"""A Tekken 3 fighter's moves grafted onto a donor's TTT2 moveset (Graft3), as tekken6's Graft6 and
convert/moveset.py's Converter graft theirs.

The source is moves3.Fighter: the fighter's D file, the common file and the program's tables (groups, input
sequences, reaction records, voice table), all read from the player's own disc at import. The donor is a TTT2
moveset and its motion pack from the player's install. The rules that need both games are learnt at import (learn:
the fighters both games have, paired by command), never stored.

What becomes what:
* every move of the fighter's own file -> a new move, named prefix_mNNN (its index); a common-file move that one of
  them goes on to (a row, a transition, its END) -> a new move too (prefix_cNNN), converted when first reached;
* his stance (global id STANCE) and crouch (CROUCH) take the donor's alias slots 1 and 2 (and every slot naming the
  donor's stance or crouch), with the donor's as counterparts: their lists are his plus the donor's rows into TTT2-only
  moves (tag out, tag throws, ...: merge_donor_extras) whose input his own list does not answer (answered_by); his
  movement states (ROLES: global id -> the TTT2 state of that role) get the donor's rows of that state the same way;
* his intros and wins (INTROS, WINS) play in the donor's round-start list in place of the donor's own (direct);
* an attack's reaction: one of the donor's reaction rows (sDm_ ...), picked by the learnt votes (Learnt.reaction);
  a throw's connect gets a copy of the donor's connect reaction naming his victim move;
* rows whose `who` is false for him: dropped (moves3.Fighter's counts); rows whose requirement has no rule
  (REQUIREMENT_RULES): dropped and counted;
* bounds: Tekken 3 has none; the definition's MOVESET['bounds'] are TTT2's (Graft3.bounds), Tag Assault on them;
* voice: a move's shouts at its start; the shouts and cries the throw sequences a move starts have him say (moves3:
  his throws', his f,f+1+2's roar, ...), at their frames (not on his throws' victim moves: the opponent plays them);
  in the 3DS look (look_voice), its own shouts on moves Tekken 3 leaves silent (the definition's LOOK_3DS voice
  'moves') as shouts past his Tekken 3 list (look_voice_rows); the Tekken 3 look's moveset has none (TTT2 says a
  move's shout n as shout n modulo the list's count: past his list, one of his others). In the Tekken 3 look every
  move of his carries TTT2's mark of saying nothing (no_random_shout): TTT2 would give his attacks random shouts
  of his list, which Tekken 3 never does.
  Also in the Tekken 3 look, as Tekken 3 plays them: a move's listed voice is a row on its frame 1 (Tekken 3 says
  it on the move's frame 1 only; TTT2 fires no row before the frame a move is entered at, so a follow-up entered
  later says nothing either), and one voice at a time (one_voice: a voice the next one starts before it ends
  says a copy cut there, voice3.Cut; TTT2 would play both on).

Commands: plain cmd -> TTT2 direction bits (cmd >> 4, numpad n = bit n) and buttons (PRESS | nib; ANY | nib for
"either of"); the dashes -> DASH_FORWARD / DASH_BACK; an input sequence -> a TTT2 input sequence (its steps from the
program's table); a group call -> a TTT2 group (the program's group, gated for him); END -> the LIST_END row. Windows
and start frames 1:1 (OPEN_WINDOW -> OPEN).

Animations: move n's TTT2 animation is 0x4000 | (the donor pack's count + k): anim_keys[k] is an anim3.AnimRef key
('o025', 'c148') or ('hold', key, frames) (a pose part holding the last frame); write(clip) asks the caller for each
key's TTT2 animation bytes. A victim clip (his throws make the opponent play it) gets its tail re-split for the
TTT2 down move its move ends in (victim_handoff).

Nothing of either game is in this file: ids, format rules and the rules learnt at import only. Written for this
project (no third-party code).
"""
import collections
import re
import struct

from ..convert import idmaps as M
from ..convert import movelist_rows as MR
from ..convert import moveset as MS
from ..convert import move_overrides, tagcombo, tagsystem
from ..convert.voice import DAMAGE_VOICE as TTT2_DAMAGE_VOICE
from ..movesets import REACTION_MOVE_FIELDS, TTT2 as LAYOUT
from ..ttt2 import animation, motbin, motion
from . import exe as X
from . import moves3, voice3
from .moves3 import Ref

# ------------------------------------------------------------------------------------------------ TTT2's format
LIST_END, GROUP, GROUP_END = M.LIST_END, M.GROUP, M.GROUP_END
TT_END = M.END_REQ['ttt2']
STANDING, CROUCHING = 0x8001, 0x8002            # alias slots of the stance and the crouch (a target)
DASH_FORWARD, DASH_BACK = 0x8001, 0x8002        # cancel directions of the dashes
VOICECLIP_END = 0xFFFFFFFF                      # the end of a voice clip list
SILENT_N = MS.SILENT_SHOUT & 0xFFFFFF            # TTT2's shout number that says nothing (999)
LIST_VOICE_FRAME = 1                            # Tekken 3 says a move's listed voice on its frame 1 only
SEQ0 = 0x800D                                   # a cancel direction from here on: input sequence (direction - SEQ0)
PRESS, ANY = 0x40000000, 0x20000000             # a cancel's button: pressed (a chord: all), any of
RELEASED = 0x80000000                           # an input sequence step without a button
OPEN = 0x7FFF                                   # a window's end: open
START = 0x8001                                  # a property row's frame: as the move starts
AS_ENTERED = 0x8000                             # (its bit: as the move is entered, on whatever frame)
ANIM_PACK = 0x4000                              # an animation id: the motion pack's body MOTA
ALIASES = 56
THROW_LEVEL = MS.THROW_LEVEL                    # a throw connect's hit level (its low half)
THROW_FLAG = 0x40                               # a throw attempt's hit level: this bit in the high half (0x400512)
THROW_SIDES = (3, 4, 5, 6)                      # TTT2: the throw connected from a side (front, back, left, right)
THROW_STATES = range(3, 23)                     # TTT2: the throw connected, by the opponent's state and side (3..22)
# A TTT2 cancel row's extradata value decides whether taking the row catches the opponent (puts him into the victim
# move its target names; a target with none: move 0). Its throw-connect rows carry the capture value, and it is a
# throw pair's 'auto' row as well, so the learnt 'auto' value can be the capture: only a Tekken 3 throw-connect row
# gets it (Graft3.capture). The family: the value's bits but 0x8000, a flag of its own (TTT2 has 0x80 and 0x8080,
# 0x185 and 0x8185, ... and the capture with it on a few throw connects).
CAPTURE_BITS = 0x7FFF
DAMAGE_DEAL = 0x8058                            # a throw connect's damage, dealt at the row's frame
THROW_CAMERA = 0x82E9
# TTT2 reaction row pushback, its Tekken 3 record curve field (moves3.PUSHBACKS), the row's angle and the record's
PUSHES = (('pb_front', 'push1', 'dir_front', 'push0'), ('pb_back', 'push1', 'dir_back', 'push0'),
          ('pb_left', 'push1', 'dir_left', 'push0'), ('pb_right', 'push1', 'dir_right', 'push0'),
          ('pb_front_ch', 'push3', 'dir_front_ch', 'push0'), ('pb_downed', 'guard_push0', 'dir_downed', 'push4'),
          ('pb_block', 'guard_push1', None, None))
PLAIN_THROW = PRESS | 0x5                       # a cancel's button: 1+3 pressed (the plain throw)
TURN_ROW = 0x8000                               # a cancel extradata bit: the facing turns half round as the row is
# taken (in game: a converted END row with it turned him at the row; TTT2's own turn-round jumps, rolls and get-ups
# have it [P]), Tekken 3's row flag bit 7 (moves3.ROW_TURN). Learnt values mostly agree; ties and rows with no pair
# of their own did not, so the bit follows Tekken 3's on every row
KEEP_FRAME = 0x400                              # a cancel extradata bit: the next move goes on from this move's frame
# count (facts: TTT2's X -> X_H rows 0x401, a tag exit 0x4BC; 0xBC restarts at frame 1 [P]). Tekken 3's moves
# that go on in the same clip continue its timeline (a roll into its follow-up, a jump into its later hits
# [P data]), and so does a row whose mode keeps the timeline (moves3.KEEP_MODES: a get-up held on into its
# turn-around half, c083 from its frame 10) [P code + data]; a move into another clip starts it at frame 1. Learnt
# values keep the bit only on such rows (Graft3.same_clip, moves3.Fighter.keeps_timeline): the stance's jumps
# began at the stance's frame count and missed their early attack windows (u/f+4 a late kick)
VOICE_PROP = MS.POSE_VOICES[0]                  # value = voice type << 24 | n (convert/voice.py)
VOICE_TYPES = {2: 2}                            # Tekken 3 sound type -> TTT2 voice type: a move's shout n (0x2000|n)
# = the n-th of its type-2 list = voice3's kiai()[n] = convert/voice.py's shout n; type 3 (damage voice) is left out
# (counted): voice.voice_values numbers damage voices from the list's end, and no Tekken 3 move was seen with one
# (his throws' sequences say some: Graft3.voice_value numbers them as TTT2 does)
DAMAGE_VOICE = voice3.DAMAGE                    # Tekken 3's damage voices (sound type 3)
MS_DAMAGE_VOICE = TTT2_DAMAGE_VOICE             # TTT2's damage voice type (convert/voice.py)
OWN_BANK = voice3.OWN_BANK                      # a voice entry of his own bank (voice3.kinds_of keeps only these)
HAND_PROPS = MS.HAND_ROWS | {0x82D5}            # hand-shape rows (a template's, not copied)
SOUND_PROPS = {VOICE_PROP, 0x82FB}              # voice and sound rows (a template's, not copied)
OWN_AT_HIT = 'hit'                              # a 3DS look's own shout's frame: the move's first active frame
NEAR, BACK_TURNED, TURNED = 35, 69, (77, 78)    # TTT2 requirements: the opponent at most param away, back turned,
SIDE, SIDE_AWAY, HIT = (148, 149), (146, 147), 46  # turned to a side; the player's side facing / turned away; the hit
DIRECTIONS = 0x3FE                              # TTT2 direction bits d/b .. u/f (numpad n = bit n)
NEUTRAL = 0x20

# ------------------------------------------------------------------------------------------------ Tekken 3's ids
# global ids of a role (the public id list; moves3: the program resolves them through the fighter's map)
STANCE, CROUCH = 3, 40
INTROS = (0, 1, 2)
WINS = (3431, 3432, 3433, 3434)
# movement states -> the TTT2 state of that role (tagsystem.state_name of TTT2's names): they get the donor's rows of
# that state (tag out while walking, ...)
ROLES = {21: 'sWALKF', 22: 'sWALKF', 23: 'sWALKF', 24: 'sWALKB', 25: 'sWALKB', 26: 'sWALKB', 27: 'sDASHF',
         29: 'sDASHF', 30: 'sDASHB', 32: 'sDASHB', 36: 'sRUNF', 37: 'sRUNF', 38: 'sRUNF', 39: 'sRUNF',
         283: 'sYOKE', 285: 'sYOKE'}
P = 'param'
# Tekken 3 requirement (moves3.REQUIREMENTS) -> TTT2 requirement rows ((condition, param), P = the row's own); a
# requirement not here drops its row (counted). [P] 2..19, "my throw connected" by the opponent's state and the side
# it was caught from, within param: both programs compute the code the same way (Tekken 3 0x80031134, TTT2's
# handler 0x04050B28: the angle to the opponent below 0x2AAA, its state word 0x80 (lying; 0x200: the other way
# up) -> 10..13 / 14..17, 0x40 (standing) -> 2..5, 0x20 (crouching) -> 6..9, by the side 0/2/1/3; above 0x5555
# 18/19), TTT2's codes one higher (its lying ones 11..18, standing 3..6 = front/back/left/right); [P] 36 back
# turned: both test the facing angle > 0x4000 (TTT2 69, player+196); 37/38 turned to a side: both test the half-word
# before that angle (Tekken 3 0x4E38..0x7FFF / 0x8000..0xB1C6, TTT2 77/78 0x3FFF..0x7FFF / 0x8000..0xBFFF: TTT2's
# ranges are wider); 24/25 distance: Tekken 3's S+0xF8 is the pair's distance entry (the push check runs below
# 3000 of it), TTT2 35 = that distance <= param (25's "<" becomes "<="); 62..65 the player's side: Tekken 3's S+0xC6
# = 0 while its x is below the opponent's, TTT2 148/149 = the side facing (angle <= 0x4000), 146/147 turned away
# (> 0x4000); Tekken 3 lists the turned-away rows (64/65) first, so 62/63 after them are the facing ones; 26 the
# move hit (S+0xD1, the flag the throw code tests) -> TTT2 46 (facts 27: the follow-up on hit). Not here: 51
# (S+0xD5 = body contact, set by the push check; TTT2 has no requirement for it: walking into the opponent pushes).
REQUIREMENT_RULES = {
    0: ((0, 0),),
    24: ((NEAR, P),), 25: ((NEAR, P),),
    26: ((HIT, 0),),
    36: ((BACK_TURNED, 0),),
    37: ((TURNED[0], 0),), 38: ((TURNED[1], 0),),
    62: ((SIDE[0], 0),), 63: ((SIDE[1], 0),),
    64: ((SIDE_AWAY[0], 0),), 65: ((SIDE_AWAY[1], 0),),
}
for _k in range(2, 20):
    REQUIREMENT_RULES[_k] = ((_k + 1, P),)
THROW_CONNECTS = frozenset(k for k, rows in REQUIREMENT_RULES.items() if rows[0][0] in THROW_STATES)


def throw_side(condition):
    """The side (THROW_SIDES) of a TTT2 throw-connected condition: its code within its group of four."""
    return THROW_SIDES[(condition - THROW_SIDES[0]) % len(THROW_SIDES)]
# hit parts (the 4 bytes of a hit shape) -> TTT2 hit locations: the model's matrix slots -> the pack skeleton's bones
# (the joint map of the pack: TTT2 bones 0..21); higher parts are points the program names -> still points 70..73
SLOT_BONES = {0: 0, 1: 1, 2: 5, 3: 6, 4: 7, 5: 8, 6: 9, 7: 10, 8: 11, 9: 12, 10: 13, 11: 3, 12: 14, 13: 15, 14: 16,
              15: 17, 16: 18, 17: 19}
POINTS = {18: 70, 19: 70, 21: 70, 23: 71, 24: 71, 25: 72, 26: 72, 27: 73}
# A first part from 24 is no place on him: the program hits with the lines its particles moved along that frame
# (0x80047BA4: parts[0] >= 24 -> the attacker's particle lines, filled at 0x8006FAB8) [P code]. The gas part's cloud
# leaves his hips (effects3.gas): its hit is the line from that body bone out to the part's point [G its reach]
POINT_FROM = {27: 3}

# ------------------------------------------------------------------------------------------------ reaction kinds
# What a hit does to the victim, in both games: how its reaction move ends (STAND: back to the stance, CROUCH: to the
# crouch, DOWN: on the floor (the chain of next moves never comes back), NONE: the reaction plays nothing) and how many
# frames it keeps the victim airborne (airborne end - start; 0: not). Tekken 3's victim moves carry airborne bytes on
# TTT2's scale (the same reaction pairs 37/37, 47/47, 51/51 ... in the fighters both games have), so a record and a
# row compare field by field.
STAND, CROUCH_END, DOWN, NONE_END = 'stand', 'crouch', 'down', 'none'
KIND_STEPS = 8                                   # next moves followed before calling it DOWN
REFERENCE_VICTIM = 0                             # the Tekken 3 fighter whose map plays the victim moves (fid)
# Tekken 3 record field (exe.REACTION_FIELDS index) -> TTT2 reaction row field, weight. The record's order is the
# program's (0x8002EB7C: guarding 10/11; S+0x60 & 0x200 -> 13; S+0x60 & 4 -> 12; counter hit 2/3; else by the side
# hit from: front 0/1, side 1 -> 4/5, back 8/9, side 3 -> 6/7; standing even, crouching odd). Field 13 is the hit on
# a downed victim (its move keeps it up as long as TTT2's 'downed' one). Side 1 = TTT2's left [G].
KIND_FIELDS = ((0, 'default', 8.0), (2, 'ch', 4.0), (1, 'crouch', 3.0), (3, 'crouch_ch', 2.0), (8, 'back', 2.0),
               (10, 'block', 2.0), (9, 'crouch_back', 1.0), (11, 'crouch_block', 1.0), (4, 'left', 1.0),
               (6, 'right', 1.0), (13, 'downed', 1.0), (5, 'crouch_left', 0.5), (7, 'crouch_right', 0.5))
AIR_SCALE = 16.0                                 # air frames that cost as much as another end
POOL_MARGIN = 0.5                                # another fighter's row only when it fits this much better
LAUNCH = tagcombo.LAUNCH                         # air frames of a launch (TTT2's tag combo test)


def t3_reaction_kind(victim, attacker, gid, steps=KIND_STEPS):
    """(end, air frames) of the victim move a Tekken 3 record names (global id gid), played through the victim's map
    (moves3.Fighter); an id the victim's map leaves to the opponent (a borrowed move) through the attacker's.
    None when neither has it."""
    def find(g):
        for w in (victim, attacker):
            t = w.target(g)
            if t is not None:
                return w, t
        return None, None
    w, t = find(gid)
    if t is None:
        return None
    m = w.move(t)
    air = m.airborne_end - m.airborne_start if m.airborne_start else 0
    g, seen = m.transition, {gid}
    for _ in range(steps):
        if g == STANCE:
            return STAND, air
        if g == CROUCH:
            return CROUCH_END, air
        if g in seen:
            break
        seen.add(g)
        w, t = find(g)
        if t is None:
            return None
        g = w.move(t).transition
    return DOWN, air


def ttt2_reaction_kind(m, v, steps=KIND_STEPS):
    """(end, air frames) of the move a TTT2 reaction field names (move id v of moveset m: motbin.read), or None."""
    moves = m.tables['moves']
    t = m.resolve_alias(v)
    if t is None or t >= len(moves):
        return None
    stance, crouch = m.resolve_alias(STANDING), m.resolve_alias(CROUCHING)
    if t == stance:
        return NONE_END, 0
    x = moves[t]
    air = x['airborne_end'] - x['airborne_start'] if x['airborne_start'] > 0 else 0
    j, seen = m.resolve_alias(x['transition']), {t}
    for _ in range(steps):
        if j == stance:
            return STAND, air
        if j == crouch:
            return CROUCH_END, air
        if j is None or j >= len(moves) or j in seen:
            break
        seen.add(j)
        j = m.resolve_alias(moves[j]['transition'])
    return DOWN, air


def kind_cost(want, got):
    """How far a TTT2 field's kind is from a Tekken 3 field's: another end 1, the air frames' difference / AIR_SCALE
    (at most 1), one launching (LAUNCH) and the other not 1 more; an unknown side 0.5."""
    if want is None or got is None:
        return 0.5
    cost = 0.0 if want[0] == got[0] else 1.0
    cost += min(1.0, abs(want[1] - got[1]) / AIR_SCALE)
    if (want[1] >= LAUNCH) != (got[1] >= LAUNCH):
        cost += 1.0
    return cost


def record_kinds(victim, attacker, record):
    """[(TTT2 field, weight, Tekken 3 kind)] of a reaction record (KIND_FIELDS)."""
    return [(f2, w, t3_reaction_kind(victim, attacker, record[k])) for k, f2, w in KIND_FIELDS]


def row_cost(kinds, m, row):
    """The weighted kind_cost of TTT2 reaction row `row` of moveset m against record_kinds' list."""
    return sum(w * kind_cost(k, ttt2_reaction_kind(m, row[f2])) for f2, w, k in kinds)


# ------------------------------------------------------------------------------------------------ learning
# Tekken 3 fighter id -> the TTT2 motion row of the same fighter (both games have them)
PAIRS = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 8: 33, 9: 9, 10: 10, 11: 11, 12: 12, 13: 13, 14: 41,
         17: 20}
PATH_STEPS = 4                                  # presses from the stance the pairing walks
STICK_ORDER = (5, 6, 4, 2, 3, 1, 8, 9, 7)       # numpad, plainest first (the press a row is keyed by)
REACTION_KEYS = 14                              # reaction record fields that name moves (exe.REACTION_FIELDS)
DAMAGE_BAND = 10


def window(v):
    """A Tekken 3 window end -> TTT2's."""
    return OPEN if v == moves3.OPEN_WINDOW else v


def directions(cmd):
    """A plain cmd's directions -> TTT2 direction bits (0: any)."""
    d = (cmd >> 4) & DIRECTIONS
    return 0 if d == DIRECTIONS else d


def buttons(cmd):
    """A plain cmd's buttons -> TTT2's cancel button (0: none)."""
    nib = cmd & moves3.BUTTONS
    if not nib:
        return 0
    return (ANY if cmd & moves3.ANY_OF and nib & (nib - 1) else PRESS) | nib


def requirement_rows(req, param):
    """A Tekken 3 requirement -> TTT2 requirement rows [(condition, param)], or None (no rule)."""
    rule = REQUIREMENT_RULES.get(req)
    if rule is None:
        return None
    return [(c, param if p == P else p) for c, p in rule]


def sequence_inputs(seq):
    """An exe.Sequence -> TTT2 input rows [(direction, button)]: each step's direction bit, its buttons (PRESS on the
    last step, plain on the others, ANY for "either of"), RELEASED for a step without a button."""
    out = []
    for k, v in enumerate(seq.steps):
        d, b = X.step_direction(v), X.step_buttons(v)
        nib = b & moves3.BUTTONS
        if not nib:
            button = RELEASED
        elif k == len(seq.steps) - 1:
            button = (ANY if b & moves3.ANY_OF and nib & (nib - 1) else PRESS) | nib
        else:
            button = nib
        out.append((1 << d if 1 <= d <= 9 else NEUTRAL, button))
    return out


def sequence(f, cmd):
    """f.sequence(cmd), or None when the program names none for it (or the table points outside the program)."""
    try:
        return f.sequence(cmd)
    except ValueError:
        return None


def hit_location(part):
    """A hit part -> a TTT2 hit location (None: no rule)."""
    if part in SLOT_BONES:
        return SLOT_BONES[part]
    return POINTS.get(part)


# --- commands, for the pairing ----------------------------------------------------------------------------------
def t3_step(f, r):
    """The step of a Tekken 3 row: ('p', numpad, buttons), ('d', 6 | 4), ('s', ((numpad, buttons), ...)), 'auto',
    or None (a row the walk does not take)."""
    c = r.cmd
    if c == X.DASH:
        return ('d', 6)
    if c == X.BACK_DASH:
        return ('d', 4)
    if c >= X.END:
        s = sequence(f, c) if c not in (X.GROUP_CALL, X.GROUP_RETURN) else None
        if s is None:
            return None
        return ('s', tuple((X.step_direction(v), X.step_buttons(v) & moves3.BUTTONS) for v in s.steps
                           if X.step_direction(v) != 5 or X.step_buttons(v) & moves3.BUTTONS))
    nib = c & moves3.BUTTONS
    if not nib:
        return 'auto' if c == moves3.ANY_OF else None
    ds = moves3.direction_set(c)
    stick = next(n for n in STICK_ORDER if not ds or n in ds)
    return ('p', stick, (nib & -nib) if c & moves3.ANY_OF and nib & (nib - 1) else nib)


def step_rank(st):
    """A step's plainness (movelist_rows' ranks): automatic, a press (its stick, its buttons), a sequence, a dash."""
    if st == 'auto':
        return (0, 0, 0)
    if st[0] == 'p':
        return (1, STICK_ORDER.index(st[1]), bin(st[2]).count('1'))
    return (1, 0, len(st[1])) if st[0] == 's' else (2, 0, 0)


def t3_commands(f, steps=PATH_STEPS):
    """{Ref: (step, ...)}: the fewest presses from the stance that reach each move, through rows without a
    requirement (automatic rows free; of a move's rows into the same move, the plainest step)."""
    start = f.target(STANCE)
    best = {start: ()}
    order = 0
    queue = [(0, order, start, ())]
    while queue:
        queue.sort()
        cost, _, ref, path = queue.pop(0)
        if cost >= steps:
            continue
        found = []
        for row in f.rows(ref):
            r = row.record
            if r.req or r.cmd in (X.END, X.GROUP_CALL, X.GROUP_RETURN):
                continue
            t, st = f.target(r.move), t3_step(f, r)
            if t is not None and st is not None:
                found.append((step_rank(st), len(found), t, st))
        for _, _, t, st in sorted(found):
            if t in best:
                continue
            p, c = (path, cost) if st == 'auto' else (path + (st,), cost + 1)
            best[t] = p
            order += 1
            queue.append((c, order, t, p))
    return best


def ttt2_commands(m):
    """{move: (step, ...)} of a TTT2 moveset (motbin.read): movelist_rows' walk, steps as t3_step's."""
    w = MR.Walk(m.tables, m.aliases)
    found = MR.paths(w, set(range(len(m.tables['moves']))))
    numpad = {1 << n: n for n in range(1, 10)}
    out = {}
    for mv, path in found.items():
        key = []
        for step, _, _, _, _ in path:
            if step is None:
                continue
            if step[0] == 'press':
                key.append(('p', numpad.get(step[1][0], 5), step[1][1] & moves3.BUTTONS))
            elif step[0] == 'dash':
                key.append(('d', 6 if step[1] == DASH_FORWARD else 4))
            else:
                key.append(('s', tuple((numpad.get(s, 5), b & moves3.BUTTONS) for s, b in w.sequence(step[1])
                                       if numpad.get(s, 5) != 5 or b & moves3.BUTTONS)))
        out[mv] = tuple(key)
    return out


def ttt2_step(w, r):
    """t3_step's step of a TTT2 row (movelist_rows.Walk w)."""
    kind = w.kind(r)
    if kind == 'press':
        s, b = w.presses(r)[0]
        return ('p', {1 << n: n for n in range(1, 10)}.get(s, 5), b & moves3.BUTTONS)
    if kind == 'dash':
        return ('d', 6 if r['direction'] == DASH_FORWARD else 4)
    if kind == 'auto':
        return 'auto'
    return None


def pair(f, m):
    """[(Ref, TTT2 move)]: the moves of Tekken 3 fighter f (its own and the common file's) and TTT2 moveset m reached
    by the same command (the first of each side in table order)."""
    by3, by2 = {}, {}
    for ref, key in sorted(t3_commands(f).items()):
        if key:
            by3.setdefault(key, ref)
    for mv, key in sorted(ttt2_commands(m).items()):
        if key:
            by2.setdefault(key, mv)
    return sorted((by3[k], by2[k]) for k in set(by3) & set(by2))


def reaction_names(m, row):
    """{reaction field: the name of the move it plays} of TTT2 moveset m's reaction row."""
    out = {}
    for fld in REACTION_MOVE_FIELDS:
        t = m.resolve_alias(row[fld])
        out[fld] = m.move_name(t) if t is not None and t < len(m.tables['moves']) else '#%d' % row[fld]
    return out


def last_reaction(m, mv):
    """The reaction row of a TTT2 move's last (unconditional) hit condition, or None."""
    if mv['hit_condition'] is None:
        return None
    hc = M.hitconds(m, mv['hit_condition'])
    return hc[-1][2] if hc else None


def reaction_keys(record, hit_type, damage):
    """The keys a reaction record is learnt and looked up under, most specific first."""
    return [('record', tuple(record[:REACTION_KEYS])), ('standing', record[0]),
            ('class', hit_type, min(damage // DAMAGE_BAND, 5))]


def row_kind(direction, button):
    if direction == LIST_END:
        return 'end'
    if direction in (GROUP, GROUP_END):
        return 'group'
    if direction in (DASH_FORWARD, DASH_BACK):
        return 'dash'
    if direction >= SEQ0:
        return 'sequence'
    return 'press' if button else 'auto'


def t3_kind(r):
    if r.cmd == X.END:
        return 'end'
    if r.cmd in (X.DASH, X.BACK_DASH):
        return 'dash'
    if r.cmd >= X.END:
        return 'group' if r.cmd in (X.GROUP_CALL, X.GROUP_RETURN) else 'sequence'
    return 'press' if r.cmd & moves3.BUTTONS else 'auto'


def victim_handoff(data, nxt, next_kind, end=None):
    """A victim clip's TTT2 animation bytes re-split for the down move its move ends in (nxt: that move's frame 0,
    (nch, 3) of animation type next_kind), or None when it needs none. A converted clip keeps HARA_ROT1 upright and
    TTT2's down moves lie in it, while the game's pre-blend into the next move keeps HARA_ROT1: the thrown opponent
    sat up over the last 15 frames of each of his throws and dropped back as the down move began (seen in game).
    retarget.handoff keep_body: the same drawn body, the facing in which the next lies as he does, HARA_ROT1 the
    next's by the time the pre-blend starts (retarget.PREBLEND frames before `end`, the frame his move leaves the
    clip on, when that is before the clip's end)."""
    import numpy as np
    from ..convert import retarget
    clip = animation.decode(data, '>')
    v, kind = clip['values'].astype(np.float64), clip['type']
    nxt = np.asarray(nxt, np.float64)
    body = len(animation.BODY_DESCRIPTORS)
    if v.shape[1] < body or len(v) < 2 or len(nxt) < body:
        return None
    if retarget.handoff_mismatch(v, kind, nxt, next_kind) <= retarget.HANDOFF_NEEDED:
        return None
    F = len(v)
    last = F if end is None or not 0 < end < F else end
    split = retarget.handoff(v, kind, nxt[:v.shape[1]], next_kind, preblend=retarget.PREBLEND + (F - last),
                             keep_body=True)
    return retarget.encode(split, kind)


VICTIM_TURN_HOLD = 20          # frames a throw connect's victim clip keeps its turn half round (victim_turned)
VICTIM_TURN_EASE = 20          # frames its turn then goes back to the clip's own over (smoothstep)


def victim_turned(data, hold=VICTIM_TURN_HOLD, ease=VICTIM_TURN_EASE):
    """A throw connect's victim clip's TTT2 animation bytes with its turn (channel 2) half round about the vertical up to
    frame `hold`, back to the clip's own over the next `ease` frames (smoothstep; a third of the clip each when it is
    shorter than both), or None when it starts turned more than a quarter already or is not a 0x64 clip. As a throw
    connects TTT2 turns the victim half round, to the thrower's facing, and blends from his last pose into the clip:
    with the turn at 0 (as motion3 makes every clip) the blend drew his last pose under the new facing, so the
    opponent turned his back to Gon on the connect and swung round over the next frames; with the donor's own victim
    clip of that throw, whose turn starts half round, or with this clip so turned, he stays as he stood and takes the
    clip's pose at once. TTT2's own clip turns back before it ends, and so must this one: the facing takes the turn a
    move ends with, so one still half round at the end flipped the lying opponent as the next move began. The drawn
    body is the same frame for frame while the turn goes back (all seen in game)."""
    import numpy as np
    clip = animation.decode(data, '>')
    v, kind = clip['values'].astype(np.float64), clip['type']
    turn = 2
    if kind != animation.COMPRESSED or not len(v) or v.shape[1] < len(animation.BODY_DESCRIPTORS):
        return None
    T = animation.local_rotation(v[:, turn], kind)
    if T[0, 0, 0] + T[0, 2, 2] < 0:                     # turned more than a quarter about the vertical already
        return None
    F = len(v)
    if F <= hold + ease:                                # a short clip: a third each
        hold = ease = F // 3
        if not ease:
            return None
    s = np.clip((np.arange(F) - hold) / float(ease), 0.0, 1.0)
    a = np.pi * (1.0 - s * s * (3.0 - 2.0 * s))
    c, n = np.cos(a), np.sin(a)
    Ry = np.zeros((F, 3, 3))
    Ry[:, 0, 0], Ry[:, 0, 2], Ry[:, 1, 1], Ry[:, 2, 0], Ry[:, 2, 2] = c, n, 1.0, -n, c
    out = v.copy()
    out[:, [turn]] = animation.axis_angles((Ry @ T)[:, None])
    from ..convert import retarget
    return retarget.encode(out, kind)


def victim_thrower(data):
    """A throw connect clip's TTT2 animation bytes with its frame-0 ground offset carried in channel 0, or None when
    it has none. Tekken 3 lays out a throw's two clips about one origin, the victim's place (the victim's root starts
    on it, the thrower's off it, behind), and motion3 puts that frame-0 x, z in channel 1. TTT2's own throw clips
    (the donor's) carry it in channel 0, and as a throw connects TTT2 places the thrower so that his body stays
    where it is drawn by channel 0's first frame: with the offset in channel 1 it set his place on his body, the
    start blend of channel 1 then glided him back over the first frames, and the opponent slid to him (seen in
    game). The drawn body is the same every frame: channel 0 gains the offset turned by each frame's turn
    (channel 2), channel 1 loses it."""
    import numpy as np
    from ..convert import retarget
    clip = animation.decode(data, '>')
    v, kind = clip['values'].astype(np.float64), clip['type']
    if not len(v) or v.shape[1] < 3:
        return None
    o = np.array([v[0, 1, 0], 0.0, v[0, 1, 2]])
    if np.abs(o).max() < 0.5:
        return None
    T = animation.local_rotation(v[:, 2], kind)
    out = v.copy()
    out[:, 1, 0] -= o[0]
    out[:, 1, 2] -= o[2]
    moved = np.einsum('fij,j->fi', T, o)
    out[:, 0, 0] += moved[:, 0]
    out[:, 0, 2] += moved[:, 2]
    return retarget.encode(out, kind)


class Learnt:
    """What the fighters both games have teach: votes {key: Counter} for hit level classes, states (TTT2's vuln),
    cancel extradata and reactions (field -> Counter of the move names TTT2's rows play), and the pairing's stats."""

    def __init__(self):
        self.hitlevels = collections.defaultdict(collections.Counter)
        self.vulns = collections.defaultdict(collections.Counter)
        self.extradata = collections.defaultdict(collections.Counter)
        self.reactions = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
        self.airborne = collections.Counter()           # (Tekken 3's airborne bytes == TTT2's) votes
        self.flags = collections.Counter()              # (Tekken 3's hit flags == TTT2's high half) votes
        self.active = collections.Counter()             # TTT2 first_active - Tekken 3's, over attack pairs
        self.pairs = {}                                 # fid -> [(Ref, TTT2 move)]
        self.stats = collections.Counter()

    def add(self, f, m, pairs):
        """Learn from Tekken 3 fighter f and the same fighter's TTT2 moveset m, their paired moves."""
        w = MR.Walk(m.tables, m.aliases)
        for ref, j in pairs:
            x, y = f.move(ref), m.tables['moves'][j]
            self.vulns[x.state][y['vuln']] += 1
            if x.hit_type and y['hitlevel']:
                self.hitlevels[x.hit_type][y['hitlevel'] & 0xFFFF] += 1
                self.flags[x.hit_flags << 16 == y['hitlevel'] & 0xFFFF0000] += 1
                self.active[y['first_active'] - x.first_active] += 1
                self.airborne[(x.airborne_start, x.airborne_end, x.ground_fall) ==
                              (y['airborne_start'], y['airborne_end'], y['ground_fall'])] += 1
                self.stats['attack pairs'] += 1
                self.stats['attack pairs of the same damage'] += x.damage == M.hitconds(m, y['hit_condition'])[-1][1] \
                    if y['hit_condition'] is not None else 0
            rr = last_reaction(m, y)
            if x.reaction and x.reaction < 0x1000 and rr is not None:
                names = reaction_names(m, m.tables['reactions'][rr])
                for key in reaction_keys(f.reaction(ref), x.hit_type, x.damage):
                    for fld, n in names.items():
                        self.reactions[key][fld][n] += 1
                self.stats['reaction pairs'] += 1
            rows2 = collections.defaultdict(list)
            for r in w.rows(j):
                st = ttt2_step(w, r)
                if st is not None and r['extradata'] is not None:
                    rows2[st].append(m.tables['cancel_extras'][r['extradata']]['value'])
            ends = [r for r in M.cancels(m, y['cancel']) if r['direction'] == LIST_END]
            for row in f.rows(ref):
                r = row.record
                if r.cmd == X.END:
                    if ends and ends[0]['extradata'] is not None:
                        self.extradata[('end', r.flags)][m.tables['cancel_extras'][ends[0]['extradata']]['value']] += 1
                    continue
                st = t3_step(f, r)
                for v in rows2.get(st, ()):
                    self.extradata[(t3_kind(r), r.flags)][v] += 1 / len(rows2[st])

    @staticmethod
    def _top(c):
        return max(sorted(c), key=lambda v: c[v]) if c else None

    def hitlevel(self, x):
        """A Tekken 3 move's TTT2 hit level: the learnt class of its hit type (else the same value), its hit flags
        as the high half (they agree in most pairs: flags_kept)."""
        v = self._top(self.hitlevels.get(x.hit_type))
        return (x.hit_flags << 16 if self.flags_kept() else 0) | (x.hit_type if v is None else v)

    def flags_kept(self):
        return self.flags[True] >= self.flags[False]

    def vuln(self, state):
        v = self._top(self.vulns.get(state))
        return state if v is None else v

    def extra(self, kind, flags, skip=None):
        """The learnt TTT2 cancel extradata value of a Tekken 3 row (kind, flags), else None. skip(value): a value
        never given (the capture's family on a row that is not a throw connect)."""
        def top(c):
            return self._top(collections.Counter({v: n for v, n in c.items() if not (skip and skip(v))}))
        v = top(self.extradata.get((kind, flags), {}))
        if v is None:
            merged = collections.Counter()
            for (k, _), c in self.extradata.items():
                if k == kind:
                    merged.update(c)
            v = top(merged)
        return v

    def reaction_votes(self, record, hit_type, damage):
        """(the key used, {field: Counter of names}) for a reaction record, or (None, None)."""
        for key in reaction_keys(record, hit_type, damage):
            if key in self.reactions:
                return key[0], self.reactions[key]
        return None, None

    def airborne_kept(self):
        """Whether Tekken 3's airborne bytes agree with TTT2's in most attack pairs (else the template's are used)."""
        return self.airborne[True] > self.airborne[False]


def learn(t3, ttt2, log=print):
    """Learnt from the player's two games: t3 a disc.Tekken3 (its program and BNS files), ttt2 {motion row: TTT2
    moveset (motbin.read)} with at least PAIRS' rows."""
    L = Learnt()
    common = moves3.DFile(t3.bns(279))
    for fid, row in sorted(PAIRS.items()):
        if row not in ttt2:
            continue
        f = moves3.Fighter(moves3.DFile(t3.bns(280 + fid)), common, t3.exe, None)
        pairs = pair(f, ttt2[row])
        L.pairs[fid] = pairs
        L.add(f, ttt2[row], pairs)
        L.stats['pairs'] += len(pairs)
    log('Tekken 3 moves paired with TTT2\'s by command: %d over %d fighters' % (L.stats['pairs'], len(L.pairs)))
    return L


# ------------------------------------------------------------------------------------------------ the graft
class Graft3(MS.Converter):
    """The graft of a Tekken 3 fighter (moves3.Fighter with its animations) onto a donor's TTT2 moveset."""
    game = 't3'
    capture = None                                  # the donor's capture extradata value (_templates)
    face = None                                     # face3.Timelines: his face's rows on his moves (None: none)
    # a round-start pose of the donor's own: intro <x>_s[rl][ms], win <x>_w[ne][ms] (the pose names of all 58 TTT2
    # Direct lists follow it; a stance or a continue screen whose name also starts <x>_s does not)
    POSE_KIND = re.compile(r'^[A-Za-z]+_(s(?=[rl][ms](?:_|$))|w(?=[ne][ms](?:_|$)))')

    def __init__(self, fighter, learnt, donor, donor_pack, h2, newid, d, tag_states=None, log=print, victim=None,
                 pool=()):
        """fighter: moves3.Fighter (gated for him: his cell; animations set); learnt: learn's; donor: the donor's
        motbin (motbin.read) and donor_pack its motion pack; h2: TTT2 Heihachi's motbin (tag combos); newid: his motion
        row; d: the definition (MOVESET: 'name', optional 'prefix', 'tag_combos', ...); tag_states: tagsystem.TagStates
        of TTT2's movesets (None: every role state is one); victim: the moves3.Fighter whose map plays his reaction
        records' victim moves (REFERENCE_VICTIM's: converter(); None: his own); pool: other TTT2 movesets whose
        reaction rows he may take where the donor has none that fits (reaction())."""
        self.f, self.L, self.d, self.h2, self.k, self.h7 = fighter, learnt, donor, h2, None, None
        self.ref_victim = victim if victim is not None else fighter
        self.pool, self._pool = list(pool), None
        self.reaction_choice = {}                       # Ref -> (record_kinds, the row picked, its cost)
        self.donor_pack, self.newid, self.defn, self.log = donor_pack, newid, d, log
        self.tag_states = tag_states
        self.stats, self.dropped = collections.Counter(), collections.Counter()
        self.T = {t: [dict(r) for r in rows] for t, rows in donor.tables.items()}
        self.strings = bytearray(donor.raw[motbin.BASE:motbin.BASE + donor.table_info['reactions'][0]])
        while self.strings and self.strings[-1] == 0:
            self.strings.pop()
        self.strings.append(0)
        self.str_off = {}
        self.dn = {donor.move_name(i): i for i in range(len(donor.tables['moves']))}
        self.dn_first = {}
        for i in range(len(donor.tables['moves'])):
            self.dn_first.setdefault(donor.move_name(i), i)
        o0 = motion.pack_items(donor_pack)[0][0] if donor_pack is not None else None
        self.pack0_count = len(motion.mota_offsets(donor_pack, o0)[1]) if donor_pack is not None else 0
        self.anim_keys, self.anim_id = [], {}
        self.prefix = d.MOVESET.get('prefix', d.CODE[:1].upper() + d.CODE[1:2].lower())
        own = [Ref(False, i) for i in range(len(fighter.own.moves))]
        self.kn = {self.name_of(r): r for r in own}
        self.labels = {}
        for gid, role in ROLES.items():
            t = fighter.target(gid)
            if t is not None:
                self.labels.setdefault(t, role)
        h2_names = {h2.move_name(i) for i in range(len(h2.tables['moves']))}
        self.ttt2_only_generic = {n for n in self.dn if n in h2_names}
        self.cache, self.newidx, self.queue = {}, {}, []
        self.alloc_ok, self.linking = 0, 0
        self.donor_states = None
        self.win_tones, self.unsaid, self.intro_voices, self.posed, self.posed_hands = {}, set(), {}, set(), {}
        self.shown = []
        self.req_index = self._index_lists(self.T['requirements'], lambda r: r['condition'] == TT_END,
                                           lambda r: (r['condition'], r['param']))
        self.seq_index = {}
        for i, s in enumerate(self.T['input_sequences']):
            key = (s['window'], tuple((x['direction'], x['button'])
                                      for x in self.T['inputs'][s['inputs']:s['inputs'] + s['amount']]))
            self.seq_index.setdefault(key, i)
        self.extra_index = {}
        for j, e in enumerate(self.T['cancel_extras']):
            self.extra_index.setdefault(e['value'], j)
        self.extra_default = {}
        by_kind = collections.defaultdict(collections.Counter)
        for table in ('cancels', 'group_cancels'):
            for r in self.T[table]:
                if r['extradata'] is not None:
                    by_kind[row_kind(r['direction'], r['button'])][r['extradata']] += 1
        for kind, c in by_kind.items():
            self.extra_default[kind] = max(sorted(c), key=lambda v: c[v])
        self._templates()
        self.counterpart, self.victims, self.connects = {}, {}, {}
        self.face = None                    # face3.Timelines: his face's rows on his moves (None: none)
        self.look_voice = False             # the moveset of his 3DS look's voice (look3ds.voiced): its own shouts too
        self.voice_clips = None             # his Tekken 3 voice (voice3.Clips): cut voices (one_voice) in its look
        self.voice_cuts = {}                # one_voice's cut copies {(type, k, frames): i} (voice3.Cut)
        self.reactions_used = collections.Counter()

    # --- names --------------------------------------------------------------------------------------------------
    def name_of(self, ref):
        return '%s_%s%03d' % (self.prefix, 'c' if ref.common else 'm', ref.index)

    def name(self, ref):
        return self.name_of(ref)

    def ttt2_name(self, ref):
        return self.name_of(ref)

    def state_label(self, ref):
        return self.labels.get(ref, self.name_of(ref))

    def is_state(self, ref):
        """A movement state of a role (ROLES) that TTT2 lets a fighter tag out of (tag_states; all without)."""
        if ref not in self.labels:
            return False
        return self.tag_states is None or self.tag_states(self.labels[ref])

    def answered_by(self, cl):
        """A test whether a donor row's input is one his converted list cl (its groups too) already answers: the same
        buttons with its directions among his rows of those buttons (convert/moveset.py's own-input rule); a row
        without a button: a direction his direction-only rows cover; a dash or sequence: the same one. His jumps,
        walks and crouch so keep his own rows in front of the donor's."""
        presses, moves, specials = collections.defaultdict(int), 0, set()
        for x in cl:
            rows = [x]
            if x['direction'] == GROUP:
                rows = tagsystem.chain(self.T['group_cancels'], x['move_id'],
                                       lambda g: g['direction'] == GROUP_END)
            for y in rows:
                dr, bt = y['direction'], y['button']
                if dr in (LIST_END, GROUP, GROUP_END):
                    continue
                if dr >= 0x8000:
                    specials.add((dr, bt))
                elif bt:
                    presses[bt] |= (dr & DIRECTIONS) or DIRECTIONS
                elif dr:
                    moves |= dr & DIRECTIONS

        def answered(y):
            dr, bt = y['direction'], y['button']
            if dr in (LIST_END, GROUP, GROUP_END):
                return False
            if dr >= 0x8000:
                return (dr, bt) in specials
            if bt:
                return (dr & DIRECTIONS or DIRECTIONS) & ~presses.get(bt, 0) == 0
            return bool(dr) and dr & DIRECTIONS & ~moves == 0
        return answered

    def summon_rows(self, t7, move=None):
        return []

    # --- tables -------------------------------------------------------------------------------------------------
    @staticmethod
    def _index_lists(table, is_end, key):
        """{(entries...): start} of the END-terminated lists of a table."""
        out, start, cur = {}, 0, []
        for i, r in enumerate(table):
            if is_end(r):
                out.setdefault(tuple(cur), start)
                start, cur = i + 1, []
            else:
                cur.append(key(r))
        return out

    def requirements(self, rows):
        """The index of the TTT2 requirement list of rows [(condition, param)] (the donor's when it has it)."""
        key = tuple(rows)
        if key not in self.req_index:
            self.req_index[key] = len(self.T['requirements'])
            self.T['requirements'] += [dict(condition=c, param=p) for c, p in rows]
            self.T['requirements'].append(dict(condition=TT_END, param=0))
        return self.req_index[key]

    def is_capture(self, v):
        return self.capture is not None and v & CAPTURE_BITS == self.capture & CAPTURE_BITS

    def extradata(self, kind, flags=None, capture=False, keep=False):
        """The cancel_extras index for a converted row: the donor's capture for a throw connect (capture), else the
        learnt value of its Tekken 3 kind and flags (never the capture's family), else the donor's most common of
        its kind; without the frame count kept (KEEP_FRAME) unless the row goes on in the timeline (keep)."""
        if capture and self.capture is not None:
            v = self.capture
            self.stats['cancel extradata: throw connects given the donor\'s capture'] += 1
        else:
            v = self.L.extra(kind, flags, self.is_capture) if flags is not None else None
        if v is None:
            j = self.extra_default.get(kind, self.extra_default.get('auto'))
            if j is None:
                return None
            v = self.T['cancel_extras'][j]['value']
            self.stats['cancel extradata: the donor\'s of the kind'] += 1
        return self.extradata_value(v, flags, keep, capture)

    def extradata_value(self, v, flags=None, keep=False, capture=False):
        """The cancel_extras index of value v for a converted row with Tekken 3 flags: without the frame count kept
        (KEEP_FRAME) unless the row goes on in the timeline (keep), the half turn as the flags have it."""
        if v & KEEP_FRAME and not capture and not keep:
            v &= ~KEEP_FRAME
            self.stats['cancel extradata: frame count not kept (the next move plays another clip)'] += 1
        if flags is not None and not capture and bool(v & TURN_ROW) != bool(flags & moves3.ROW_TURN):
            v ^= TURN_ROW
            self.stats['cancel extradata: half turn set as Tekken 3\'s row has it' if v & TURN_ROW else
                       'cancel extradata: half turn taken off (Tekken 3\'s row has none)'] += 1
        if v not in self.extra_index:
            self.extra_index[v] = self.add('cancel_extras', {'value': v})
        return self.extra_index[v]

    def _templates(self):
        """The donor's moves the converted ones take their unknown fields from, and its throw shape."""
        d, T = self.d, self.T
        self.still = d.resolve_alias(STANDING)
        attacks = collections.Counter((m['bitfield'], m['m_56'], m['m_a8'], m['distance'])
                                      for m in d.tables['moves'] if m['hitlevel'])
        top = max(sorted(attacks), key=lambda v: attacks[v]) if attacks else None
        self.attack = next((i for i, m in enumerate(d.tables['moves'])
                            if (m['bitfield'], m['m_56'], m['m_a8'], m['distance']) == top), self.still)
        # the throw: the one the stance enters with a plain 1+3 (its connects carry the throw camera; a tag throw
        # earlier in the table has every side as well, but its front connect has no camera and no damage), else the
        # first move whose list has a row into a connect (THROW_LEVEL) for every side
        self.throw, self.sides = None, {}
        for i in self._plain_throws() + list(range(len(d.tables['moves']))):
            sides = {}
            for r in M.cancels(d, d.tables['moves'][i]['cancel']):
                if r['direction'] >= 0x8000 or r['move_id'] >= len(d.tables['moves']):
                    continue
                t = d.tables['moves'][r['move_id']]
                cs = [c for c, _ in M.reqs(d, r['req'])]
                if t['hitlevel'] & 0xFFFF == THROW_LEVEL and len(cs) == 1 and cs[0] in THROW_SIDES:
                    sides.setdefault(cs[0], r['move_id'])
            if len(sides) == len(THROW_SIDES):
                self.throw, self.sides = i, sides
                break
        # the capture: the most common extradata of the donor's rows that need a throw connected (CAPTURE_BITS)
        caps = collections.Counter()
        for mv in d.tables['moves']:
            for r in M.cancels(d, mv['cancel']):
                if r['direction'] < 0x8000 and r['extradata'] is not None and \
                        any(c in THROW_STATES for c, _ in M.reqs(d, r['req'])):
                    caps[d.tables['cancel_extras'][r['extradata']]['value']] += 1
        self.capture = max(sorted(caps), key=lambda v: caps[v]) if caps else None
        # the jump starts: the extradata of the donor stance's rows (groups expanded) into its jumps (moves that leave
        # the ground with no active frame) by input (direction, button), the most common of each: they turn the
        # fighter to the opponent as he jumps
        jumps = collections.defaultdict(collections.Counter)
        for x in self._stance_rows():
            t = d.resolve_alias(x['move_id'])
            if t is not None and t < len(d.tables['moves']) and x['extradata'] is not None:
                m = d.tables['moves'][t]
                if m['airborne_start'] and not m['first_active']:
                    jumps[(x['direction'], x['button'])][d.tables['cancel_extras'][x['extradata']]['value']] += 1
        self.jump_extra = {k: max(sorted(c), key=lambda v: c[v]) for k, c in jumps.items()}

    def _stance_rows(self, depth=3):
        """The donor stance's rows, its groups' rows in their place (groups in groups to `depth`)."""
        d = self.d

        def rows(ci, table, end, left):
            for x in M.cancels(d, ci, table, end):
                if x['direction'] == GROUP:
                    if left:
                        yield from rows(x['move_id'], 'group_cancels', GROUP_END, left - 1)
                elif x['direction'] < 0x8000:
                    yield x
        return list(rows(d.tables['moves'][self.still]['cancel'], 'cancels', LIST_END, depth))

    def _plain_throws(self):
        """The donor's moves its stance enters with 1+3 alone (no direction, no condition), its own rows and its
        groups' rows in list order."""
        d, out = self.d, []
        for c in M.cancels(d, d.tables['moves'][self.still]['cancel']):
            rows = M.cancels(d, c['move_id'], 'group_cancels', GROUP_END) if c['direction'] == GROUP else [c]
            for x in rows:
                if x['direction'] == 0 and x['button'] == PLAIN_THROW and \
                        all(k == 0 for k, _ in M.reqs(d, x['req'])):
                    t = d.resolve_alias(x['move_id'])
                    if t < len(d.tables['moves']) and t not in out:
                        out.append(t)
        return out

    # --- animations ---------------------------------------------------------------------------------------------
    def _anim(self, key):
        if key not in self.anim_id:
            self.anim_id[key] = ANIM_PACK | (self.pack0_count + len(self.anim_keys))
            self.anim_keys.append(key)
        return self.anim_id[key]

    def move_anim(self, ref):
        """The TTT2 animation id of a move of his: his clip (anim3.AnimRef key), with the travel Tekken 3 gives the
        move in code when it has one (motion3.velocity_key: the moves sharing an animation can travel differently,
        the jumps forward / up / back), handed off in a turned facing when Tekken 3 turns him as the move ends
        (motion3.handoff_key, handoff_next)."""
        from . import motion3
        key = motion3.velocity_key(self.f.anim_ref(ref).key, motion3.velocity_of(self.f.move(ref)))
        nxt = self.handoff_next(ref)
        if nxt is not None:
            key = motion3.handoff_key(key, *nxt)
            self.stats['clips handed off in a turned facing (Tekken 3 turns him as the move ends)'] += 1
        return self._anim(key)

    def handoff_next(self, ref):
        """(the next clip's key, the frame the move leaves its clip on, or None: its end, the turn, half) of a move of
        his that Tekken 3 turns as it ends (motion3.end_turn; half: its END record has moves3.ROW_TURN, which the
        converted END row does too: TURN_ROW, the turn-around get-ups and rolls) and whose transition plays another
        clip of his; None for any other (no turn, the same clip, a victim move: TTT2's down move follows it)."""
        from . import motion3
        x = self.f.move(ref)
        end = self.f.end_row(ref)
        turn = motion3.end_turn_value(x)
        half = bool(end.cmd == X.END and end.flags & moves3.ROW_TURN)
        if not turn and not half or ref in self.victims:
            return None
        t = self.f.target(x.transition)
        try:
            mine, nxt = self.f.anim_ref(ref), self.f.anim_ref(t) if t is not None else None
            frames = self.f.animations[mine].frames
        except (KeyError, IndexError, ValueError, AttributeError):
            return None
        if nxt is None or nxt.key == mine.key:
            return None
        return nxt.key, end.win_start if 0 < end.win_start < frames else None, turn, half

    def hold(self, ref, frames):
        """A pose part holding the last frame of his move's clip for `frames` frames."""
        return self._anim(('hold', self.f.anim_ref(ref).key, frames))

    def anim_refs(self):
        """{TTT2 animation id: key} of the clips he adds."""
        return {v: k for k, v in self.anim_id.items()}

    # --- moves --------------------------------------------------------------------------------------------------
    def is_attack(self, ref):
        x = self.f.move(ref)
        return x.hit_type not in (0, moves3.NO_HIT) and x.first_active > 0

    def victim_of(self, ref):
        """The victim move of a throw connect (its reaction names an id window whose first id is a move of his),
        or None."""
        x = self.f.move(ref)
        if x.hit_type != moves3.NO_HIT or x.reaction < 0x1000:
            return None
        record = X.reaction(self.f.exe, x.reaction)
        t = self.f.target(record[0])
        return t if t is not None and not t.common else None

    def hitbox(self, ref):
        parts = self.f.hit_parts(ref) or (0, 0, 0, 0)
        out = []
        for p in parts:
            v = hit_location(p)
            if v is None:
                self.dropped['hit part %d (no TTT2 point)' % p] += 1
                v = 0
            out.append(v)
        if parts[0] in POINT_FROM and len(out) > 1 and not out[1]:
            out[1] = POINT_FROM[parts[0]]
            self.stats['hits from a body bone out to a point (POINT_FROM)'] += 1
        return bytes(out[:4] + [0] * (4 - len(out)))

    def conv_move(self, ref):
        x = self.f.move(ref)
        attack = self.is_attack(ref)
        tpl = self.d.tables['moves'][self.attack if attack else self.still]
        air = (x.airborne_start, x.airborne_end, x.ground_fall) if self.L.airborne_kept() else \
            (tpl['airborne_start'], tpl['airborne_end'], tpl['ground_fall'])
        name = self.string(self.name_of(ref))
        return dict(name=name, anim_name=name, anim=self.move_anim(ref), vuln=self.L.vuln(x.state),
                    hitlevel=self.L.hitlevel(x) if attack else 0, cancel=None, cancel2=0, c2_int=0, cancel3=0,
                    c3_int=0, cancel4=0, c4_int=0, transition=STANDING, m_56=tpl['m_56'], move_id_hi=0,
                    move_id_lo=0, hit_condition=self.d.tables['moves'][self.still]['hit_condition'], anim_len=0,
                    airborne_start=air[0], airborne_end=air[1], ground_fall=air[2], voiceclip=None, extraprops=None,
                    begin_props=None, end_props=None, bitfield=tpl['bitfield'], hitbox=self.hitbox(ref),
                    first_active=x.first_active, last_active=x.last_active, m_a8=self.f.push_mode(ref),
                    distance=tpl['distance'])

    def target(self, gid, input_target=False, reaction=False):
        """A global id (his map) -> the new moveset's move id (his stance and crouch: their alias slots), or None.
        A common-file move is converted when first reached (while linking)."""
        ref = self.f.target(gid)
        if ref is None:
            return None
        return self.ref_target(ref)

    def ref_target(self, ref):
        if ref == self.stance:
            return STANDING
        if ref == self.crouch:
            return CROUCHING
        if ref in self.newidx:
            return self.newidx[ref]
        if not (self.alloc_ok or self.linking):
            return None
        idx = len(self.T['moves'])
        self.newidx[ref] = idx
        self.kn[self.name_of(ref)] = ref
        self.T['moves'].append(self.conv_move(ref))
        self.queue.append(ref)
        self.stats['common-file moves converted (his rows go on to them)'] += 1
        return idx

    # --- lists --------------------------------------------------------------------------------------------------
    def conv_row(self, r, source=None, group=None):
        """A Tekken 3 cancel record (not END, not a group call) -> a TTT2 row, or None (dropped, counted); source: the
        move whose own list has it (None: a group's row, group its program group)."""
        rows = requirement_rows(r.req, r.param)
        if rows is None:
            self.dropped['row: requirement %d (%s)' % (r.req, moves3.REQUIREMENTS.get(r.req, '?'))] += 1
            return None
        kind = t3_kind(r)
        if r.cmd == X.DASH:
            dr, bt = DASH_FORWARD, 0
        elif r.cmd == X.BACK_DASH:
            dr, bt = DASH_BACK, 0
        elif r.cmd >= X.END:
            s = self.conv_seq(r.cmd)
            if s is None:
                self.dropped['row: input sequence %#x (none in the program)' % r.cmd] += 1
                return None
            dr, bt = SEQ0 + s, 0
        else:
            dr, bt = directions(r.cmd), buttons(r.cmd)
        t = self.target(r.move, input_target=True)
        if t is None:
            self.dropped['row: target %d (not in his map)' % r.move] += 1
            return None
        self.stats['rows converted'] += 1
        capture = r.req in THROW_CONNECTS and self.f.target(r.move) in self.connects
        if r.req in THROW_CONNECTS and not capture:
            self.stats['throw-connect rows into a move with no victim: no capture'] += 1
        flags = r.flags
        if self.f.faces_opponent(r, source, group):
            flags = flags & ~moves3.ROW_MODE | moves3.AIM_MODE
            self.stats['rows from a move that keeps facing the opponent into an attack: turned to him'] += 1
        keep = self.same_clip(source, r.move) or self.f.keeps_timeline(r)
        jump = (getattr(self, 'jump_extra', None) or {}).get((dr, bt))
        if jump is not None and not capture and self.f.jumps_aimed(r):
            extradata = self.extradata_value(jump, flags, keep)
            self.stats['rows into a jump that turns him to the opponent: the donor stance\'s jump value'] += 1
        else:
            extradata = self.extradata(kind, flags, capture, keep=keep)
        return dict(direction=dr, button=bt, req=self.requirements(rows),
                    extradata=extradata,
                    win_start=r.win_start, win_end=window(r.win_end),
                    start_frame=r.win_start if r.start == moves3.NO_START else r.start, move_id=t, option=0)

    def same_clip(self, source, gid):
        """Whether the move global id gid names plays the clip of his move `source` (a Ref; None: unknown): its
        frame count goes on (a roll into its follow-ups, a jump's three hits; a jump's kick or the stance's jump play
        their own clip from frame 1)."""
        t = self.f.target(gid) if source is not None else None
        if t is None:
            return False
        try:
            return self.f.anim_ref(source).key == self.f.anim_ref(t).key
        except (KeyError, IndexError, ValueError, AttributeError):
            return False

    def conv_seq(self, cmd):
        key = ('seq', cmd)
        if key not in self.cache:
            s = sequence(self.f, cmd)
            idx = None
            if s is not None and s.steps:
                rows = tuple(sequence_inputs(s))
                k2 = (min(max(s.frames, 0), 255), rows)
                if k2 not in self.seq_index:
                    start = len(self.T['inputs'])
                    self.T['inputs'] += [dict(direction=dr, button=bt) for dr, bt in rows]
                    self.seq_index[k2] = self.add('input_sequences', dict(s_00=0, window=k2[0], amount=len(rows),
                                                                          inputs=start))
                    self.stats['input sequences added'] += 1
                idx = self.seq_index[k2]
            self.cache[key] = idx
        return self.cache[key]

    def conv_group(self, k):
        """The group_cancels index of the program's group k as he plays it (rows for others left out), or None
        (none left)."""
        key = ('group', k)
        if key in self.cache:
            return self.cache[key]
        self.cache[key] = None
        out = []
        for g in self.f.group(k):
            if g.cmd in (X.END, X.GROUP_CALL, X.GROUP_RETURN):
                continue
            who = self.f.who(g)
            if not who:
                self.dropped['row: for other fighters' if who is False else 'row: names the opponent'] += 1
                continue
            row = self.conv_row(g, group=k)
            if row is not None:
                out.append(row)
        if out:
            out.append(dict(direction=GROUP_END, button=0, req=self.requirements([(0, 0)]),
                            extradata=self.extradata('group'), win_start=0, win_end=0, start_frame=0, move_id=0,
                            option=0))
            self.cache[key] = len(self.T['group_cancels'])
            self.T['group_cancels'] += out
        return self.cache[key]

    def conv_list(self, ref):
        """His move's cancel list -> TTT2 rows (the LIST_END row last)."""
        out, end = [], None
        for r in self.f.file(ref).cancels(self.f.move(ref).cancel):
            if r.cmd == X.END:
                end = r
                break
            who = self.f.who(r)
            if not who:
                self.dropped['row: for other fighters' if who is False else 'row: names the opponent'] += 1
                continue
            if r.cmd == X.GROUP_CALL:
                g = self.conv_group(r.move)
                rows = requirement_rows(r.req, r.param)
                if g is None or rows is None:
                    self.dropped['group call: nothing of it for him' if g is None else
                                 'group call: requirement %d' % r.req] += 1
                    continue
                out.append(dict(direction=GROUP, button=0, req=self.requirements(rows),
                                extradata=self.extradata('group'), win_start=0, win_end=0, start_frame=0, move_id=g,
                                option=0))
                continue
            if r.cmd == X.GROUP_RETURN:
                self.dropped['row: group return in a list'] += 1
                continue
            row = self.conv_row(r, ref)
            if row is not None:
                out.append(row)
        out.append(self.end_row(ref, end))
        return out

    def end_row(self, ref, end):
        """The LIST_END row: his END's window and next move (a victim: the donor victim's next move)."""
        t = None
        if ref in self.victims:
            t = self.victim_next(ref)
        elif end is not None:
            t = self.target(end.move, input_target=True)
        if t is None:
            self.stats['END -> the standing alias 0x8001'] += 1
            t = STANDING
        if end is None:
            return dict(direction=LIST_END, button=0, req=self.requirements([(0, 0)]), extradata=self.extradata('end'),
                        win_start=0, win_end=0, start_frame=0, move_id=t, option=0)
        flags = end.flags
        hand = self.handoff_next(ref) if ref is not None else None
        if hand is not None and hand[3]:
            flags &= ~moves3.ROW_TURN                  # the clip turns him (motion3 half hand-off), not the row
            self.stats['END rows turned by the clip instead of the row'] += 1
        return dict(direction=LIST_END, button=0, req=self.requirements([(0, 0)]),
                    extradata=self.extradata('end', flags), win_start=end.win_start, win_end=window(end.win_end),
                    start_frame=end.win_start if end.start == moves3.NO_START else end.start, move_id=t, option=0)

    # --- hits ---------------------------------------------------------------------------------------------------
    def _donor_reactions(self):
        """{reaction row: uses} of the donor's attacks (the unconditional hit of each; not throws), the rows
        reaction() picks from. A row a throw attempt plays (the donor's placeholder: no hit reaction of its own) is
        left out."""
        if not hasattr(self, '_dr'):
            d = self.d
            self._dr = collections.Counter()
            self._dr_level = collections.defaultdict(collections.Counter)
            throws = set()
            for mv in d.tables['moves']:
                if mv['hitlevel'] and mv['hit_condition'] is not None and (
                        mv['hitlevel'] & 0xFFFF == THROW_LEVEL or mv['hitlevel'] >> 16 & THROW_FLAG):
                    throws.update(h[2] for h in M.hitconds(d, mv['hit_condition']))
            for mv in d.tables['moves']:
                if mv['hitlevel'] and mv['hitlevel'] & 0xFFFF != THROW_LEVEL and mv['hit_condition'] is not None:
                    rr = last_reaction(d, mv)
                    if rr is not None and rr not in throws:
                        self._dr[rr] += 1
                        self._dr_level[mv['hitlevel'] & 0xFFFF][rr] += 1
            self._dr_names = {rr: reaction_names(d, d.tables['reactions'][rr]) for rr in self._dr}
        return self._dr

    def reaction(self, ref, hitlevel):
        """The donor reaction row an attack of his plays: of the donor's rows (_donor_reactions), the one whose moves
        do what his record's victim moves do (row_cost: their ends and air frames, field by field), ties broken by
        the learnt votes of his record (summed over the fields), then by the donor's use. Without a record: the
        learnt votes of its class, else the donor's most used one of the hit level."""
        x = self.f.move(ref)
        used = self._donor_reactions()
        record = self.f.reaction(ref) if x.reaction and x.reaction < 0x1000 else None
        kind, votes = self.L.reaction_votes(record, x.hit_type, x.damage) if record else (None, None)
        if votes is None:
            votes = self.L.reactions.get(('class', x.hit_type, min(x.damage // DAMAGE_BAND, 5)))
            kind = 'class' if votes is not None else None

        def vote(rr):
            if votes is None:
                return 0
            return sum(votes[f].get(n, 0) for f, n in self._dr_names[rr].items() if f in votes)
        if record is not None:
            kinds = record_kinds(self.ref_victim, self.f, record)
            cost = {rr: round(row_cost(kinds, self.d, self.d.tables['reactions'][rr]), 6) for rr in used}
            best = min(sorted(used), key=lambda rr: (cost[rr], -vote(rr), -used[rr]))
            other = self._pool_reaction(kinds, votes)
            if other is not None and other[0] < cost[best] - POOL_MARGIN:
                c, m, rr = other
                new = self._borrow_reaction(m, rr)
                self.reaction_choice[ref] = (kinds, new, c)
                self.stats['reactions by the victim moves\' kinds (record): another TTT2 fighter\'s row'] += 1
                return new
            self.reaction_choice[ref] = (kinds, best, cost[best])
            self.stats['reactions by the victim moves\' kinds (record)'] += 1
            return best
        if votes is not None:
            best = max(sorted(used), key=lambda rr: (vote(rr), used[rr]))
            self.stats['reactions by the learnt votes (%s)' % kind] += 1
            return best
        level = self._dr_level.get(hitlevel & 0xFFFF) or used
        self.stats['reactions: the donor\'s most used of the level'] += 1
        return max(sorted(level), key=lambda v: level[v])

    def _pool_reactions(self):
        """{kind signature: [(moveset, reaction row)]}: the rows of the pool's attacks (the unconditional hit of each;
        not a row a throw plays) whose moves all are the donor's by name (alias slots as they are)."""
        if self._pool is None:
            self._pool = collections.OrderedDict()
            for m in self.pool:
                throws, seen = set(), set()
                for mv in m.tables['moves']:
                    if mv['hitlevel'] and mv['hit_condition'] is not None and (
                            mv['hitlevel'] & 0xFFFF == THROW_LEVEL or mv['hitlevel'] >> 16 & THROW_FLAG):
                        throws.update(h[2] for h in M.hitconds(m, mv['hit_condition']))
                for mv in m.tables['moves']:
                    if not mv['hitlevel'] or mv['hitlevel'] & 0xFFFF == THROW_LEVEL or mv['hit_condition'] is None:
                        continue
                    rr = last_reaction(m, mv)
                    if rr is None or rr in throws or rr in seen:
                        continue
                    seen.add(rr)
                    row = m.tables['reactions'][rr]
                    if not all(row[f] >= 0x8000 or (row[f] < len(m.tables['moves']) and
                                                    m.move_name(row[f]) in self.dn_first)
                               for f in REACTION_MOVE_FIELDS):
                        continue
                    sig = tuple(ttt2_reaction_kind(m, row[f2]) for _, f2, _ in KIND_FIELDS)
                    self._pool.setdefault(sig, []).append((m, rr))
        return self._pool

    def _pool_reaction(self, kinds, votes):
        """(cost, moveset, row) of the pool's row that fits record_kinds' list best (of equal ones, the learnt votes'
        favourite), or None (no pool)."""
        pool = self._pool_reactions()
        if not pool:
            return None

        def cost(sig):
            return round(sum(w * kind_cost(k, s) for (f2, w, k), s in zip(kinds, sig)), 6)
        sig = min(pool, key=cost)

        def vote(c):
            m, rr = c
            if votes is None:
                return 0
            return sum(votes[f].get(n, 0) for f, n in reaction_names(m, m.tables['reactions'][rr]).items()
                       if f in votes)
        m, rr = max(pool[sig], key=vote)
        return cost(sig), m, rr

    def _borrow_reaction(self, m, rr):
        """A copy of moveset m's reaction row rr in the new moveset: its moves the donor's of the same names (alias
        slots as they are), its pushbacks (and their extras) copied."""
        key = ('borrowed reaction', id(m), rr)
        if key in self.cache:
            return self.cache[key]
        r = m.tables['reactions'][rr]
        row = {}
        for nm, _, _, link in LAYOUT['reactions'][1]:
            v = r[nm]
            if link == 'pushbacks':
                if v is not None:
                    p = m.tables['pushbacks'][v]
                    ex = None
                    if p['extradata'] is not None:
                        ex = len(self.T['pushback_extras'])
                        self.T['pushback_extras'] += [dict(m.tables['pushback_extras'][p['extradata'] + q])
                                                      for q in range(p['loops'])]
                    v = self.add('pushbacks', dict(duration=p['duration'], displacement=p['displacement'],
                                                   loops=p['loops'], extradata=ex))
            elif link == 'move' and v < 0x8000:
                v = self.dn_first[m.move_name(v)]
            row[nm] = v
        self.cache[key] = self.add('reactions', row)
        return self.cache[key]

    def pushed(self, ref, rr):
        """Reaction row rr, or a copy of it whose pushbacks and their angles are Tekken 3's for his move (PUSHES:
        the curves of his reaction record, moves3.Fighter.pushback; TTT2's pushbacks have the same form, and TTT2's
        own rows of the paired moves mostly carry the same curves and angles). The donor rows pushed every hit of
        his by their own distance, so a string whose Tekken 3 hits push nothing drove the victim out of reach of
        its last hit."""
        record = self.f.reaction(ref) if self.f.move(ref).reaction and self.f.move(ref).reaction < 0x1000 else None
        if record is None:
            return rr
        rec = dict(zip(X.REACTION_FIELDS, record))
        new = dict(self.T['reactions'][rr])
        for fld, curve, dfld, angle in PUSHES:
            new[fld] = self.pushback(self.f.pushback(rec[curve] & 0xFFFF))
            if dfld is not None:
                new[dfld] = rec[angle] & 0xFFFF
        if new == self.T['reactions'][rr]:
            return rr
        key = ('pushed reaction', tuple(sorted(new.items())))
        if key not in self.cache:
            self.cache[key] = self.add('reactions', new)
        self.stats['reactions given Tekken 3\'s pushbacks'] += 1
        return self.cache[key]

    def pushback(self, curve):
        """The pushbacks index of a Tekken 3 curve (frames, distance a frame, steps)."""
        key = ('pushback', curve)
        if key not in self.cache:
            frames, per, steps = curve
            start = len(self.T['pushback_extras'])
            self.T['pushback_extras'] += [dict(value=v & 0xFFFF) for v in steps]
            self.cache[key] = self.add('pushbacks', dict(duration=frames, displacement=per & 0xFFFF,
                                                         loops=len(steps), extradata=start))
        return self.cache[key]

    def hit_conditions(self, ref, row):
        """His move's TTT2 hit conditions (one entry, always), or the template's for a move that hits nothing."""
        x = self.f.move(ref)
        always = self.requirements([])
        if ref in self.connects:
            tpl = self.d.tables['moves'][self.connects[ref]]
            victim = self.victim_of(ref)
            rr = last_reaction(self.d, tpl)
            if rr is None or victim is None:
                self.dropped['throw connect without a victim move'] += 1
                return row['hit_condition']
            old = self.d.tables['reactions'][rr]
            tv = self.d.resolve_alias(old['default'])
            new = dict(old)
            for fld in REACTION_MOVE_FIELDS:
                if self.d.resolve_alias(old[fld]) == tv:
                    new[fld] = self.ref_target(victim)
            react = self.add('reactions', new)
            self.stats['throw connects (the donor\'s reaction naming his victim)'] += 1
        elif x.throw_attempt:
            rr = last_reaction(self.d, self.d.tables['moves'][self.throw]) if self.throw is not None else None
            react = rr if rr is not None else self.reaction(ref, row['hitlevel'])
            self.stats['throw attempts'] += 1
        elif self.is_attack(ref):
            react = self.pushed(ref, self.reaction(ref, row['hitlevel']))
            self.reactions_used[react] += 1
        else:
            return row['hit_condition']
        start = len(self.T['hit_conditions'])
        self.T['hit_conditions'].append(dict(req=always, damage=x.damage, reactions=react))
        return start

    def props(self, ref, row):
        """His move's extra properties: his voice (VOICE_TYPES), what the throw sequences it starts have him say
        (sequence_voices: his shouts and cries in his throws, his roar in f,f+1+2, ...: not on the moves the opponent
        plays, victim_side), the 3DS look's own shouts (look_voice_rows), a throw's rows of the donor's template (an
        attempt's but its hand shapes; a connect's camera and damage, the damage at his own frame), his face's
        (self.face, after the others)."""
        out = []
        for v, entry in self.f.voices(ref):
            t = VOICE_TYPES.get(v >> 12)
            if t is None or entry is None:
                self.dropped['voice of type %d' % (v >> 12)] += 1
                continue
            out.append(dict(frame=START if getattr(self, 'look_voice', False) else LIST_VOICE_FRAME,
                            id=VOICE_PROP, value=t << 24 | (v & 0xFFF)))
            self.stats['voice rows'] += 1
        if ref not in self.victim_side():
            out += self.sequence_voice_rows(ref)
        elif self.f.sequence_voices(ref):
            self.stats['throw victims\' moves whose throw sequence voices are left out (the opponent plays them)'] += 1
        out += self.look_voice_rows(ref)
        out = self.one_voice(out)
        tpl = None
        if ref in self.connects:
            tpl = self.d.tables['moves'][self.connects[ref]]
            keep = (THROW_CAMERA, DAMAGE_DEAL)
        elif self.f.move(ref).throw_attempt and self.throw is not None:
            tpl = self.d.tables['moves'][self.throw]
            keep = None
        if tpl is not None and tpl['extraprops'] is not None:
            tend = max([r['win_start'] for r in M.cancels(self.d, tpl['cancel']) if r['direction'] == LIST_END] + [0])
            end = self.f.end_row(ref).win_start
            dealt = [f for f, t, _ in self.f.props(ref) if t == moves3.DAMAGE_PROP and f]
            for f, i, v in M.xps(self.d, tpl['extraprops']):
                if i in HAND_PROPS or i in SOUND_PROPS or (keep is not None and i not in keep):
                    continue
                if i == DAMAGE_DEAL:
                    f = dealt[0] if dealt else max(1, end - (tend - f)) if end and tend else f
                    self.stats['throw damage at his frame' if dealt else 'throw damage before his end as the '
                               'donor\'s'] += 1
                out.append(dict(frame=f, id=i, value=v))
        if ref in self.connects and not any(r['id'] == DAMAGE_DEAL for r in out):
            # a template that deals its damage elsewhere (the donor's plain throw: on the victim's move): his
            # connect deals its own hit-condition damage (value 0) at his frame (Tekken 3's damage row), else at
            # his end
            dealt = [f for f, t, _ in self.f.props(ref) if t == moves3.DAMAGE_PROP and f]
            end = self.f.end_row(ref).win_start
            out.append(dict(frame=dealt[0] if dealt else max(1, end), id=DAMAGE_DEAL, value=0))
            self.stats['throw damage at his frame (added)' if dealt else 'throw damage at his end (added)'] += 1
        if self.face is not None:          # (before a template's end row: none after it is read)
            at = next((k for k, r in enumerate(out) if not r['frame'] and not r['id']), len(out))
            for f, i, v in self.face_rows(ref, out):
                out.insert(at, dict(frame=f, id=i, value=v))
                at += 1
                self.stats['face rows (Tekken 3\'s head shapes)'] += 1
        if not out:
            return None
        out.append(dict(frame=0, id=0, value=0))
        start = len(self.T['extra_move_properties'])
        self.T['extra_move_properties'] += out
        return start

    def voice_value(self, v):
        """TTT2's voice value (convert/voice.py) of his Tekken 3 sound value v of a voice type, or None: his shout n
        is TTT2's shout n (as a move's, VOICE_TYPES); his damage voice n (the n-th of the voice table's type-3 list)
        is TTT2's damage voice that plays that clip: voice.voice_values gives TTT2's damage voice k his k-th damage
        clip from the end (his own bank's entries of the list, voice3.kinds_of), so n -> count - 1 - n (with the
        donor's damage voices at least as many as his: Alex's 4 to his 4)."""
        t, n = v >> 12, v & 0xFFF
        if t in VOICE_TYPES:
            return VOICE_TYPES[t] << 24 | n
        if t != DAMAGE_VOICE:
            return None
        entries = self.voice_lists().get(t, [])
        own = [k for k, e in enumerate(entries) if e & OWN_BANK == OWN_BANK]
        if n not in own:
            return None
        return MS_DAMAGE_VOICE << 24 | (len(own) - 1 - own.index(n))

    def sequence_voice_rows(self, ref):
        """The voice rows of what the throw sequences his move starts have him say (moves3 sequence_voices: his
        throws' connects shout and cry this way, their sound lists say nothing; so do some other moves of his: the
        f,f+1+2 roll's roar, b+4, ...), at the sequence's frames (the move's own: the sequence counts from the frame
        its list is read on, the move's first); an entry past the voice list (the program says nothing then) or past
        the move's clip (the sequence would go on in the next move: not here) is left out (counted)."""
        rows = []
        try:
            frames = self.f.animations[self.f.anim_ref(ref)].frames
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            frames = None
        for f, v, entry in self.f.sequence_voices(ref):
            value = self.voice_value(v) if entry is not None else None
            if value is None:
                self.dropped['throw sequence voice past his voice list (silent in Tekken 3)'] += 1
                continue
            if frames is not None and f > frames:
                self.dropped['throw sequence voice after the move\'s clip'] += 1
                continue
            rows.append(dict(frame=f, id=VOICE_PROP, value=value))
            self.stats['throw sequence voice rows (his shouts and cries in his throws)' if ref in self.connects else
                       'throw sequence voice rows on his other moves'] += 1
        return rows

    def victim_side(self):
        """The moves the opponent plays in his throws: his throws' victim moves (self.victims) and the moves their rows
        go on to (not their END: the move after the throw), his own file's; what their sequences say would be the
        opponent's (Tekken 3's sequence speaks for the player playing it), so they get no voice rows. Cached once
        his throws are known."""
        victims = getattr(self, 'victims', None) or {}
        cached = getattr(self, '_victim_side', None)
        if cached is not None and cached[0] == len(victims):
            return cached[1]
        seen, todo = set(victims), list(victims)
        while todo:
            for row in self.f.rows(todo.pop()):
                r = row.record
                t = self.f.target(r.move) if r.cmd != X.END else None
                if t is not None and not t.common and t not in seen:
                    seen.add(t)
                    todo.append(t)
        self._victim_side = (len(victims), seen)
        return seen

    def clip_of(self, value):
        """(Tekken 3 voice table type, k) of the clip TTT2's voice value plays in the Tekken 3 look: his shout n is
        his n-th shout (VOICE_TYPES); his damage voice j the clip voice_value gives it (its inverse: the k-th of
        his own bank's damage entries); None for another value."""
        t, n = value >> 24, value & 0xFFFFFF
        if t == VOICE_TYPES[2]:
            return (2, n)
        if t != MS_DAMAGE_VOICE:
            return None
        entries = self.voice_lists().get(DAMAGE_VOICE, [])
        own = sum(1 for e in entries if e & OWN_BANK == OWN_BANK)
        return (DAMAGE_VOICE, own - 1 - n) if 0 <= n < own else None

    def one_voice(self, rows):
        """Tekken 3's one voice channel per fighter in his move's voice rows (rows: its extra properties so far), in
        the Tekken 3 look when his clips are known (self.voice_clips, voice3.Clips): Tekken 3 stops a voice when he
        starts the next; TTT2 plays both on, mixed (heard: b+4's shout 1 to its end, buzz and all, over shout 3). So,
        by frame, a voice the next one starts before its clip ends says a copy of its clip cut where the next starts
        (self.voice_cuts {(type, k, frames): i}: shout shouts_listed + i, voice3.Cut), one the next starts on the
        same frame nothing (Tekken 3: the later one). Rows as the move is entered (START) are not his (the 3DS
        look's) and stay. (A move left early says the cut copy alone: Tekken 3's next voice would stop it there.)"""
        clips = getattr(self, 'voice_clips', None)
        if clips is None or getattr(self, 'look_voice', False):
            return rows
        if getattr(self, 'voice_cuts', None) is None:
            self.voice_cuts = {}
        if getattr(self, '_cut_rows', None) is None:
            self._cut_rows = {}
        listed = voice3.shout_count(self.voice_lists())
        said = sorted((r for r in rows if r['id'] == VOICE_PROP and not r['frame'] & AS_ENTERED
                       and self.clip_of(r['value']) is not None), key=lambda r: r['frame'])
        drop = set()
        for a, b in zip(said, said[1:]):
            t, k = self.clip_of(a['value'])
            found = clips.kinds.get(voice3.CUT_KINDS[t], [])
            if not 0 <= k < len(found):
                continue
            _, rate, samples = found[k]
            gap = b['frame'] - a['frame']
            if gap >= samples.shape[1] * voice3.FRAMES_PER_SECOND / rate:
                continue
            if gap < 1:
                drop.add(id(a))
                self.stats['voice rows the next voice stops at once (Tekken 3: one voice channel)'] += 1
                continue
            i = self.voice_cuts.setdefault((t, k, gap), len(self.voice_cuts))
            a['value'] = VOICE_TYPES[2] << 24 | (listed + i)
            self._cut_rows[id(a)] = a                   # (pin_donor_shouts leaves these)
            self.stats['voice rows saying a copy cut where the next voice starts (Tekken 3: one voice channel)'] += 1
        return [r for r in rows if id(r) not in drop]

    def pin_donor_shouts(self):
        """TTT2 plays a move's shout n as shout n mod his list's count. The donor's moves kept in his moveset (TTT2's
        own: Tag Assault, Rage, escapes, items, ...) and the rows copied from them say shouts by the donor's numbering
        (Alex: 6 shouts, so 7 and 13 are his shout 1), which his list of 6 played the same way; with cut copies
        (one_voice) appended after his shouts, n >= 6 would say those. So, when there are cut copies, every shout
        row of n >= his list (below TTT2's silent 999) but one_voice's says n mod the list, as before. -> rows
        changed."""
        if not getattr(self, 'voice_cuts', None):
            return 0
        listed = voice3.shout_count(self.voice_lists())
        ours = getattr(self, '_cut_rows', None) or {}
        found, changed = set(), 0
        for r in self.T['extra_move_properties']:
            if id(r) in ours and ours[id(r)] is r:
                found.add(id(r))
                continue
            n = r['value'] & 0xFFFFFF
            if r['id'] == VOICE_PROP and r['value'] >> 24 == VOICE_TYPES[2] and listed <= n < SILENT_N:
                r['value'] = VOICE_TYPES[2] << 24 | n % listed
                changed += 1
        if len(found) != len(ours):
            raise ValueError('cut voice rows not in the table as one_voice made them (%d of %d)'
                             % (len(found), len(ours)))
        self.stats['donor shout rows past his list kept as TTT2 played them (n mod his list, not a cut copy)'] \
            += changed
        return changed

    def no_random_shout(self):
        """His moves' voice clip list in the Tekken 3 look (the index of one shared list), or None: TTT2's mark of
        saying nothing (convert/moveset.py's SILENT_SHOUT). TTT2 gives an attack whose list says no shout a random
        short or medium shout of the fighter's list on about half its starts; Tekken 3 says only the voices a move
        lists. The 3DS look's moveset (look_voice) keeps TTT2's random shouts: its own voice fills those slots."""
        if getattr(self, 'look_voice', False):
            return None
        if getattr(self, '_silent_list', None) is None:
            self._silent_list = len(self.T['voiceclips'])
            self.T['voiceclips'] += [{'value': MS.SILENT_SHOUT}, {'value': VOICECLIP_END}]
        self.stats['moves that say no random shout (TTT2\'s shout 999 list)'] += 1
        return self._silent_list

    def voice_lists(self):
        """His Tekken 3 voice table lists (exe.voice_lists) of his voice record (moves3.Fighter.voice_record: the
        definition's TEKKEN3 voice_record, his moveset id when it names none)."""
        return X.voice_lists(self.f.exe, getattr(self.f, 'voice_record', self.f.fid))

    def look_voice_rows(self, ref):
        """The 3DS look's own shouts on his move (tekken3/look3ds.own_shouts: the definition's LOOK_3DS voice
        'moves', 3DS sounds on moves Tekken 3 leaves silent): shout (his Tekken 3 shouts' count + k) at the frame
        (1: as the move starts; OWN_AT_HIT: its first active frame): the 3DS look's voice appends the k-th wave there
        (look3ds.Clips). Only when self.look_voice: the Tekken 3 look's list ends at his shouts, and TTT2 says a
        move's shout past a list as shout n modulo its count (one of his Tekken 3 shouts)."""
        if not getattr(self, 'look_voice', False):
            return []
        own = getattr(self, '_own_shouts', None)
        if own is None:
            from . import look3ds
            own = {}
            for key, said in look3ds.own_shouts(getattr(self, 'defn', None))[1].items():
                if not (len(key) > 1 and key[0] in 'mc' and key[1:].isdigit()):
                    raise ValueError('LOOK_3DS voice moves: %r is not a move key (m or c and its number)' % key)
                own[Ref(key[0] == 'c', int(key[1:]))] = said
            self._own_shouts = own
        said = own.get(ref)
        if not said:
            return []
        base = voice3.shout_count(self.voice_lists())
        rows = []
        for f, k in said:
            if f == OWN_AT_HIT:
                f = self.f.move(ref).first_active or 1          # (a move without a hit: as it starts)
            elif type(f) is not int or f < 1:
                raise ValueError('LOOK_3DS voice moves: frame %r is not a frame from 1 or %r' % (f, OWN_AT_HIT))
            rows.append(dict(frame=START if f <= 1 else f, id=VOICE_PROP, value=VOICE_TYPES[2] << 24 | (base + k)))
        self.stats['voice rows of the 3DS look\'s own shouts (its moveset only)'] += len(rows)
        return rows

    def face_rows(self, ref, out):
        """His face's rows (self.face) for a move whose rows are `out`: a voice row later in the move plays a voice
        face in the face's place (the title's face player: facts in face3), so a move with such rows inside its face
        plays the rest of its face again after each (face3 Timelines.pose_rows' re-plays) when its plain rows are the
        same as rows() gives (a move entered on its first frame); else rows() alone (counted)."""
        rows = self.face.rows(ref)
        later = sorted({r['frame'] for r in out if r['id'] == VOICE_PROP and not r['frame'] & AS_ENTERED
                        and r['frame'] > 1})
        if not rows or not later:
            return rows
        stat = 'donor pose parts with his face'
        before = self.face.stats[stat]
        plain = self.face.pose_rows(ref)
        again = self.face.pose_rows(ref, voices=later) if plain == rows else None
        self.face.stats[stat] = before
        if again is None:
            self.stats['moves with voice rows in their face, not re-played (entered later)'] += 1
            return rows
        self.stats['face re-played after a voice row'] += len(again) - len(rows)
        return again

    # --- links --------------------------------------------------------------------------------------------------
    def link_move(self, ref, counterpart=None):
        self.linking += 1
        try:
            self._link(ref)
        finally:
            self.linking -= 1

    def link_queued(self, counterpart=None):
        self.alloc_ok += 1
        while self.queue:
            self.link_move(self.queue.pop(0))
        self.alloc_ok -= 1

    def _link(self, ref):
        x = self.f.move(ref)
        row = self.T['moves'][self.newidx[ref]]
        cp = self.counterpart.get(ref)
        if cp is None:
            cp = self.state_counterpart(ref)
            if cp is not None:
                self.stats['movement states given the donor\'s rows of the state'] += 1
        cl = self.conv_list(ref)
        if cp is not None:
            cl = self.merge_donor_extras(cl, M.cancels(self.d, self.d.tables['moves'][cp]['cancel']))
        row['cancel'] = len(self.T['cancels'])
        self.T['cancels'] += cl
        if ref in self.victims:
            row['transition'] = self.d.tables['moves'][self.victims[ref]]['transition']
            row['vuln'] = self.d.tables['moves'][self.victims[ref]]['vuln']
        else:
            t = self.target(x.transition, input_target=True)
            if t is None:
                self.stats['transition -> the standing alias 0x8001'] += 1
                t = STANDING
            row['transition'] = t
        if ref in self.connects:
            row['hitlevel'] = self.d.tables['moves'][self.connects[ref]]['hitlevel']
        row['hit_condition'] = self.hit_conditions(ref, row)
        row['extraprops'] = self.props(ref, row)
        row['voiceclip'] = self.no_random_shout()

    def state_counterpart(self, ref):
        if not self.is_state(ref):
            return None
        if self.donor_states is None:
            self.donor_states = {}
            for j in sorted(tagsystem.tag_out_moves(self.d)):
                self.donor_states.setdefault(tagsystem.state_name(self.d.move_name(j)), j)
        return self.donor_states.get(self.labels[ref], self.d.resolve_alias(STANDING))

    def throws(self):
        """His throw connects (-> the donor's connect of the same side: the template) and victim moves (-> the donor's
        victim of that connect)."""
        if self.throw is None:
            return
        for ref in self.newidx:
            if not self.f.move(ref).throw_attempt:
                continue
            for row in self.f.rows(ref):
                r = row.record
                if r.req not in THROW_CONNECTS:
                    continue
                t = self.f.target(r.move)
                side = REQUIREMENT_RULES[r.req][0][0]
                if side not in self.sides:
                    side = throw_side(side)         # caught crouching / lying / from behind: the donor's of the side
                    self.stats['throw connects by state: the donor\'s connect of the side as the template'] += 1
                if t is None or side not in self.sides or self.victim_of(t) is None:
                    continue
                tpl = self.sides[side]
                self.connects.setdefault(t, tpl)
                rr = last_reaction(self.d, self.d.tables['moves'][tpl])
                if rr is not None:
                    v = self.d.resolve_alias(self.d.tables['reactions'][rr]['default'])
                    if v is not None and v < len(self.d.tables['moves']):
                        self.victims.setdefault(self.victim_of(t), v)

    def direct(self, donor_specific):
        """The round-start list (alias slot 0): the donor's, its intros and wins (POSE_KIND) playing his (in turn),
        its other donor-specific moves -> the stance."""
        d = self.d
        dj = d.aliases[0]
        poses = {'s': [t for t in (self.f.target(g) for g in INTROS) if t is not None and t in self.newidx],
                 'w': [t for t in (self.f.target(g) for g in WINS) if t is not None and t in self.newidx]}
        turn = collections.Counter()
        out = []
        for x in M.cancels(d, d.tables['moves'][dj]['cancel']):
            y = dict(x)
            m = x['move_id']
            if x['direction'] < 0x8000 and m < len(d.tables['moves']) and d.move_name(m) in donor_specific:
                kind = self.POSE_KIND.match(d.move_name(m))
                own = poses.get(kind.group(1).lower()) if kind else None
                if own:
                    k = kind.group(1).lower()
                    self.pose(m, own[turn[k] % len(own)])
                    turn[k] += 1
                else:
                    y['move_id'] = STANDING
            out.append(y)
        self.T['moves'][dj]['cancel'] = len(self.T['cancels'])
        self.T['cancels'] += out

    def pose(self, j, ref):
        """The donor's pose j and the parts it goes on to: the first with an animation plays his move's clip, the
        later ones of the donor's own hold its last frame as long as theirs lasted (moveset.py's pose_sequence)."""
        d = self.d
        prefix = d.move_name(j).split('_')[0].lower()
        family = re.compile(r'^%s_' % re.escape(prefix), re.I)
        order, seen = [j], {j}
        for m in order:
            for x in M.cancels(d, d.tables['moves'][m]['cancel']):
                t = x['move_id']
                if t < len(d.tables['moves']) and t not in seen and family.match(d.move_name(t)):
                    seen.add(t)
                    order.append(t)
        posed = False
        for m in order:
            name = d.anim_name(m)
            row = self.T['moves'][m]
            if name.startswith('co_dummy'):
                continue
            frames = self.donor_anim_frames(d.tables['moves'][m]['anim']) if self.donor_pack is not None else None
            if not posed:
                row['anim'] = self.move_anim(ref)
                posed = True
                self.stats['donor round-start moves playing his clip'] += 1
                self.pose_face(m, ref, frames or 0)
            elif not name.startswith('co_') or re.search(r'_%s\(' % re.escape(prefix), name):
                if frames:
                    row['anim'] = self.hold(ref, frames)
                    self.stats['donor pose parts holding his pose'] += 1
                    self.pose_face(m, ref, frames, hold=True)

    def pose_face(self, m, ref, frames, hold=False):
        """His move's face on the donor's pose part m (pose(); face3.Timelines.pose_rows: a win ends on his happy
        eyes, held while the pose holds): the part's own face rows (the donor's expressions and face animations, made
        neutral for him) give way to it, and it goes on after each of the part's voice rows (whose voice's face would
        take its place); a part whose face stays neutral keeps its rows."""
        from . import face3
        if self.face is None:
            return
        xp = self.T['extra_move_properties']
        old, k = [], self.T['moves'][m]['extraprops']
        while k is not None and k < len(xp) and (xp[k]['frame'] or xp[k]['id']):
            if xp[k]['id'] not in (face3.EXPRESSION_PROP, face3.ANIMATION_PROP):
                old.append(dict(xp[k]))
            k += 1
        rows = self.face.pose_rows(ref, frames, hold=hold, voices=[r['frame'] for r in old if r['id'] == VOICE_PROP])
        if not rows:
            return
        out = old
        for f, i, v in rows:                # (in frame order, after the part's rows of its frame: its voice's;
                                            # as-entered rows count as the first frame)
            at = next((n for n, r in enumerate(out) if (r['frame'] & ~AS_ENTERED or 1) > (f & ~AS_ENTERED or 1)),
                      len(out))
            out.insert(at, dict(frame=f, id=i, value=v))
        self.T['moves'][m]['extraprops'] = len(xp)
        xp += out + [dict(frame=0, id=0, value=0)]
        self.stats['donor pose parts showing his face'] += 1

    def bounds(self):
        """TTT2's bounds (Tekken 3 has none): the moves the definition's MOVESET['bounds'] names (his moves by their
        names here, prefix_mNNN: name_of) slam an airborne opponent into the floor, once per juggle, as every added
        fighter's do (move_overrides.set_bound: the donor's bound hit condition, its 467 requirement list and its
        most used bound reaction, before the move's own, which stays for everything else)."""
        named = self.defn.MOVESET.get('bounds', {})
        if not named:
            return
        d = self.d
        used = collections.Counter(h['reactions'] for h in d.tables['hit_conditions'] if h['reactions'] is not None
                                   and any(c == tagsystem.BOUND for c, _ in M.reqs(d, h['req'])))
        if not used:
            raise ValueError('the donor has no bound hit condition to copy (requirement %d)' % tagsystem.BOUND)
        self.bound_reaction = used.most_common(1)[0][0]
        self.bound_req, self.after_bound_reaction = tagsystem.bound_shape(d.tables)
        for name, bound in named.items():
            if self.kn.get(name) not in self.newidx:
                raise ValueError('a bound move he does not have: %s' % name)
            if self.T['moves'][self.newidx[self.kn[name]]]['hit_condition'] is None:
                raise ValueError('a bound move that hits nothing: %s' % name)
            move_overrides.set_bound(self, name, bound)

    # --- the run ------------------------------------------------------------------------------------------------
    def run(self):
        d, f = self.d, self.f
        nd = len(d.tables['moves'])
        self.stance, self.crouch = f.target(STANCE), f.target(CROUCH)
        own = [Ref(False, i) for i in range(len(f.own.moves))]
        self.newidx = {r: nd + n for n, r in enumerate(own)}
        self.throws()                       # (his victim moves first: their clips hand off to TTT2's down moves)
        self.T['moves'] += [self.conv_move(r) for r in own]
        self.stats['his own moves'] = len(own)
        # alias slots: his stance and crouch where the donor's are
        self.aliases = list(d.aliases)
        for slot, (mine, alias) in ((1, (self.stance, STANDING)), (2, (self.crouch, CROUCHING))):
            if mine is None:
                raise ValueError('the moveset has no move of global id %d' % (STANCE if slot == 1 else CROUCH))
            donor = d.aliases[slot]
            self.counterpart[mine] = donor
            for s in range(len(self.aliases)):
                if d.aliases[s] == donor:
                    self.aliases[s] = self.newidx[mine]
        donor_specific = {n for n in self.dn if n not in self.kn and n not in self.ttt2_only_generic}
        self.direct(donor_specific)
        for r in own:
            self.link_move(r)
        self.link_queued()
        self.bounds()                       # (before Tag Assault: bound moves get its twins)
        self.stats['Tag Crash: moves given the landing tag rows'] += tagsystem.add_landing_rows(
            self.T, tagsystem.landing_template(d.tables, d.aliases), nd, self.aliases)
        made = tagsystem.add_tag_assault(self.T, tagsystem.assault_template(d.tables, d.aliases), nd, self.move_name,
                                         self.string, self.defn.MOVESET.get('tag_assault_finish_hit', ()))
        self.stats['Tag Assault: tag rows on the move before a continued bound move'] += \
            tagsystem.add_tag_assault_continuations(self.T, made, nd)
        entry = self.defn.MOVESET.get('tag_assault_entry')
        if entry is None:
            entry = tagsystem.stance_input(self.T, self.aliases, nd, tagsystem.DF, tagsystem.PRESS_1)
        elif entry in self.kn and self.kn[entry] in self.newidx:
            entry = self.newidx[self.kn[entry]]
        else:
            raise ValueError('Tag Assault entry move he does not have (or that is not converted): ' + entry)
        self.stats['Tag Assault: the incoming partner\'s entry attack rows (his own move)'] += \
            tagsystem.set_assault_entry(self.T, self.move_name, entry)
        idle = tagsystem.share_stance(self.T, self.aliases, nd)
        if idle:
            self.stats['idle variants given their stance\'s list (tag out, ...)'] += idle
        tagcombo.apply(self)
        for n, row in enumerate(self.T['moves']):
            combined = (self.newid << 16) + n - (self.newid - 1)
            row['move_id_hi'] = combined >> 16 & 0xFFFF
            row['move_id_lo'] = combined & 0xFFFF
        if len(self.T['pushback_extras']) % 2:
            self.T['pushback_extras'].append({'value': 0})
        self.pin_donor_shouts()
        return self

    def moves(self):
        """{Ref: the new moveset's move index} of every move of his converted (his stance and crouch included)."""
        return dict(self.newidx)

    def write(self, clip=None):
        """-> (motbin bytes, motion pack bytes): the donor's with the converted tables (aliases, name, move ids) and
        his clips added to the pack's body MOTA: clip(key) -> the TTT2 animation bytes of an anim_keys key (an
        anim3.AnimRef key, or ('hold', key, frames)); clip None: only the motbin (pack None)."""
        self.stats['group rows given their converted group\'s length'] += MS.count_groups(self.T)
        hdr, strings, blob, slots = motbin.split(self.d)
        hdr = bytearray(hdr)
        nid = self.newid
        struct.pack_into('>4H', hdr, 0xF8 + 32 * 2, nid - 1, (-(nid - 1)) & 0xFFFF, nid, (-nid) & 0xFFFF)
        struct.pack_into('>%dH' % ALIASES, hdr, 0x18, *self.aliases)
        struct.pack_into('>%dH' % ALIASES, hdr, 0x88, *self.aliases)
        name_off = self.string(self.defn.MOVESET['name'])
        old = struct.unpack_from('>4I', hdr, 8)
        mb = motbin.build(hdr, bytes(self.strings), self.T, blob, slots, name_offsets=(name_off,) + old[1:])
        if clip is None or self.donor_pack is None:
            return mb, None
        pk = self.donor_pack
        items = [pk[o:o + s] for o, s in motion.pack_items(pk)]
        nexts = self.victim_handoffs()
        throwers = self.victim_throwers()
        starts = self.victim_starts()
        clips = []
        for k in self.anim_keys:
            data = self.clip_bytes(k, clip)
            if k in throwers:
                moved = victim_thrower(data)
                if moved is not None:
                    data = moved
                    self.stats['throw connect clips with their frame-0 offset in channel 0 (TTT2\'s place)'] += 1
            if k in nexts:
                aid, end = nexts[k]
                buf, e, off = self.animation_bytes(aid)
                split = victim_handoff(data, animation.decode_frame(buf, 0, e, off),
                                       animation.header(buf, e, off)['type'], end)
                if split is not None:
                    data = split
                    self.stats['victim clips re-split for the down move they end in (its HARA_ROT1)'] += 1
            if k in starts:
                turned = victim_turned(data)
                if turned is not None:
                    data = turned
                    self.stats['throw victim clips with their turn half turned (TTT2\'s victims)'] += 1
            clips.append(data)
        items[0] = motion.extend_mota(items[0], clips)
        return mb, motion.build_pack(items)

    def victim_next(self, ref):
        """The TTT2 move a victim move of his ends in: the donor victim's next (its LIST_END row's, else its
        transition)."""
        v = self.d.tables['moves'][self.victims[ref]]
        dc = [r for r in M.cancels(self.d, v['cancel']) if r['direction'] == LIST_END]
        return dc[0]['move_id'] if dc else v['transition']

    def victim_throwers(self):
        """The anim_keys keys of his throw connects' clips (victim_thrower), each only when no other move plays it."""
        keys, moves = self.anim_refs(), self.T['moves']
        users = collections.Counter(m['anim'] for m in moves)
        mine = collections.Counter(moves[self.newidx[r]]['anim'] for r in self.connects
                                   if self.newidx.get(r) is not None and self.newidx[r] < len(moves))
        out = set()
        for aid, n in mine.items():
            key = keys.get(aid)
            if key is None:
                continue
            if users[aid] != n:
                self.stats['throw connect clips other moves play too: offset left in channel 1'] += 1
                continue
            out.add(key)
        return out

    def victim_starts(self):
        """The anim_keys keys of the clips his throw connects start their victims in (victim_turned), each only when
        no other move plays it."""
        keys, moves = self.anim_refs(), self.T['moves']
        users = collections.Counter(m['anim'] for m in moves)
        firsts = {self.newidx[v] for v in map(self.victim_of, self.connects)
                  if v is not None and self.newidx.get(v) is not None and self.newidx[v] < len(moves)}
        mine = collections.Counter(moves[i]['anim'] for i in firsts)
        out = set()
        for aid, n in mine.items():
            key = keys.get(aid)
            if key is None:
                continue
            if users[aid] != n:
                self.stats['throw victim clips other moves play too: HARA_ROT1 left unturned'] += 1
                continue
            out.add(key)
        return out

    def victim_handoffs(self):
        """{anim_keys key of a victim clip: (the TTT2 animation id of the donor pack's move its move ends in, the frame
        the move leaves the clip on or None)} (victim_handoff); a clip two victim moves end in different moves keeps
        the first's (counted)."""
        keys, out = self.anim_refs(), {}
        moves = self.T['moves']
        for ref in sorted(self.victims):
            mid = self.newidx.get(ref)
            key = keys.get(moves[mid]['anim']) if mid is not None and mid < len(moves) else None
            t = self.victim_next(ref)
            if t is not None and t >= 0x8000:
                t = self.aliases[t - 0x8000] if t - 0x8000 < len(self.aliases) else None
            if key is None or t is None or not 0 <= t < len(moves):
                continue
            aid = moves[t]['anim']
            if aid & 0x8000 or not aid & ANIM_PACK or (aid & 0x3FFF) >= self.pack0_count:
                self.stats['victim clips ending in a move of no donor pack animation: not re-split'] += 1
                continue
            end = self.f.end_row(ref)
            hand = (aid, end.win_start if end is not None and end.cmd == X.END and end.win_start > 0 else None)
            if out.setdefault(key, hand) != hand:
                self.stats['victim clips two victim moves end differently: the first one\'s hand-off'] += 1
        return out

    @staticmethod
    def clip_bytes(key, clip):
        """The TTT2 animation bytes of an anim_keys key: clip's, or its last frame held (a pose part)."""
        if not isinstance(key, tuple):
            return clip(key)
        import numpy as np
        _, base, frames = key
        buf = clip(base)
        a = animation.decode(buf, '>', 0)
        last = animation.to_raw(a['descriptors'], a['values'][-1:], a['type'])[0]
        values = np.repeat(last[None], frames, 0)
        values[:, 0] = 0.0                       # ground displacement
        values[:, 2] = 0.0                       # turn
        return animation.encode_raw(a['descriptors'], values)

    def summary(self):
        lines = ['%s: %d' % kv for kv in sorted(self.stats.items())]
        if self.dropped:
            lines.append('left out: ' + ', '.join('%s x%d' % kv for kv in sorted(self.dropped.items(),
                                                                                key=lambda kv: (-kv[1], kv[0]))))
        return lines


# ------------------------------------------------------------------------------------------------ the import's entry
def converter(t3, ttt2, donor_pack, d, row, cell, animations, tag_states=None, heihachi_row=13, voice_record=None,
              log=print):
    """The converter of fighter d (d.MOVESET['fid']: his Tekken 3 fighter id) for motion row `row`, grafted onto
    d.DONOR_ROW's moveset (ttt2: {motion row: motbin.read}, with PAIRS' rows, the donor's and Heihachi's), with the
    rules learnt from the player's two games: a Graft3, not yet run. cell: his select-grid cell (exe.who_applies);
    animations: his anim3.Animations. The reaction choice plays the records' victim moves as REFERENCE_VICTIM's and
    may copy a row of any other moveset in `ttt2` (the pool: all 58 give it every fighter's rows; PAIRS' work).
    voice_record: his voice table record (moves3.Fighter; None: his moveset id)."""
    learnt = learn(t3, ttt2, log=log)
    fid = d.MOVESET['fid']
    common = moves3.DFile(t3.bns(279))
    f = moves3.Fighter(moves3.DFile(t3.bns(280 + fid)), common, t3.exe, cell, animations, voice_record=voice_record)
    victim = moves3.Fighter(moves3.DFile(t3.bns(280 + REFERENCE_VICTIM)), common, t3.exe, None)
    pool = [m for r, m in sorted(ttt2.items()) if r != d.DONOR_ROW]
    return Graft3(f, learnt, ttt2[d.DONOR_ROW], donor_pack, ttt2[heihachi_row], row, d, tag_states=tag_states, log=log,
                  victim=victim, pool=pool)
