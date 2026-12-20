"""The player's Tekken 3 program (SCES_012.37, a PS-X EXE), read by PlayStation RAM address, and the readers of the
tables in it that the moves use. The values are read from the player's own file at import time and never stored;
disc.py pins the file by its SHA-1, so the addresses below are fixed.

PS-X EXE: a 2048-byte header, then the program's image as it lies in RAM:
    +0x00   'PS-X EXE'
    +0x10   u32 pc0 (entry), +0x14 u32 gp0
    +0x18   u32 t_addr (RAM address of the image), +0x1C u32 t_size (its size; the file holds it from +0x800)
    +0x30   u32 stack address, +0x34 u32 stack size
    +0x4C   the licence region text
Addresses are PlayStation RAM addresses (0x80xxxxxx; KUSEG 0x00xxxxxx and KSEG1 0xA0xxxxxx name the same bytes and are
accepted too). Reading outside the loaded image raises ValueError.

The tables (where each is read by the program; [P] proven from the code that reads it and the data, [G] a guess):
    cancel records  12 bytes {u16 cmd, u8 who, u8 req, u16 param, u16 move id, u8 flags, u8 window start, u8 window
                end, u8 start frame}, in the movesets' section 0 and in the group table (Cancel, cancel())
    group table     GROUPS: GROUP_RECORDS cancel records; a moveset's cancel cmd GROUP_CALL runs the records from
                index `move id` on until GROUP_RETURN (groups(), group()) [P: 0x8002DE54]
    sequences       cmd 0xC00E.. and 0xC7FF..: pointers to {s16 frames, u16 steps.., 0}; cmds DASH / BACK_DASH have
                fixed ones (sequence(), sequences()) [P: 0x8002CD54, matcher 0x8002CA5C]
    reactions       REACTIONS: REACTION_COUNT records of 21 u16; a move's +0x32 below 0x1000 picks record v, else the
                21 u16 from REACTION_IDS + 2 * (v & 0xFFF) (reaction()); a move's +0x34 indexes REACTION_ALT {u16
                reaction (the same coding), u16 value} (reaction_alt()) [P: 0x8004453C; fields: REACTION_FIELDS]
    voice table     VOICES: per fighter id (fid) 24 bytes, the first a pointer to {s16 count[4] (sound types 2..5),
                u16 entries}; a move's sound value 0xT00N plays entry N of type T (voice_lists(), voice_entry())
                [P: 0x80040C78]
    hit shapes      HIT_SHAPE_KEYS: HIT_SHAPE_KEY_COUNT x {u16 key, u16 0, u32 pointer to 4 part bytes}; a move's +0x28
                equal to a key uses the builtin's parts, else the moveset's section 9 (hit_shape_builtins()) [P:
                0x8002CEF0, membership test 0x8002EB24]
    directions      DIRECTIONS: 2 x 9 u16 pad masks, the numpad directions 1..9 for facing side 0 / 1 (directions())
                [P: 0x8002C558]
    hurt radii      HURT_RADII: a pointer per select-grid cell to 8 u16 sphere radii (hurt_radii()) [P: 0x8003EC4C]
    select grid     SELECT_GRID: per select-screen cell 4 costume slots (0xFF none) (select_grid()) [P]
Not read: the builtin cameras (0x80098340; a move's camera id below 0x2B reads 8-byte records {u16 kind, u16, u32}
from there, at 8 * (id + 1 + step) [P: 0x800673CC]; their meaning is not decoded, and the port uses TTT2's cameras).
"""
import collections
import struct

HEADER = 0x800
MAGIC = b'PS-X EXE'


class Exe:
    """A PS-X EXE: pc0, gp0, load (RAM address of the image, without the segment bits), size (its length), region (the
    header's text). u8 / u16 / s16 / u32 / s32 / bytes / array read the image by RAM address (little-endian)."""

    def __init__(self, data):
        data = bytes(data)
        if len(data) < HEADER or data[:8] != MAGIC:
            raise ValueError('not a PS-X EXE')
        self.pc0, self.gp0, load, size = struct.unpack_from('<4I', data, 0x10)
        self.load = load & 0x1FFFFFFF
        self.image = data[HEADER:HEADER + size]
        self.size = len(self.image)
        self.region = data[0x4C:0x800].split(b'\0')[0].decode('latin1')

    def offset(self, addr, n=1):
        """The image offset of RAM address `addr` (n bytes must lie inside the image)."""
        o = (addr & 0x1FFFFFFF) - self.load
        if n < 0 or o < 0 or o + n > self.size:
            raise ValueError('address 0x%08X (%d bytes) is outside the program (0x%08X..0x%08X)'
                             % (addr, n, 0x80000000 | self.load, 0x80000000 | (self.load + self.size)))
        return o

    def contains(self, addr, n=1):
        try:
            self.offset(addr, n)
        except ValueError:
            return False
        return True

    def bytes(self, addr, n):
        o = self.offset(addr, n)
        return self.image[o:o + n]

    def u8(self, addr):
        return self.image[self.offset(addr, 1)]

    def u16(self, addr):
        return struct.unpack_from('<H', self.image, self.offset(addr, 2))[0]

    def s16(self, addr):
        return struct.unpack_from('<h', self.image, self.offset(addr, 2))[0]

    def u32(self, addr):
        return struct.unpack_from('<I', self.image, self.offset(addr, 4))[0]

    def s32(self, addr):
        return struct.unpack_from('<i', self.image, self.offset(addr, 4))[0]

    def array(self, fmt, addr, count):
        """`count` values of struct format `fmt` (one or more format characters, little-endian) from `addr`: a list
        of values for a single character, else a list of tuples."""
        f = '<' + fmt.lstrip('<>=!@')
        size = struct.calcsize(f)
        o = self.offset(addr, size * count)
        rows = list(struct.iter_unpack(f, self.image[o:o + size * count])) if count else []
        single = len(struct.unpack(f, bytes(size))) == 1
        return [r[0] for r in rows] if single else rows

    def cstring(self, addr, limit=256):
        """The NUL-ended text at `addr` (latin-1), at most `limit` bytes."""
        o = self.offset(addr, 1)
        end = self.image.find(b'\0', o, min(o + limit, self.size))
        return self.image[o:end if end >= 0 else min(o + limit, self.size)].decode('latin1')


# ------------------------------------------------------------------------------------------------- cancel records
# cmd [P]: below 0xC000 a plain command: bits 5..13 the allowed directions (bit 4 + n for numpad n, relative to the
# facing: directions()), bits 0..3 the buttons (1 LP, 2 RP, 4 LK, 8 RK), bit 4 "any of these buttons" (with no button:
# the direction alone); a button nibble without bit 4 is a chord (all held, one newly pressed); 0x10 alone fires by
# itself inside its window. From 0xC000: END (the list's end; its move id is the default next move), GROUP_CALL,
# GROUP_RETURN, DASH / BACK_DASH (tested by code; their steps in sequence()), the input sequences (sequence()).
# who [P]: 0 anyone; 1..0x17 own fid == who - 1; 0x18..0x2E own fid != who - 0x18; 0x2F..0x45 opponent's fid ==
# who - 0x2F; 0x46..0x5C own select-grid cell == who - 0x46; from 0x5D own cell != who - 0x5D [P-strong: the cell
# (player+0x18), not the character-table index; a moveset two cells share tells them apart this way].
# req, param: the requirement type and its parameter (the movesets' business). flags: low 6 bits a blend value [P],
# bits 6/7 two more switches [P: stored, meaning G]. Windows and the start frame (0xFF = the move's own) in frames [P].
END = 0xC000
DASH, BACK_DASH = 0xC001, 0xC002
GROUP_CALL, GROUP_RETURN = 0xC00C, 0xC00D
CANCEL = struct.Struct('<HBBHHBBBB')
Cancel = collections.namedtuple('Cancel', 'cmd who req param move flags win_start win_end start')


def cancel(data, offset=0):
    """The cancel record at data[offset:offset + 12] (Cancel)."""
    return Cancel(*CANCEL.unpack_from(data, offset))


def who_applies(who, fid, cell, opponent_fid=None):
    """Whether a cancel record's `who` holds for a fighter of id `fid` in select-grid cell `cell` (None when it tests
    the opponent and opponent_fid is None)."""
    if who == 0:
        return True
    if who < 0x18:
        return fid == who - 1
    if who < 0x2F:
        return fid != who - 0x18
    if who < 0x46:
        return None if opponent_fid is None else opponent_fid == who - 0x2F
    if who < 0x5D:
        return cell == who - 0x46
    return cell != who - 0x5D


GROUPS = 0x80017C78
GROUP_RECORDS = 672                     # up to 0x80019BF8 (the next table: the requirement switch's cases)


def group_table(exe):
    """All the group table's records ([Cancel], GROUP_RECORDS of them)."""
    data = exe.bytes(GROUPS, CANCEL.size * GROUP_RECORDS)
    return [cancel(data, CANCEL.size * k) for k in range(GROUP_RECORDS)]


def groups(exe):
    """{first record index: [Cancel]} for every group of the table (the first record and each one after a
    GROUP_RETURN start one; the records up to the GROUP_RETURN, which is left out)."""
    table = group_table(exe)
    out, start = {}, 0
    for k, r in enumerate(table):
        if r.cmd == GROUP_RETURN:
            out[start] = table[start:k]
            start = k + 1
    return out


def group(exe, k):
    """The records a GROUP_CALL with move id `k` runs: from record k up to the next GROUP_RETURN (left out)."""
    if not 0 <= k < GROUP_RECORDS:
        raise ValueError('no group record %d' % k)
    out = []
    for r in group_table(exe)[k:]:
        if r.cmd == GROUP_RETURN:
            return out
        out.append(r)
    raise ValueError('group %d has no end' % k)


# ------------------------------------------------------------------------------------------------- input sequences
# A sequence: s16 frames (the time the whole input may take; 0 for the dashes), then steps up to a 0: the low nibble
# a numpad direction (5 neutral), the high byte buttons (as a plain cmd's low byte: bits 0..3 buttons, bit 4 "any
# of"). The program matches the steps backwards from the last against its 60-entry input history [P].
SEQUENCE_TABLES = ((0xC00E, 0x80095498, 0x3F), (0xC7FF, 0x80095594, 0x29))     # (first cmd, pointer table, count)
FIXED_SEQUENCES = {DASH: 0x8001006C, BACK_DASH: 0x80010078}
SEQUENCE_STEPS = 64                                                             # the most steps read
Sequence = collections.namedtuple('Sequence', 'frames steps')


def sequence_address(exe, cmd):
    """Where cmd's sequence lies, or None when cmd names none."""
    if cmd in FIXED_SEQUENCES:
        return FIXED_SEQUENCES[cmd]
    for first, table, count in SEQUENCE_TABLES:
        if first <= cmd < first + count:
            return exe.u32(table + 4 * (cmd - first))
    return None


def sequence(exe, cmd):
    """cmd's input sequence (Sequence(frames, (steps..))), or None when cmd names none."""
    addr = sequence_address(exe, cmd)
    if addr is None:
        return None
    steps = []
    for k in range(SEQUENCE_STEPS):
        v = exe.u16(addr + 2 + 2 * k)
        if v == 0:
            return Sequence(exe.s16(addr), tuple(steps))
        steps.append(v)
    raise ValueError('the sequence of cmd 0x%04X at 0x%08X has no end' % (cmd, addr))


def sequences(exe):
    """{cmd: Sequence} for every cmd with a sequence (the dashes and both tables)."""
    cmds = list(FIXED_SEQUENCES) + [first + k for first, _, count in SEQUENCE_TABLES for k in range(count)]
    return {cmd: sequence(exe, cmd) for cmd in cmds}


def step_direction(step):
    """A sequence step's numpad direction (1..9; 5 neutral)."""
    return step & 0xF


def step_buttons(step):
    """A sequence step's buttons (bits 0..3; bit 4 "any of")."""
    return step >> 8


# ------------------------------------------------------------------------------------------------------- reactions
# A record: 21 u16. [P] that the record is what the victim reads (0x8004453C stores its address at player+0x1A8) and
# that ids are global move ids; the field order is a [G] strong pattern (lows differ between standing and crouching,
# highs not), named after TTT2's reaction fields. Values 14..20 are signed.
# Throw connects (+0x32 >= 0x1000) point into the id list, where only the first id is read as a record id: the move
# the victim plays (the thrower's move right after the connect, borrowed by the victim) [P: the throw pairs].
REACTIONS = 0x80010CE8
REACTION_COUNT = 633                    # up to 0x800174C2
REACTION_IDS = 0x800174C4               # 0x18C ids up to 0x800177DC; a window may run on into REACTION_ALT
REACTION_ALT = 0x800177DC
REACTION_ALT_COUNT = 58                 # the entries the movesets use (+0x34 up to 57)
FIXED_REACTION = 0x8001DEC0             # used instead when the victim's player+0xE7 is set [P code; when: G]
RECORD = 21
REACTION_FIELDS = ('standing', 'crouch', 'counter', 'crouch_counter', 'left', 'crouch_left', 'right',
                   'crouch_right', 'back', 'crouch_back', 'block', 'crouch_block', 'wall', 'down',
                   'push0', 'push1', 'push2', 'push3', 'push4', 'guard_push0', 'guard_push1')
SIGNED_FROM = 14


def reaction_address(v):
    """The address of the record a move's +0x32 value `v` picks."""
    if v & 0xF000:
        return REACTION_IDS + 2 * (v & 0xFFF)
    return REACTIONS + 2 * RECORD * v


def reaction(exe, v):
    """The record a move's +0x32 value `v` picks: 21 u16 as the program reads them."""
    if not v & 0xF000 and v >= REACTION_COUNT:
        raise ValueError('no reaction record %d' % v)
    return tuple(exe.array('H', reaction_address(v), RECORD))


def reactions(exe):
    """All REACTION_COUNT records ([21 u16])."""
    return [tuple(r) for r in exe.array('H' * RECORD, REACTIONS, REACTION_COUNT)]


def reaction_fields(record):
    """A record as {REACTION_FIELDS name: value} (ids unsigned, values 14..20 signed)."""
    return {name: (v - 0x10000 if k >= SIGNED_FROM and v >= 0x8000 else v)
            for k, (name, v) in enumerate(zip(REACTION_FIELDS, record))}


def reaction_alt(exe, k):
    """REACTION_ALT entry k: (reaction value, coded as +0x32; value [G])."""
    if not 0 <= k < REACTION_ALT_COUNT:
        raise ValueError('no alternative reaction %d' % k)
    return tuple(exe.array('HH', REACTION_ALT + 4 * k, 1)[0])


# ----------------------------------------------------------------------------------------------------------- voice
# Per fighter id (fid): 24 bytes, the first a pointer to {s16 count[4], u16 entries}: count[t - 2] entries for sound
# type t = 2, 3, 4, 5 in that order. A move's sound value v (type v >> 12, n = v & 0xFFF) plays entry n of its type,
# skipped when n is not below the count [P: 0x80040C78; indexed by fid, P-strong: the indices the movesets use fit
# the fid's record and not the select-grid cell's]. An entry's low 6 bits are the tone of the fighter's voice bank [P:
# every record's tones fit its fighter's bank]; its upper bits are not known [G: volume/priority]. Types: 2 = the
# moves' shouts [P], 3..5 played by code (hurt, KO, intro/win) [G]. The other five words of a record are not
# decoded.
VOICES = 0x8001AD54
VOICE_RECORD = 24
VOICE_RECORDS = 23                      # fids 0..0x14 and two more
VOICE_TYPES = (2, 3, 4, 5)


def voice_lists(exe, fid):
    """{type: [entries]} of fighter id `fid` (types 2..5)."""
    if not 0 <= fid < VOICE_RECORDS:
        raise ValueError('no voice record for fid %d' % fid)
    addr = exe.u32(VOICES + VOICE_RECORD * fid)
    counts = exe.array('h', addr, 4)
    if any(c < 0 or c > 256 for c in counts):
        raise ValueError('the voice record of fid %d has counts %s' % (fid, counts))
    entries = exe.array('H', addr + 8, sum(counts))
    out, k = {}, 0
    for t, c in zip(VOICE_TYPES, counts):
        out[t] = entries[k:k + c]
        k += c
    return out


def voice_entry(exe, fid, value):
    """The entry a move's sound value plays for fighter `fid`, or None (not a voice type, or past the list)."""
    t, n = value >> 12, value & 0xFFF
    if t not in VOICE_TYPES:
        return None
    found = voice_lists(exe, fid)[t]
    return found[n] if n < len(found) else None


def tone(entry):
    """The voice bank tone an entry plays."""
    return entry & 0x3F


# ------------------------------------------------------------------------------------------------------ hit shapes
# A move's +0x28: a key of this table -> its 4 part bytes; any other value from 0 to 0x7FFFFFFF an offset into the
# moveset's section 9 (record = section 9 + v - 4, the part bytes first); negative values are left as they are. Key 0
# gives [0, 0, 0, 0] (no part). The program asks "does part p hit" by looking for p among the 4 bytes. Parts below 22
# are the model's matrix slots [P-strong: limbs by geometry]; higher ones are virtual points the builtins name (a
# breath, a spin) [P: the moves that use them; where they lie G].
HIT_SHAPE_KEYS = 0x80017C10
HIT_SHAPE_KEY_COUNT = 13


def hit_shape_builtins(exe):
    """{key: (4 part bytes)} for the program's builtin hit shapes (key 0 and 0x7FF0..)."""
    out = {}
    for key, _, ptr in exe.array('HHI', HIT_SHAPE_KEYS, HIT_SHAPE_KEY_COUNT):
        out[key] = tuple(exe.bytes(ptr, 4))
    return out


# ------------------------------------------------------------------------------------------------------ directions
# 2 x 9 u16: the pad bits of numpad direction n (1 down-back .. 9 up-forward; 5 neutral = 0) when facing side 0 / 1.
# Pad bits: up 0x1000, right 0x2000, down 0x4000, left 0x8000 [P: the values].
DIRECTIONS = 0x80010738
PAD = {'up': 0x1000, 'right': 0x2000, 'down': 0x4000, 'left': 0x8000}


def directions(exe):
    """[[9 pad masks for numpad 1..9] facing side 0, [...] side 1]."""
    values = exe.array('H', DIRECTIONS, 18)
    return [values[:9], values[9:]]


# ----------------------------------------------------------------------------------------------------- hurt spheres
# Per select-grid cell a pointer to 8 u16 radii, set at player+0x330 (16-byte steps) each frame by the move's +0x30
# mode (low nibble; switch 0x8001A614): 0 the table's, with bits 4..11 of +0x30 zeroing spheres 0..7 (with bit 12 set
# only from the move's first active frame - 8 to its last); 1 spheres 0 and 3 from the table, the rest 1; 2 all 1;
# 3 all halved; 4 all 0; 5 spheres 0 and 3 halved, the rest 1; 6 sphere 0 + 60, 1..3 the table's, 4..7 set to 1;
# 7 all + 100; above 7 the table's [P: code 0x8003EC4C]. What each sphere covers [G].
HURT_RADII = 0x80096F28
HURT_CELLS = 22
HURT_SPHERES = 8


def hurt_radii(exe):
    """[8 radii] per select-grid cell."""
    return [exe.array('H', ptr, HURT_SPHERES) for ptr in exe.array('I', HURT_RADII, HURT_CELLS)]


# ------------------------------------------------------------------------------------------------------ select grid
SELECT_GRID = 0x8009588C
GRID_CELLS = 22
NO_SLOT = 0xFF


def select_grid(exe):
    """[[costume slots]] per select-screen cell (cells 0..21; the slots in order, none left out at the end)."""
    data = exe.bytes(SELECT_GRID, 4 * GRID_CELLS)
    return [[s for s in data[4 * k:4 * k + 4] if s != NO_SLOT] for k in range(GRID_CELLS)]
