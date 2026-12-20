"""Tekken 3 animations (the records of a moveset D file's section 6) -> per frame, the local rotation of every matrix
slot of the fighter's model (model3.py) and the root's translation.

The D file (moves3.py reads its moves): u8 0, u8 fid, u16 moves, then 15 u32 section offsets from the file's start
(an unused section = the file's end). Section 6 holds the animations back to back, each:
    u16 prefix          0 mostly (its meaning is open)
    u16 header          frames (low byte) | the kind of channel 0 (high byte)
    u8  kinds[48]       the kinds of channels 1..48
    s16 words[]         per channel, `kind` words (kind 0: none)
A move names its animation by the offset of the header word from the section's start; a word at or above COMMON
names the common file's (TEKKEN3.BNS 279: movement, reactions and the like) at word - COMMON. AnimRef names one either
way ('o025': the fighter's own 25th record, 'c148': the common file's 148th), Animations resolves a move's word.

A channel's value at frame f, doubled (s16; odd channels read their frames backwards: f' = frames - 1 - f):
    kind 0              0
    kind 1              d0
    kind 2              d0 + d1 f, the product >> 5 when the animation has 10 frames or more
    kind == frames      d[f], a table
    any other kind      a curve: key 0 = d0 on frame 0; each next word w moves the key by (w >> 5) << shift (the
                        channel's: Constants.shifts) and puts it (w & 31) + 1 frames after the key before; the last
                        key is on the last frame. Between keys k0 < k1 (the keys around them p_prev, p_k, p_next,
                        p_cur the one on k0), a uniform cubic B-spline in integers: u = round(128 t / (k1 - k0)),
                        t = f - k0, and value = p_cur + ((b0(u) (p_prev - p_cur) + b3(u) (p_next - p_cur) +
                        b2(u) (p_k - p_cur)) >> 16), the bases tabulated as round(65536 poly(u / 128)):
                        b0 = (1-x)^3/6, b3 = x^3/6, b2 = (-3x^3+3x^2+3x+1)/6; the first segment has no p_prev and
                        b2' = (-3x^3+3x^2+4x)/6, the last no p_next and b2' + b3 + 1/6 (all computed here)

The 49 channels of a frame -> the pose (the program's pose builder): channels 0..2 = the root's translation in the
GENERIC skeleton's units (the game scales it by the model's scale percent, model3.Model.scale_percent);
four IK targets (3 channels each: right hand, left hand, right foot, left foot) in the generic body's frame; four
swivel angles; ten Euler triples (x, y, z), each the local rotation R = Rz Ry Rx (16-bit angles: 65536 = 360
degrees) of a slot (root, torso, pelvis, head, both clavicles, hands and feet). The head's and the clavicles'
rotations are post-multiplied by a constant matrix. The upper/lower arms and legs come from a two-bone IK on a
generic skeleton (the same for every fighter: the program's numbers): torso and pelvis on the root, the clavicles
on the torso, each with its offset; a target in its limb's parent (clavicle or pelvis) frame, plus the limb root's
offset, gives the upper bone's frame (x towards the target, turned about it by the swivel) and the bend from the
generic lengths. So animations are shared between fighters (the common file) and only the root depends on size: a
fighter's own bone lengths change only where the mesh is drawn.

Every number of the program this needs (D1: read from the player's hash-pinned program, never stored) comes through
Constants.from_exe(exe): the curves' shifts, the Euler slots, the constant matrix and its slots, the generic
offsets, the IK limbs' channels and slots, and the IK's lengths. Those lengths are compiled into shift-and-add
multiplications (no immediates): evaluate() runs that straight-line code with an input of 1.

Written for this project from the files themselves (no third-party code).
"""
import collections
import math
import struct
from fractions import Fraction

import numpy as np

CHANNELS = 49                       # per frame: root (3), IK targets (4 x 3), swivels (4), Euler triples (10 x 3)
COMMON = 0x40000000                 # a move's animation word >= this: the common file's animation (word - COMMON)
SECTION = 6                         # the D file's section of animations
SECTIONS = 15                       # D file: u8 0, u8 fid, u16 moves, then 15 u32 section offsets
RECORD = 52                         # an animation record's fixed part: u16 prefix, u16 header, 48 kind bytes
TABLE_SHIFT_FROM = 10               # kind 2: the product is >> 5 from this many frames on
ROOT = 0                            # matrix slot of the root
MATRIX = 32                         # the program's matrix record (s16 3x3 4.12, pad, s32 x3): slot stride
ONE = 4096                          # 4.12 fixed point
TURN = 65536                        # 16-bit angles

# MIPS R3000 instruction fields the readers take numbers from (opcode, function)
OP_SPECIAL, OP_J, OP_ADDIU, OP_SLTI, OP_ORI, OP_LUI, OP_LH = 0x00, 0x02, 0x09, 0x0A, 0x0D, 0x0F, 0x21
FN_SLL, FN_SRL, FN_SRA, FN_ADDU, FN_SUBU, FN_OR = 0x00, 0x02, 0x03, 0x21, 0x23, 0x25

# where the program (SCES_012.37) keeps them: the pose builder at 0x8003AD00, the IK at 0x8003BC98, the channel
# decoder at 0x80038B24 (RAM addresses)
SHIFTS = 0x80096BEC                 # u8 per channel: the curve keys' shift
EULER_CHANNEL = 0x8003AD2C          # addiu: byte offset of the first Euler channel in the pose
EULER_COUNT = 0x8003AD60            # slti: Euler triples
EULER_SLOTS = 0x8001A330            # u8 per triple: its matrix slot
FIX = 0x80096E74                    # the constant matrix (s16 3x3, 4.12)
FIX_SLOTS = (0x8003AD74, 0x8003ADB4, 0x8003ADC8)     # addiu: slot * MATRIX of each slot it multiplies: the head,
                                                     # then clavicle A and B (their registers build the chain)
TORSO_SLOT = 0x8003ADF4             # addiu: the torso's slot * MATRIX
PELVIS_SLOT = 0x8003AE80            # addiu: the pelvis's
OFFSETS = 0x80096E94                # 8 x 3 s32: torso, clavicle A, clavicle B, pelvis (in their parent's frame),
                                    # then the limb roots: arm A, arm B, leg A, leg B (added to the local target)
LIMB_TARGETS = (0x8003AEA0, 0x8003AEC8, 0x8003AEF0, 0x8003AF18)    # addiu: byte offset of the target's channels
LIMB_SWIVELS = (0x8003AF40, 0x8003AF58, 0x8003AF70, 0x8003AF88)    # lh: byte offset of the swivel's channel
LIMB_SLOTS = (0x8003AF3C, 0x8003AF54, 0x8003AF6C, 0x8003AF84)      # addiu: upper slot * MATRIX (lower = the next)
LIMB_KINDS = (0x8003AF48, 0x8003AF60, 0x8003AF78, 0x8003AF90)      # the limb kind each passes: 1 = an arm, 0 = a leg
LIMB_PARENTS = (1, 2, 3, 3)         # the limbs' parents in the chain: clavicle A, clavicle B, pelvis, pelvis
# the IK's numbers per kind of limb: multipliers as (first, last instruction, input register, output register)
IK_CODE = {True: {'x2': (0x8003BF68, 0x8003BF80, 12, 2), 'c1': (0x8003BF8C, 0x8003BF98, 3, 3),
                  'c2': (0x8003BFA4, 0x8003BFC0, 5, 2), 's2': (0x8003C0F0, 0x8003C110, 2, 3),
                  'lo': 0x8003BF5C, 'hi': 0x8003BF54},
           False: {'x2': (0x8003C010, 0x8003C020, 12, 3), 'c1': (0x8003C02C, 0x8003C03C, 4, 2),
                   'c2': (0x8003C048, 0x8003C05C, 5, 2), 's2': (0x8003C120, 0x8003C130, 3, 2),
                   'lo': 0x8003BFCC, 'hi': 0x8003BFC4}}

# the generic skeleton's joints the IK hangs from: slot, parent (-1 the root, else an earlier joint), offset
Joint = collections.namedtuple('Joint', 'slot parent offset')
# a two-bone limb: its target's first channel, its swivel's channel, its parent joint (index into the chain), its
# upper and lower slots, arm (True) or leg, the limb root's offset (added to the target in the parent's frame)
Limb = collections.namedtuple('Limb', 'target swivel parent upper lower arm offset')
# the IK's numbers for one kind of limb: x2 = L1^2 - L2^2, c1 ~ 2^17 / (2 L1), c2 ~ 2^17 / (2 L2), s2 ~ 4096 L1 / L2,
# and the reach it bends in, lo <= d < hi (beyond: straight)
IkNumbers = collections.namedtuple('IkNumbers', 'x2 c1 c2 s2 lo hi')
# one frame's pose: local rotations {slot: 3x3}, the root's translation (generic units), the IK targets (limb order)
Pose = collections.namedtuple('Pose', 'local root targets')


# ------------------------------------------------------------------------------------------------ program reading
def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def immediate(exe, addr, opcode, signed=False):
    """The 16-bit immediate of the I-type instruction at `addr` of the program (an exe.Exe); ValueError when the
    instruction there is not `opcode` (another program, or a wrong address)."""
    w = exe.u32(addr)
    if w >> 26 != opcode:
        raise ValueError('the program has no instruction 0x%02X at 0x%08X (0x%08X)' % (opcode, addr, w))
    v = w & 0xFFFF
    return v - 0x10000 if signed and v & 0x8000 else v


def evaluate(exe, first, last, registers):
    """Runs the program's straight-line integer code from `first` to `last` (inclusive) on `registers` {number:
    value} -> the registers after it. Only shifts, adds and subtracts (and jumps, whose delay slot simply follows);
    anything else, or a register read before it is set, raises ValueError."""
    r = dict(registers)
    r[0] = 0

    def get(n, at):
        if n not in r:
            raise ValueError('0x%08X reads register %d, which the code before it does not set' % (at, n))
        return r[n]

    for at in range(first, last + 4, 4):
        w = exe.u32(at)
        op, rs, rt, rd, sa, fn = w >> 26, (w >> 21) & 31, (w >> 16) & 31, (w >> 11) & 31, (w >> 6) & 31, w & 63
        imm = w & 0xFFFF
        if op == OP_SPECIAL and fn in (FN_SLL, FN_SRL, FN_SRA):
            v = get(rt, at)
            v = v << sa if fn == FN_SLL else (v & 0xFFFFFFFF) >> sa if fn == FN_SRL else v >> sa
        elif op == OP_SPECIAL and fn in (FN_ADDU, FN_SUBU, FN_OR):
            a, b = get(rs, at), get(rt, at)
            v = a + b if fn == FN_ADDU else a - b if fn == FN_SUBU else (a | b)
        elif op == OP_ADDIU:
            v, rd = get(rs, at) + (imm - 0x10000 if imm & 0x8000 else imm), rt
        elif op == OP_ORI:
            v, rd = get(rs, at) | imm, rt
        elif op == OP_LUI:
            v, rd = imm << 16, rt
        elif op == OP_J:
            continue
        else:
            raise ValueError('0x%08X: instruction 0x%08X is not a shift, add or subtract' % (at, w))
        if rd:
            r[rd] = _s32(v)
    return r


def _multiplier(exe, code):
    first, last, src, dst = code
    return evaluate(exe, first, last, {src: 1})[dst]


def _slot(exe, addr, opcode=OP_ADDIU):
    v = immediate(exe, addr, opcode)
    if v % MATRIX:
        raise ValueError('0x%08X: %d is not a matrix slot offset' % (addr, v))
    return v // MATRIX


def _channel(exe, addr, opcode):
    v = immediate(exe, addr, opcode)
    if v % 2:
        raise ValueError('0x%08X: %d is not a channel offset' % (addr, v))
    return v // 2


class Constants:
    """The program's numbers the animations need (see the module's text); from_exe reads them from the player's
    program, tests make their own.
        shifts          per channel, the curve keys' shift (CHANNELS)
        euler_channel   the first Euler channel; euler_slots: the slot of each triple
        fix, fix_slots  the constant matrix (3x3 float) and the slots it post-multiplies
        chain           Joints of the generic skeleton (torso, clavicle A, clavicle B, pelvis)
        limbs           Limbs (arm A, arm B, leg A, leg B)
        ik              {True: IkNumbers of the arms, False: of the legs}"""

    def __init__(self, shifts, euler_channel, euler_slots, fix, fix_slots, chain, limbs, ik):
        self.shifts = tuple(shifts)
        if len(self.shifts) != CHANNELS:
            raise ValueError('%d channel shifts, not %d' % (len(self.shifts), CHANNELS))
        self.euler_channel = euler_channel
        self.euler_slots = tuple(euler_slots)
        self.fix = np.array(fix, float).reshape(3, 3)
        self.fix_slots = tuple(fix_slots)
        self.chain = tuple(Joint(j.slot, j.parent, tuple(j.offset)) for j in chain)
        self.limbs = tuple(Limb(*(tuple(lb[:6]) + (tuple(lb[6]),))) for lb in limbs)
        self.ik = dict(ik)

    @classmethod
    def from_exe(cls, exe):
        """The numbers from the player's program (an exe.Exe): ValueError when it is not the program they are pinned
        to (an instruction or value is not where it should be)."""
        shifts = exe.array('B', SHIFTS, CHANNELS)
        euler_channel = _channel(exe, EULER_CHANNEL, OP_ADDIU)
        euler_slots = exe.array('B', EULER_SLOTS, immediate(exe, EULER_COUNT, OP_SLTI))
        fix = np.array(exe.array('h', FIX, 9), float).reshape(3, 3) / ONE
        fix_slots = [_slot(exe, a) for a in FIX_SLOTS]
        offsets = exe.array('3i', OFFSETS, 8)
        chain = [Joint(_slot(exe, TORSO_SLOT), -1, offsets[0]), Joint(fix_slots[1], 0, offsets[1]),
                 Joint(fix_slots[2], 0, offsets[2]), Joint(_slot(exe, PELVIS_SLOT), -1, offsets[3])]
        limbs = []
        for i in range(4):
            upper = _slot(exe, LIMB_SLOTS[i])
            arm = evaluate(exe, LIMB_KINDS[i], LIMB_KINDS[i], {}).get(7)
            if arm not in (0, 1):
                raise ValueError('0x%08X does not say arm or leg' % LIMB_KINDS[i])
            limbs.append(Limb(_channel(exe, LIMB_TARGETS[i], OP_ADDIU), _channel(exe, LIMB_SWIVELS[i], OP_LH),
                              LIMB_PARENTS[i], upper, upper + 1, bool(arm), offsets[4 + i]))
        ik = {}
        for arm, code in IK_CODE.items():
            ik[arm] = IkNumbers(_multiplier(exe, code['x2']), _multiplier(exe, code['c1']),
                                _multiplier(exe, code['c2']), _multiplier(exe, code['s2']),
                                immediate(exe, code['lo'], OP_SLTI, True), immediate(exe, code['hi'], OP_SLTI, True))
        return cls(shifts, euler_channel, euler_slots, fix, fix_slots, chain, limbs, ik)


# ------------------------------------------------------------------------------------------------ channel decoding
def _rhu(num, den):
    """Round half up of the non-negative fraction num / den."""
    return (2 * num + den) // (2 * den)


def _basis(poly):
    return tuple(int(math.floor(poly(Fraction(u, 128)) * 65536 + Fraction(1, 2))) for u in range(129))


B0 = _basis(lambda x: (1 - x) ** 3 / 6)
B3 = _basis(lambda x: x ** 3 / 6)
B2 = _basis(lambda x: (-3 * x ** 3 + 3 * x ** 2 + 3 * x + 1) / 6)
B2_FIRST = _basis(lambda x: (-3 * x ** 3 + 3 * x ** 2 + 4 * x) / 6)
SIXTH = _rhu(65536, 6)              # the last segment's extra 1/6


def _s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def curve(words, f, frames, shift):
    """A curve channel's value (before doubling) at frame f: words = its s16 words (the first key, then one word per
    key), frames = the animation's, shift = the channel's."""
    last = frames - 1
    k0 = k = 0
    p_prev = p_cur = words[0]
    w = words[1]
    at = 2
    p_next = p_cur + ((w >> 5) << shift)
    gap = w & 31
    while True:
        k += gap + 1
        p_k = p_next
        if k == last:
            break
        if at >= len(words):
            raise ValueError('a curve whose keys end before its last frame')
        w = words[at]
        at += 1
        p_next = p_next + ((w >> 5) << shift)
        gap = w & 31
        if f - k > 0:
            k0, p_prev, p_cur = k, p_cur, p_k
            continue
        break
    t, seg = f - k0, k - k0
    u = 0 if t == 0 else _rhu(128 * t, seg)
    if k0 == 0:
        acc = B3[u] * (p_next - p_cur) + B2_FIRST[u] * (p_k - p_cur)
    elif k == last:
        acc = B0[u] * (p_prev - p_cur) + (B2_FIRST[u] + B3[u] + SIXTH) * (p_k - p_cur)
    else:
        acc = B0[u] * (p_prev - p_cur) + B3[u] * (p_next - p_cur) + B2[u] * (p_k - p_cur)
    return (_s32(acc) >> 16) + p_cur


class Anim:
    """One animation record of a D file's section 6 (see the module's text): frames, kinds (CHANNELS), words (per
    channel, its s16 words), prefix, at (the file offset of its prefix), ref (the offset of its header word from
    the section's start: what a move's animation word names), end (the file offset after it)."""

    def __init__(self, data, at, section, shifts):
        self.at = at
        self.ref = at + 2 - section
        self.prefix, header = struct.unpack_from('<HH', data, at)
        self.frames = header & 0xFF
        self.kinds = (header >> 8,) + tuple(data[at + 4:at + RECORD])
        self.shifts = shifts
        words, o = [], at + RECORD
        for k in self.kinds:
            words.append(struct.unpack_from('<%dh' % k, data, o))
            o += 2 * k
        self.words = words
        self.end = o

    def value(self, channel, f):
        """Channel `channel`'s value at frame f (clamped to the animation), doubled as the game does (s16)."""
        n, kind, w = self.frames, self.kinds[channel], self.words[channel]
        f = max(0, min(f, n - 1))
        if channel & 1:
            f = n - (f + 1)
        if kind == 0:
            v = 0
        elif kind == 1:
            v = w[0]
        elif kind == 2:
            product = w[1] * f
            if n >= TABLE_SHIFT_FROM:
                product >>= 5
            v = w[0] + product
        elif kind == n:
            v = w[f]
        else:
            v = curve(w, f, n, self.shifts[channel])
        return _s16(v * 2)

    def pose(self, f):
        """The CHANNELS values of frame f."""
        return [self.value(c, f) for c in range(CHANNELS)]

    def local(self, f, constants):
        """Frame f's Pose (pose_to_local)."""
        return pose_to_local(self.pose(f), constants)


def section(data, n):
    """(start, end) of section n of a D file."""
    offsets = struct.unpack_from('<%dI' % SECTIONS, data, 4)
    return offsets[n], (offsets[n + 1] if n + 1 < SECTIONS else len(data))


def records(data, constants):
    """A D file's animations (section 6), in their order: [Anim]. The section may end in padding shorter than a
    record."""
    start, end = section(data, SECTION)
    out, at = [], start
    while at + RECORD <= end:
        a = Anim(data, at, start, constants.shifts)
        if a.end > end:
            break
        out.append(a)
        at = a.end
    return out


class AnimRef(collections.namedtuple('AnimRef', 'common index')):
    """An animation a fighter's moves play: his own D file's record `index`, or (common) the common file's. key is
    a stable name: 'o025' / 'c148'."""
    __slots__ = ()

    @property
    def key(self):
        return ('c%03d' if self.common else 'o%03d') % self.index

    @classmethod
    def from_key(cls, key):
        if len(key) < 2 or key[0] not in 'oc' or not key[1:].isdigit():
            raise ValueError('not an animation key: %r' % key)
        return cls(key[0] == 'c', int(key[1:]))

    def __str__(self):
        return self.key


class Animations:
    """A fighter's animations: his own D file's (own) and the common file's (common), lists of Anim."""

    def __init__(self, own, common):
        self.own, self.common = list(own), list(common)
        self._index = ({a.ref: i for i, a in enumerate(self.own)}, {a.ref: i for i, a in enumerate(self.common)})

    def ref(self, word):
        """The AnimRef a move's animation word names (ValueError when no record starts there)."""
        common = word >= COMMON
        i = self._index[common].get(word - COMMON if common else word)
        if i is None:
            raise ValueError('no animation at 0x%X' % word)
        return AnimRef(common, i)

    def __getitem__(self, ref):
        return (self.common if ref.common else self.own)[ref.index]

    def refs(self):
        return [AnimRef(False, i) for i in range(len(self.own))] + [AnimRef(True, i) for i in range(len(self.common))]


# ------------------------------------------------------------------------------------------------ pose
def euler(ax, ay, az):
    """R = Rz Ry Rx of 16-bit angles (TURN = 360 degrees)."""
    x, y, z = (a * 2 * math.pi / TURN for a in (ax, ay, az))
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    return np.array([[cy * cz, sx * sy * cz - cx * sz, cx * sy * cz + sx * sz],
                     [cy * sz, sx * sy * sz + cx * cz, cx * sy * sz - sx * cz],
                     [-sy, sx * cy, cx * cy]])


def _rz(c, s):
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)


def _clamped(v):
    return v > ONE or v < -ONE


def ik(target, swivel, numbers, arm):
    """The two-bone IK -> (upper, lower) local rotations. target: in the limb root's frame (generic units, floats:
    rounded to integers as the program holds them); swivel: 16-bit angle; numbers: the limb kind's IkNumbers; arm:
    True for an arm (legs bend the other way). The program's integer steps, then floats; a target out of reach
    straightens the limb (and, nearer than numbers.lo or at the root, the lower bone keeps the identity, where the
    program would keep the last frame's)."""
    tx, ty, tz = (int(round(v)) for v in target)
    d2 = tx * tx + ty * ty + tz * tz
    if d2 == 0:
        return np.eye(3), np.eye(3)
    d = math.isqrt(d2)
    k = 0x400000 // d
    n = np.array([(tx * k) >> 10, (ty * k) >> 10, (tz * k) >> 10], float) / 4096.0
    nx, ny, nz = n
    if nx > -0.9999:
        u = np.array([-ny, 1 - ny * ny / (1 + nx), -ny * nz / (1 + nx)])
        v = np.array([-nz, -ny * nz / (1 + nx), 1 - nz * nz / (1 + nx)])
    else:
        u, v = np.array([0, -1, 0.]), np.array([0, 0, 1.])
    a = swivel * 2 * math.pi / TURN
    ca, sa = math.cos(a), math.sin(a)
    upper = np.stack([n, ca * u + sa * v, -sa * u + ca * v], 1)
    if d >= numbers.hi or d < numbers.lo:
        return upper, np.eye(3)
    x2 = (numbers.x2 * k) >> 11
    c1 = (numbers.c1 * ((d << 11) + x2)) >> 16
    c2 = (numbers.c2 * ((d << 11) - x2)) >> 16
    if _clamped(c1):
        c1, s1 = max(-ONE, min(ONE, c1)), 0
    else:
        s1 = math.isqrt(ONE * ONE - c1 * c1)
        if not arm:
            s1 = -s1
    upper = upper @ _rz(c1 / 4096.0, s1 / 4096.0)
    if _clamped(c2):
        c2, s2 = max(-ONE, min(ONE, c2)), 0
    else:
        s2 = ((-s1) * numbers.s2) >> 12
    c = int((c1 * c2 + s1 * s2) / 4096)
    s = int((-s1 * c2 + c1 * s2) / 4096)
    return upper, _rz(c / 4096.0, s / 4096.0)


def pose_to_local(channels, constants):
    """One frame's CHANNELS values -> Pose(local {slot: 3x3}, root (generic units), targets [limb order])."""
    c = constants
    local = {}
    for i, m in enumerate(c.euler_slots):
        ch = c.euler_channel + 3 * i
        local[m] = euler(channels[ch], channels[ch + 1], channels[ch + 2])
    for m in c.fix_slots:
        local[m] = local[m] @ c.fix
    root_t = np.array(channels[0:3], float)
    root = (local[ROOT], root_t)
    frames = []
    for j in c.chain:
        rp, tp = root if j.parent < 0 else frames[j.parent]
        frames.append((rp @ local[j.slot], rp @ np.array(j.offset, float) + tp))
    targets = []
    for limb in c.limbs:
        rp, tp = frames[limb.parent]
        target = np.array(channels[limb.target:limb.target + 3], float)
        in_limb = rp.T @ (target - tp) + np.array(limb.offset, float)
        local[limb.upper], local[limb.lower] = ik(in_limb, channels[limb.swivel], c.ik[limb.arm], limb.arm)
        targets.append(target)
    return Pose(local, root_t, targets)
