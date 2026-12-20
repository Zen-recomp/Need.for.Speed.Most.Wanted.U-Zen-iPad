"""Tekken 3 movesets: a fighter's D file (TEKKEN3.BNS slot part 3, or the copy at 280 + fid) and the common file
(BNS 279: the moves every fighter plays: movement, reactions, guards), read as the program reads them, together with
the program's tables (exe.py: cancel groups, input sequences, reaction records, voice table, hit shapes).

A D file: u8 0, u8 fid (the fighter id), u16 moves, then SECTIONS u32 section offsets from the file's start:
    0   cancel records, 12 bytes each (exe.Cancel); a move's list runs from its first record to the END record
    1   moves, MOVE bytes each (Move)
    2   the global move-id map: one u32 per global id: below NONE an own move, NONE none, COMMON + n the common
        file's move n (the program's resolver 0x8002D150) [P]
    3   sound lists: u16 values, up to SOUND_LIST of them, 0xFFFF ends a shorter one; a value's type is v >> 12
        (VOICE_TYPES: the voice table's shouts) [P: switch 0x8001A6B4]
    4   property lists {u16 frame, u8 value, u8 type}, frame 0 ends; type DAMAGE_PROP adds its value to the
        move's damage when the file loads (0x8002D2A0) [P]; the other types are not known
    5   a bitmap over the global ids (u16 words, low bit first): a set bit = the move is the opponent's, played from
        its file (a throw's victim) [P: 0x8002D054]; it equals the ids the map leaves NONE
    6   animations (anim3.py)
    7, 8    cameras (not read: the port uses TTT2's)
    9   hit shapes: the 4 part bytes a move's +0x28 points at (Move.hit_shape)
    10..12  not known (two fighters have them)
A common file has the same layout; its moves' cancel records name global ids too, resolved through the map of the
fighter playing them (each player has its own D file and shares the common one).

Move (MOVE bytes) [P unless marked]:
    +0x00 u32   animation word (anim3.Animations.ref; at or above COMMON the common file's)
    +0x04 u32   state flags [G: 0x842 standing, 0x2021 crouching or lying, ...]
    +0x08 u16   hit type (HIT_TYPES) [P: compared by code]; +0x0A u8 hit flags [G]
    +0x0C u32   the first cancel record (section 0 + 12 * v)
    +0x10 u16   the global id played when the animation ends; +0x12 s16 the facing's turn as the move ends
                (65536 = a whole turn; motion3.end_turn) [P data]
    +0x14 s16   damage (THROW_MARK on a throw's attempt) [P]; +0x16 u16 [?]
    +0x18 4 u8  b0 the animation's first byte (set at load), b1 / b2 airborne start / end, b3 ground fall [G]
    +0x1C u32   sound list (section 3 + 2 * v) or NO_LIST; +0x20 u32 property list (section 4 + 4 * v) or NO_LIST
    +0x24 4 u8  b0 camera id [P], b1 / b3 flags [G]
    +0x28 u32   hit shape: a key of the program's builtins (exe.hit_shape_builtins), else section 9 + v - 4 [P]
    +0x2C 4 u8  b1 / b2 the first and last active frame [P: read at 0x80031000]
    +0x30 u16   hurt-sphere mode (exe.py) [P code]; +0x32 u16 reaction (exe.reaction) [P]; +0x34 u16 the
                alternative reaction (exe.reaction_alt) [P code]; +0x36 u16 0

Cancel records (exe.Cancel): cmd (exe.py), who (exe.who_applies: rows for other fighters sit in each file), req and
param (a requirement the program tests: REQUIREMENTS names the ones known), the global id, flags, the window and the
start frame (0xFF: the move's own). GROUP_CALL runs the program's group (exe.group) in place. Flags [P code at
0x8002DA4C]: bit 7 (ROW_TURN) turns the facing half round as the row is taken (0x8002F964: +0x8000), also on END
records [P data: 25 of his END rows with it hand over to a clip turned 180 degrees]; the low 6 bits are the row's
mode (0x80030F40 maps it by the next move), and the modes in KEEP_MODES start the next move at the record's start
frame (0x800310D4 returns it; the others start it at frame 1) [P code; data: a mode 2 row into another clip goes on
in its timeline 30 times to 8].

Fighter brings a fighter's file, the common file and the program together: global ids -> moves (Ref), the rows of a
move's list as the fighter plays them (groups in place, `who` decided for the fighter), its hit parts, sounds,
properties, reaction record and animation; paths() finds the inputs that reach each move from a few starting moves
(the readable list, and the pairing of moves with another game's).

Written for this project from the files and the program themselves (no third-party code).
"""
import collections
import heapq
import struct

from . import exe as X

SECTIONS = 15
HEADER = 4 + 4 * SECTIONS
CANCELS, MOVES, ID_MAP, SOUNDS, PROPS, BORROWED, ANIMATIONS, CAMERAS, CAMERA_DATA, HIT_SHAPES = range(10)
MOVE = 56
NONE = 0x3FFFFFFF                   # an id map entry: no move
COMMON = 0x40000000                 # an id map entry or animation word at or above: the common file's
NO_LIST = 0xFFFFFFFF                # a move's sound / property list: none
SOUND_LIST = 3                      # values a sound list holds at most
SOUND_END = 0xFFFF
DAMAGE_PROP = 0x0B                  # a property type whose value adds to the move's damage (at load)
THROW_MARK = 0x4000                 # a throw's attempt has this damage
VOICE_TYPES = (2, 3)                # sound types played through the voice table (exe.voice_entry) [P]
HIT_SOUND_TYPES = (1, 7)            # on-hit sounds [P code; which sound G]
# Throw sequences [P code: the sound list's switch case 0x80041354, the player's sequence run 0x800413E8]: a sound
# value of type THROW_SEQUENCE starts sequence v & 0xFFF of the program's table THROW_SEQUENCES (u32 pointers) for
# the player whose move it is; a sequence is u32 entries {u16 frame | kind << 12, u16 value} up to one of frame 0.
# Its frame count starts at the move's frame the list is read on and goes up by one a frame; an entry fires on its
# frame: kind SEQ_SOUND a sound, SEQ_OWN the value said by the player (a voice type: his voice through the voice
# table, as a move's sound value; else a sound of his), SEQ_OTHER the same by the opponent, SEQ_CALL a call. The
# fighters' throws say their shouts this way: their moves' own sound lists hold none [P data: Paul's 35 moves with
# a sequence, 1 with a voice value of its own]
THROW_SEQUENCE = 8
THROW_SEQUENCES = 0x800971C0
SEQ_FRAME, SEQ_KIND_SHIFT, SEQ_KIND = 0xFFF, 12, 0xF
SEQ_SOUND, SEQ_OWN, SEQ_OTHER, SEQ_CALL = 0, 1, 2, 3
SEQ_LIMIT = 256                     # entries read at most (a guard: the program's end at frame 0)
NO_START = 0xFF                     # a cancel record's start frame: the move's own
ROW_TURN = 0x80                     # a cancel record's flag: the facing turns half round as the row is taken
ROW_MODE = 0x3F                     # a cancel record's flags: the row's mode
KEEP_MODES = frozenset((0x02, 0x12, 0x13, 0x14, 0x15, 0x16, 0x19, 0x1A, 0x1D, 0x2C))   # modes keeping the timeline
HIT_MODES = frozenset((0x0C, 0x0D, 0x0E, 0x0F, 0x14, 0x15))  # modes that become 0x0B into a move without a hit
# Facing [P code]: as a row is taken the program aims at the opponent (0x80043A7C); mode 0x06 (0x8002FBEC) keeps
# the facing and the per-frame turn kind (+0xB9) as they are, modes 0x0C-0x0F turn him to the opponent by the next
# move's first active frame (0x8002FDF4..). The turn kind every attack leaves (6, 0x8003FD68) re-aims him at the
# opponent at intervals after the move's first active frame, so a move with none on the ground (his stance,
# crouch, walks, dashes) keeps turning to face the opponent; a jump does not (it stops in a travelling move)
KEEP_AIM = 0x06                     # a row mode: the facing and its turning kept
AIM_MODE = 0x0C                     # a row mode: turned to the opponent by the next move's first active frame
TURN_MODE = 0x0B                    # a row mode: turned to the opponent's nearer side (his front or back) before the
                                    # next move's first active frame (the mode switch 0x8002F9E0); his rows into his
                                    # jumps have it, so a jump leaves the ground aimed at the opponent
# Pushbacks [P code]: a reaction record's push fields name curves of the program's table PUSHBACKS (u16 steps from
# it: {u16 frames, s16 distance a frame, PUSH_STEPS x s16 distance}): each frame the victim moves the distance while
# the frames last plus the next of the steps, along the record's angle from the attacker (0x8003F780). A hit reads
# push1 with angle push0 (0x80030CE0), a counter hit push3 (0x80030C64), a block guard_push1 (0x800309BC), a hit
# on the floor guard_push0 with angle push4 (0x80030B78)
PUSHBACKS = 0x8001075C
PUSH_STEPS = 8
# Push spheres [P code]: a move's +0x30 (hurt_mode) sets the player's 8 push spheres each frame (exe.py: hurt
# spheres; 0x8003EC4C), and TTT2 reads its move +0x6C (m_a8) the same way (sub_03D6B544): the low nibble a mode,
# with mode 0 bits 4..11 zeroing spheres 0..7 (bit 12: only from the first active frame - 8 to the last). The modes
# agree to 5; TTT2 has a mode 6 equal to 5, so Tekken 3's 6 and 7 are TTT2's 7 and 8; Tekken 3's above 7 are its
# table's radii (TTT2's mode 0 without bits)
PUSH_MODE_MASK = 0xF
PUSH_MODES = {6: 7, 7: 8}
PUSH_MODE_LAST = 7
OPEN_WINDOW = 0xFF                  # a window's end: to the move's end
# hit types (+0x08) [P: the program compares them; the class names are the common Tekken terms, G for 0x706]
HIGH, MID, LOW, SPECIAL_MID, UNBLOCKABLE, NO_HIT = 0x412, 0x217, 0x10F, 0x31F, 0x607, 0x800
HIT_TYPES = {HIGH: 'high', MID: 'mid', LOW: 'low', SPECIAL_MID: 'special mid', UNBLOCKABLE: 'unblockable',
             NO_HIT: 'throw/none', 0x706: 'rare'}
# requirement types (cancel req, < 0x45; the program's switch 0x80019BF8) whose test is known: S = self,
# O = opponent, p = the parameter [P: the code; the meaning of the fields G unless said]
REQUIREMENTS = {
    0: 'always',
    1: 'S+0xD1',
    24: 'S+0xF8 <= p (distance)', 25: 'S+0xF8 < p (distance)',
    26: 'S+0xD1 and not (S+0x64 & O+0x66): the move before hit',
    27: 'O+0xCF', 28: 'S+0xD2', 29: 'O+0x19A != 0x21', 30: 'O+0x5E', 31: 'O+0x5E and O+0x60 & 7 == 2',
    32: 'O+0x5E and O+0x60 & 7 == 1', 33: 'not O+0x5E', 34: 'O+0x60 & 0x407 == 2', 35: 'O+0x60 & 0x407 == 1',
    36: 'back turned (S+0x30 > 0x4000)', 37: 'turned to one side (S+0x2E in 0x4E38..0x7FFF)',
    38: 'turned to the other side (S+0x2E in 0x8000..0xB1C6)', 39: 'S+0x32 == 0', 40: 'S+0x32 == 1',
    41: 'S+0x32 == 3', 42: 'S+0x32 == 2', 43: 'S+0x40 == 0', 44: 'S+0x40 == 1', 45: 'S+0x40 == 3', 46: 'S+0x40 == 2',
    47: 'never', 48: 'the opponent\'s high attack is active and S+0xF8 < 0x700',
    49: 'S+0x118 == 0', 50: 'S+0x118 != 0', 51: 'S+0xD5 (body contact)',
    52: 'S+0xD5 (body contact) and not O+0xDB and not O+0x60 & 4',
    53: 'O+0x60 & 4', 54: 'not O+0x60 & 4', 55: 'O+0x60 & 4 and the opponent\'s move +0x19',
    56: 'O+0x60 & 4 and S+0x30 >= 0x4000', 57: 'O+0xD3 and not O+0xDB', 58: 'S+0xE0', 59: 'S+0xE1', 60: 'S+0xE2',
    61: 'S+0x3F4 == 0', 62: 'S+0xC6 == 0', 63: 'S+0xC6 != 0', 64: 'not S+0xC6 and back turned',
    65: 'S+0xC6 and back turned', 66: 'not S+0x8E and S+0x3F4', 67: 'S+0x122 != 0', 68: 'S+0x122 == 0'}
for _k in range(2, 20):
    REQUIREMENTS[_k] = 'side / state %d (table 0x8009572C) and S+0xF4 <= p (the throw connected, within p)' % _k
for _k in range(20, 24):
    REQUIREMENTS[_k] = 'side / state group %d and S+0xF4 <= p' % _k
# numpad directions (cmd bit 4 + n), readable
DIRECTIONS = {1: 'd/b', 2: 'd', 3: 'd/f', 4: 'b', 5: 'N', 6: 'f', 7: 'u/b', 8: 'u', 9: 'u/f'}
DIRECTION_BITS = 0x3FE0
ANY_OF = 0x10
BUTTONS = 0xF


def u16(data, o):
    return struct.unpack_from('<H', data, o)[0]


def u32(data, o):
    return struct.unpack_from('<I', data, o)[0]


def u16be(data, o):
    return data[o] << 8 | data[o + 1]


# Hit-shape points [P code 0x8006A3A4 / 0x8006A218, per-frame offsets of the switch 0x80024344]: after the 4 part
# bytes a u16 big-endian header (its low nibble the kind), then HIT_POINT-byte points: x 13 bits, y 13 bits (each
# biased by 0x1000), z 14 bits (biased by 0x2000) from the record's next byte's bit 18. A kind's frames are `count`
# points apart after `lead` bytes the first frame starts with (HIT_POINT_KINDS {kind: (lead, count)})
HIT_POINTS_AT = 6
HIT_POINT = 5
HIT_POINT_KIND = 0xF
HIT_POINT_KINDS = {0: (0, 2), 1: (5, 1), 2: (10, 2), 3: (5, 3), 4: (5, 3), 5: (0, 4), 6: (5, 2), 7: (5, 2),
                   9: (5, 2), 10: (0, 3), 12: (0, 3), 13: (0, 3), 14: (0, 3)}


def hit_point(data, o):
    """One hit-shape point at o: (x, y, z) (HIT_POINT's layout)."""
    w, w1 = u32(data, o), u32(data, o + 1)
    return (w & 0x1FFF) - 0x1000, (w >> 13 & 0x1FFF) - 0x1000, (w1 >> 18 & 0x3FFF) - 0x2000


class Move:
    """One move record (MOVE bytes; the module's text), with `damage` = +0x14 plus its DAMAGE_PROP properties and
    `sounds` / `props` the list indices (None for NO_LIST)."""
    __slots__ = ('index', 'anim', 'state', 'hit_type', 'hit_flags', 'cancel', 'transition', 'transition_high',
                 'damage_word', 'w16', 'b18', 'airborne_start', 'airborne_end', 'ground_fall', 'sounds', 'props',
                 'camera', 'camera_flags', 'hit_shape', 'b2c', 'first_active', 'last_active', 'b2f', 'hurt_mode',
                 'reaction', 'reaction_alt', 'w36', 'damage', 'raw')

    def __init__(self, data, offset, index):
        b = data[offset:offset + MOVE]
        if len(b) < MOVE:
            raise ValueError('move %d runs past the file' % index)
        self.index, self.raw = index, bytes(b)
        (self.anim, self.state, self.hit_type, self.hit_flags, _, self.cancel, self.transition, self.transition_high,
         self.damage_word, self.w16) = struct.unpack_from('<IIHBBIHHhH', b, 0)
        self.b18, self.airborne_start, self.airborne_end, self.ground_fall = b[0x18:0x1C]
        sounds, props = struct.unpack_from('<II', b, 0x1C)
        self.sounds = None if sounds == NO_LIST else sounds
        self.props = None if props == NO_LIST else props
        self.camera, self.camera_flags = b[0x24], (b[0x25], b[0x26], b[0x27])
        self.hit_shape = u32(b, 0x28)
        self.b2c, self.first_active, self.last_active, self.b2f = b[0x2C:0x30]
        self.hurt_mode, self.reaction, self.reaction_alt, self.w36 = struct.unpack_from('<4H', b, 0x30)
        self.damage = self.damage_word

    @property
    def common_anim(self):
        """The animation is the common file's."""
        return self.anim >= COMMON

    @property
    def throw_attempt(self):
        return self.damage_word == THROW_MARK


class DFile:
    """A D file (the module's text): fid, moves ([Move]), cancels(move or record index), the global id map (ids,
    target(), ids_of()), sounds(), props(), hit_parts(), borrowed()."""

    def __init__(self, data):
        data = bytes(data)
        if len(data) < HEADER or data[0] != 0:
            raise ValueError('not a Tekken 3 moveset')
        self.data = data
        self.fid = data[1]
        count = u16(data, 2)
        self.offsets = list(struct.unpack_from('<%dI' % SECTIONS, data, 4))
        if any(o < HEADER or o > len(data) for o in self.offsets):
            raise ValueError('a moveset section lies outside the file')
        if self.offsets[MOVES] + MOVE * count > len(data):
            raise ValueError('the moves run past the file')
        self.moves = [Move(data, self.offsets[MOVES] + MOVE * i, i) for i in range(count)]
        start, end = self.section(ID_MAP)
        self.ids = list(struct.unpack_from('<%dI' % ((end - start) // 4), data, start))
        self._ids_of = collections.defaultdict(list)
        for gid, v in enumerate(self.ids):
            if v < NONE:
                self._ids_of[v].append(gid)
        for m in self.moves:            # the load-time rule: DAMAGE_PROP values add to +0x14
            m.damage = m.damage_word + sum(v for _, t, v in self.props(m.props) if t == DAMAGE_PROP)

    def section(self, k):
        """(start, end) of section k: it ends where the next section that starts later does (or the file)."""
        start = self.offsets[k]
        later = [o for o in self.offsets[k + 1:] if o > start]
        return start, (min(later) if later else len(self.data))

    def cancels(self, first):
        """The cancel records from record `first` to the list's END (included): [exe.Cancel]."""
        out = []
        o = self.offsets[CANCELS] + X.CANCEL.size * first
        end = self.offsets[MOVES]
        while o + X.CANCEL.size <= end:
            r = X.cancel(self.data, o)
            out.append(r)
            if r.cmd == X.END:
                break
            o += X.CANCEL.size
        return out

    def target(self, gid):
        """Global id -> (common, index) through this file's map, or None (no move, or no such id)."""
        if not 0 <= gid < len(self.ids):
            return None
        v = self.ids[gid]
        if v == NONE:
            return None
        return (True, v - COMMON) if v >= COMMON else (False, v)

    def ids_of(self, move):
        """The global ids this file's map gives own move `move`."""
        return list(self._ids_of.get(move, ()))

    def sounds(self, index):
        """A sound list -> [u16 values] (None: [])."""
        if index is None:
            return []
        out, o = [], self.offsets[SOUNDS] + 2 * index
        for _ in range(SOUND_LIST):
            if o + 2 > len(self.data):
                break
            v = u16(self.data, o)
            if v == SOUND_END:
                break
            out.append(v)
            o += 2
        return out

    def props(self, index):
        """A property list -> [(frame, type, value)] (None: [])."""
        if index is None:
            return []
        out = []
        o, end = self.offsets[PROPS] + 4 * index, self.section(PROPS)[1]
        while o + 4 <= end:
            frame, value, kind = struct.unpack_from('<HBB', self.data, o)
            if frame == 0:
                break
            out.append((frame, kind, value))
            o += 4
        return out

    def hit_parts(self, move, builtins):
        """The 4 part bytes of a move's hit shape (builtins: exe.hit_shape_builtins); () when it has none."""
        v = move.hit_shape
        if v == 0:
            return ()
        if v in builtins:
            return tuple(builtins[v])
        start, end = self.section(HIT_SHAPES)
        o = start + v - 4
        if v >= 0x80000000 or o < start or o + 4 > end:
            return ()
        return tuple(self.data[o:o + 4])

    def hit_points(self, move, builtins):
        """The points a move's hit shape holds for its active frames (section 9, after the 4 part bytes): one list
        of (x, y, z) per active frame (relative to the attacker's place, y down, the model turned half round), []
        for a kind whose layout is not known, None for no hit shape or a builtin one (computed in code)."""
        v = move.hit_shape
        if v == 0 or v in builtins or v >= 0x80000000 or not move.first_active:
            return None
        start, end = self.section(HIT_SHAPES)
        o = start + v - 4
        if o < start or o + HIT_POINTS_AT > end:
            return None
        kind = u16be(self.data, o + 4) & HIT_POINT_KIND
        if kind not in HIT_POINT_KINDS:
            return []
        lead, count = HIT_POINT_KINDS[kind]
        out = []
        for n in range(max(move.last_active - move.first_active + 1, 0)):
            at = o + HIT_POINTS_AT + lead + HIT_POINT * count * n
            if n == 0:          # the first frame also holds the lead's points (the line's first ends)
                at -= lead
                count_here = count + lead // HIT_POINT
            else:
                count_here = count
            if at < start or at + HIT_POINT * count_here > end:
                break
            out.append([hit_point(self.data, at + HIT_POINT * k) for k in range(count_here)])
        return out

    def borrowed(self, gid):
        """Section 5's bit of global id gid: the opponent's move of that id is played (a throw's victim)."""
        start, end = self.section(BORROWED)
        o = start + 2 * (gid // 16)
        return o + 2 <= end and bool(u16(self.data, o) >> (gid % 16) & 1)


# ------------------------------------------------------------------------------------------------ a fighter
Ref = collections.namedtuple('Ref', 'common index')         # a move: the common file's (common) or the fighter's own
Row = collections.namedtuple('Row', 'record group')         # a cancel record and the group it came from (or None)


class Fighter:
    """A fighter's moves as the program plays them: own (DFile), common (DFile of BNS 279), the program (exe.Exe),
    the fighter's select-grid cell (exe.who_applies), and optionally its animations (anim3.Animations) and its voice
    record (voice_record: exe.voice_lists' index; its moveset id when None).
    counts: Counter of the rows rows() left out and why."""

    def __init__(self, own, common, program, cell, animations=None, opponent_fid=None, voice_record=None):
        self.own, self.common, self.exe = own, common, program
        self.fid, self.cell, self.opponent_fid = own.fid, cell, opponent_fid
        # the voice table record the program reads his voices by (exe.voice_lists): not always his moveset id (Gon:
        # moveset 0x13, voice record 18 [user by ear: his gas move's shout 3 is his gas clip only by record 18])
        self.voice_record = own.fid if voice_record is None else voice_record
        self.animations = animations
        self.counts = collections.Counter()
        self._groups = {}
        self._sequences = {}
        self.builtins = X.hit_shape_builtins(program)

    # --- moves ---------------------------------------------------------------------------------------
    def file(self, ref):
        return self.common if ref.common else self.own

    def move(self, ref):
        return self.file(ref).moves[ref.index]

    def target(self, gid):
        """Global id -> Ref through the fighter's map (the common file's moves too), or None."""
        t = self.own.target(gid)
        return None if t is None else Ref(*t)

    def ids_of(self, ref):
        """The global ids the fighter's map gives the move."""
        if not ref.common:
            return self.own.ids_of(ref.index)
        return [g for g, v in enumerate(self.own.ids) if v == COMMON + ref.index]

    def refs(self):
        return [Ref(False, i) for i in range(len(self.own.moves))]

    # --- lists ---------------------------------------------------------------------------------------
    def who(self, record):
        """Whether the record's `who` holds for the fighter (None: it names the opponent, not known)."""
        return X.who_applies(record.who, self.fid, self.cell, self.opponent_fid)

    def group(self, k):
        if k not in self._groups:
            self._groups[k] = X.group(self.exe, k)
        return self._groups[k]

    def sequence(self, cmd):
        """exe.sequence of a cmd (cached)."""
        if cmd not in self._sequences:
            self._sequences[cmd] = X.sequence(self.exe, cmd)
        return self._sequences[cmd]

    def rows(self, ref, gated=True):
        """The rows of a move's cancel list as the fighter plays it: GROUP_CALL records replaced by their group's
        rows (Row.group = the group), the END row last; with gated, the rows whose `who` is false for the fighter
        (or names the opponent) left out and counted."""
        out = []
        for r in self.file(ref).cancels(self.move(ref).cancel):
            if r.cmd == X.GROUP_CALL:
                if gated and not self.who(r):
                    self.counts['group calls for other fighters'] += 1
                    continue
                for g in self.group(r.move):
                    if gated and not self.who(g):
                        self.counts['rows for other fighters' if self.who(g) is False else
                                    'rows naming the opponent'] += 1
                        continue
                    out.append(Row(g, r.move))
                continue
            if r.cmd != X.END and gated and not self.who(r):
                self.counts['rows for other fighters' if self.who(r) is False else 'rows naming the opponent'] += 1
                continue
            out.append(Row(r, None))
        return out

    def end_row(self, ref):
        """The END record of a move's list."""
        return self.file(ref).cancels(self.move(ref).cancel)[-1]

    def keeps_timeline(self, record):
        """Whether taking a cancel record starts its move at the record's start frame (the next clip goes on in the
        timeline) rather than at frame 1: its mode (ROW_MODE, mapped as the program maps it by the next move:
        HIT_MODES -> 0x0B into a move without a hit) is one of KEEP_MODES, and keeping TTT2's frame count lands
        nearer Tekken 3's start than frame 1 does: the start frame is above 1 and the window's first (an automatic
        or held-direction row fires on it; a press anywhere in the window, so a long window after it does not)."""
        st = record.start
        if st in (NO_START, 0, 1) or st != record.win_start:
            return False                    # from frame 1 either way / TTT2 keeps the frame the row fires on
        if record.cmd < X.END and record.cmd & BUTTONS and record.win_end - st >= st - 1:
            return False                    # a press late in a long window: frame 1 is nearer Tekken 3's start
        mode = record.flags & ROW_MODE
        t = self.target(record.move)
        if mode in HIT_MODES and (t is None or not self.move(t).first_active):
            mode = 0x0B
        return mode in KEEP_MODES

    def reaims(self, ref):
        """Whether the program keeps turning him to face the opponent while the move plays (no active frame, not
        a jump: see KEEP_AIM; a dash hops but lands in the move itself, its ground frame, and turns as it starts
        (0x8003FF28: the turn kind its rows give))."""
        x = self.move(ref)
        return not x.first_active and (not x.airborne_start or bool(x.ground_fall))

    def group_reaims(self, k):
        """Whether most of the moves whose lists call group k (his own and the common file's) keep re-aiming."""
        if not hasattr(self, '_group_callers'):
            self._group_callers = collections.defaultdict(list)
            for common, f in ((False, self.own), (True, self.common)):
                for i, m in enumerate(f.moves):
                    for r in f.cancels(m.cancel):
                        if r.cmd == X.END:
                            break
                        if r.cmd == X.GROUP_CALL:
                            self._group_callers[r.move].append(Ref(common, i))
        callers = self._group_callers.get(k, ())
        return 2 * sum(self.reaims(c) for c in callers) > len(callers)

    def faces_opponent(self, record, source=None, group=None):
        """Whether he faces the opponent as the record's attack starts although the row itself keeps the facing
        (mode KEEP_AIM): it is taken from a move that kept re-aiming (`source`, a Ref, or the callers of `group`)."""
        if record.cmd == X.END or record.flags & ROW_MODE != KEEP_AIM:
            return False
        t = self.target(record.move)
        if t is None or not self.move(t).first_active:
            return False
        if source is not None:
            return self.reaims(source)
        return group is not None and self.group_reaims(group)

    def jumps_aimed(self, record):
        """Whether the record starts a jump turned to the opponent: mode TURN_MODE into a move that leaves the ground
        with no active frame and does not land in itself (a jump: not a dash's hop)."""
        if record.cmd == X.END or record.flags & ROW_MODE != TURN_MODE:
            return False
        t = self.target(record.move)
        if t is None:
            return False
        x = self.move(t)
        return bool(x.airborne_start) and not x.first_active and not x.ground_fall

    # --- what a move does ----------------------------------------------------------------------------
    def hit_parts(self, ref):
        return self.file(ref).hit_parts(self.move(ref), self.builtins)

    def hit_points(self, ref):
        return self.file(ref).hit_points(self.move(ref), self.builtins)

    def sounds(self, ref):
        return self.file(ref).sounds(self.move(ref).sounds)

    def props(self, ref):
        return self.file(ref).props(self.move(ref).props)

    def reaction(self, ref):
        """The reaction record of a move's +0x32 (21 u16: exe.reaction), or None for 0."""
        v = self.move(ref).reaction
        return X.reaction(self.exe, v) if v else None

    def pushback(self, index):
        """The program's pushback curve a record's push field names: (frames, distance a frame, (PUSH_STEPS
        distances))."""
        a = PUSHBACKS + 2 * index
        return self.exe.u16(a), self.exe.s16(a + 2), tuple(self.exe.s16(a + 4 + 2 * k) for k in range(PUSH_STEPS))

    def push_mode(self, ref):
        """TTT2's push-sphere mode (move m_a8) for a move: its +0x30 as TTT2 reads it (PUSH_MODES)."""
        v = self.move(ref).hurt_mode
        mode = v & PUSH_MODE_MASK
        if mode > PUSH_MODE_LAST:
            return 0
        return v & ~PUSH_MODE_MASK | PUSH_MODES.get(mode, mode) if mode else v

    def voices(self, ref):
        """[(sound value, voice entry)] of a move's sound list (VOICE_TYPES; entries None when past the list)."""
        return [(v, X.voice_entry(self.exe, self.voice_record, v)) for v in self.sounds(ref) if v >> 12 in VOICE_TYPES]

    def throw_sequence(self, n):
        """Throw sequence n of the program (THROW_SEQUENCES): [(frame, kind, value)] up to its end; [] when the
        table's pointer is outside the program."""
        at = THROW_SEQUENCES + 4 * (n & SEQ_FRAME)
        if not self.exe.contains(at, 4):
            return []
        p, out = self.exe.u32(at), []
        for k in range(SEQ_LIMIT):
            if not self.exe.contains(p + 4 * k, 4):
                break
            w = self.exe.u32(p + 4 * k)
            if not w & SEQ_FRAME:
                break
            out.append((w & SEQ_FRAME, w >> SEQ_KIND_SHIFT & SEQ_KIND, w >> 16))
        return out

    def sequence_voices(self, ref):
        """[(frame, sound value, voice entry)] the throw sequences a move's sound list starts have him say (SEQ_OWN
        entries of a voice type, VOICE_TYPES; entries None when past the list: the program says nothing then)."""
        return [(f, v, X.voice_entry(self.exe, self.voice_record, v)) for s in self.sounds(ref)
                if s >> 12 == THROW_SEQUENCE
                for f, kind, v in self.throw_sequence(s) if kind == SEQ_OWN and v >> 12 in VOICE_TYPES]

    def anim_ref(self, ref):
        """The animation (anim3.AnimRef) a move plays; needs animations."""
        word = self.move(ref).anim
        return self.animations.ref(word | COMMON if ref.common else word)

    def transition(self, ref):
        """The move played when this one's animation ends (+0x10), or None."""
        return self.target(self.move(ref).transition)


# ------------------------------------------------------------------------------------------------ commands
def direction_set(cmd):
    """The numpad directions a plain cmd allows (empty: any)."""
    return frozenset(n for n in range(1, 10) if cmd >> (n + 4) & 1)


def notation(fighter, record):
    """A cancel record's input in Tekken notation (d/f+1, 1+2, 1|2 for "either", f,f for the dash; '' for an
    automatic row; standing directions b / N / f around a button left out)."""
    c = record.cmd
    if c == X.DASH:
        return 'f,f'
    if c == X.BACK_DASH:
        return 'b,b'
    if c >= X.END:
        s = fighter.sequence(c)
        if s is None:
            return 'seq%04x' % c
        return ','.join(_step_text(v) for v in s.steps if v != 5)
    ds, nib, any_of = direction_set(c), c & BUTTONS, bool(c & ANY_OF)
    if nib and ds in (frozenset([4, 5, 6]), frozenset([5])):
        d = ''
    elif not ds or len(ds) == 9:
        d = ''
    elif len(ds) == 1:
        d = DIRECTIONS[next(iter(ds))]
    else:
        d = '(' + '|'.join(DIRECTIONS[n] for n in sorted(ds)) + ')'
    if nib:
        b = ('|' if any_of and nib & (nib - 1) else '+').join(str(k + 1) for k in range(4) if nib >> k & 1)
        return d + '+' + b if d else b
    return d.upper() if any_of and d else d


def _step_text(v):
    d, b = X.step_direction(v), X.step_buttons(v) & BUTTONS
    s = DIRECTIONS.get(d, '?')
    if not b:
        return s
    bt = '+'.join(str(k + 1) for k in range(4) if b >> k & 1)
    return bt if d == 5 else s + '+' + bt


def automatic(record):
    """A row that needs no input: cmd 0x10 (fires inside its window) or the END."""
    return record.cmd == ANY_OF or record.cmd == X.END


def paths(fighter, starts, true_reqs=(0,), steps=6):
    """{Ref: (start gid, [cancel records taken])}: the fewest inputs (rows with a button, a dash or a sequence; a
    direction alone counts too) that reach each of the fighter's own moves from the moves of the global ids in
    `starts` (the first start costs 0, the others 1), automatic rows and END free, rows whose requirement is not in
    true_reqs skipped."""
    best = {}
    pq, order = [], 0
    for k, gid in enumerate(starts):
        t = fighter.target(gid)
        if t is not None:
            heapq.heappush(pq, (0 if k == 0 else 1, order, gid, t, ()))
            order += 1
    while pq:
        cost, _, gid, ref, path = heapq.heappop(pq)
        if ref in best:
            continue
        best[ref] = (gid, list(path))
        if cost > steps:
            continue
        for row in fighter.rows(ref):
            r = row.record
            if r.req not in true_reqs:
                continue
            t = fighter.target(r.move)
            if t is None or t in best:
                continue
            free = automatic(r) or (r.cmd < X.END and not r.cmd & BUTTONS and r.cmd & DIRECTION_BITS == 0)
            heapq.heappush(pq, (cost if free else cost + 1, order, gid, t, path if free else path + (r,)))
            order += 1
    return best
