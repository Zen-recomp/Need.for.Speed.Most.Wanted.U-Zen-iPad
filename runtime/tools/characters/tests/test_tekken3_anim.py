"""Unit tests of ttt2char.tekken3.anim3 (Tekken 3 animations) on made-up data: animation records of every channel kind
written here as a D file lays them out, a two-bone IK on made-up limb lengths, poses through a made-up generic
skeleton, and a made-up PS-X program holding the numbers where Constants.from_exe looks for them (no game files and
none of the game's numbers needed).

    python3 -m unittest tools/characters/tests/test_tekken3_anim.py
"""
import os
import struct
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.tekken3 import anim3  # noqa: E402
from ttt2char.tekken3.exe import Exe  # noqa: E402


# ------------------------------------------------------------------------------------------------ a made-up program
class FakeProgram:
    """A PS-X EXE image to put words and bytes in by RAM address; exe() -> an exe.Exe of it."""
    LOAD = 0x80010000

    def __init__(self, size=0x90000):
        self.image = bytearray(size)

    def put(self, addr, data):
        o = addr - self.LOAD
        self.image[o:o + len(data)] = data

    def word(self, addr, w):
        self.put(addr, struct.pack('<I', w & 0xFFFFFFFF))

    def i_type(self, addr, op, rs, rt, imm):
        self.word(addr, op << 26 | rs << 21 | rt << 16 | (imm & 0xFFFF))

    def r_type(self, addr, fn, rs=0, rt=0, rd=0, sa=0):
        self.word(addr, rs << 21 | rt << 16 | rd << 11 | sa << 6 | fn)

    def chain(self, first, last, src, dst, steps):
        """Writes straight-line code from `first` multiplying register src into dst: steps = [('sll', k) | ('addu',)
        | ('subu',) | ('j',)] (acc = acc << k, acc + src, acc - src; the first sll reads src), nops up to `last`.
        acc is dst, or a scratch register moved to dst at the end when src is dst."""
        at, started = first, False
        acc = 24 if src == dst else dst
        for step in steps + ([('move',)] if acc != dst else []):
            if step[0] == 'sll':
                self.r_type(at, anim3.FN_SLL, rt=acc if started else src, rd=acc, sa=step[1])
                started = True
            elif step[0] in ('addu', 'subu'):
                self.r_type(at, anim3.FN_ADDU if step[0] == 'addu' else anim3.FN_SUBU, rs=acc, rt=src, rd=acc)
            elif step[0] == 'move':
                self.r_type(at, anim3.FN_ADDU, rs=acc, rt=0, rd=dst)
            else:
                self.word(at, anim3.OP_J << 26 | 0x3BDC0)
            at += 4
        while at <= last:
            self.word(at, 0)                    # nop (sll $0, $0, 0)
            at += 4
        if at > last + 4:
            raise ValueError('chain too long')

    def exe(self):
        header = bytearray(0x800)
        header[:8] = b'PS-X EXE'
        struct.pack_into('<4I', header, 0x10, self.LOAD, 0, self.LOAD, len(self.image))
        header[0x4C:0x4C + 9] = b'test area'
        return Exe(bytes(header) + bytes(self.image))


# ------------------------------------------------------------------------------------------------ made-up numbers
def ik_numbers(l1, l2):
    """IkNumbers of a limb with these generic lengths (how the program's are made)."""
    return anim3.IkNumbers(l1 * l1 - l2 * l2, round(131072 / (2.0 * l1)), round(131072 / (2.0 * l2)),
                           round(4096.0 * l1 / l2), l1 - l2 + 1, l1 + l2)


ARM, LEG = ik_numbers(300, 200), ik_numbers(400, 380)
SHIFTS = [2] * 20 + [4] * 29
# a made-up skeleton: root 0, torso 1, clavicles 2/3, pelvis 4, head 5, hands 6/7, feet 8/9; IK slots 10..17
EULER_SLOTS = (0, 1, 4, 5, 2, 3, 6, 7, 8, 9)
FIX = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)
CHAIN = (anim3.Joint(1, -1, (0, -300, 0)), anim3.Joint(2, 0, (0, -200, 60)), anim3.Joint(3, 0, (0, -200, -60)),
         anim3.Joint(4, -1, (0, 0, 0)))
LIMBS = (anim3.Limb(3, 15, 1, 10, 11, True, (-50, 0, 0)), anim3.Limb(6, 16, 2, 12, 13, True, (-50, 0, 0)),
         anim3.Limb(9, 17, 3, 14, 15, False, (-40, 0, 80)), anim3.Limb(12, 18, 3, 16, 17, False, (-40, 0, -80)))


def constants():
    return anim3.Constants(SHIFTS, 19, EULER_SLOTS, FIX, (5, 2, 3), CHAIN, LIMBS, {True: ARM, False: LEG})


# ------------------------------------------------------------------------------------------------ D files
def record(frames, channels, prefix=0):
    """An animation record: channels = {channel: (kind, [s16 words])} (others kind 0)."""
    kinds = [channels.get(c, (0, []))[0] for c in range(anim3.CHANNELS)]
    out = struct.pack('<HH', prefix, frames | kinds[0] << 8) + bytes(kinds[1:])
    for c in range(anim3.CHANNELS):
        kind, words = channels.get(c, (0, []))
        assert len(words) == kind
        out += struct.pack('<%dh' % kind, *words)
    return out


def d_file(records_, pad=2, fid=0x21):
    """A D file whose section 6 holds the records (+ `pad` bytes); the other sections empty."""
    head = 4 + 4 * anim3.SECTIONS
    sec6 = b''.join(records_) + bytes(pad)
    offsets = [head] * (anim3.SECTION + 1) + [head + len(sec6)] * (anim3.SECTIONS - anim3.SECTION - 1)
    return struct.pack('<BBH', 0, fid, 0) + struct.pack('<%dI' % anim3.SECTIONS, *offsets) + sec6


def key_word(delta, gap, shift):
    """A curve word moving the key by `delta` (a multiple of 1 << shift) and placing it gap + 1 frames on."""
    assert delta % (1 << shift) == 0 and 0 <= gap < 32
    w = ((delta >> shift) << 5 | gap) & 0xFFFF
    return w - 0x10000 if w & 0x8000 else w


class Decoding(unittest.TestCase):
    """Channel kinds, mirrored odd channels, doubling, curves against values worked out by hand."""

    def setUp(self):
        self.c = constants()
        table = list(range(-30, 30, 5))                              # 12 frames
        self.long = record(12, {
            0: (1, [7]),                                             # constant
            1: (12, table),                                          # odd channel, a table: read backwards
            2: (2, [5, 64]),                                         # linear, 12 frames: (64 f) >> 5
            4: (3, [100, key_word(128, 5, 2), key_word(-64, 4, 2)]),   # curve: keys at 0, 6, 11
            5: (1, [20000]),                                         # doubled past s16
            30: (2, [3, -40]),                                       # linear with a negative slope
        })
        self.short = record(5, {2: (2, [5, 3]), 3: (2, [0, 10])})     # 5 frames: no >> 5; odd: backwards
        self.data = d_file([self.long, self.short])
        self.table = table

    def test_records_and_refs(self):
        anims = anim3.records(self.data, self.c)
        self.assertEqual(len(anims), 2)
        start = 4 + 4 * anim3.SECTIONS
        self.assertEqual([a.at for a in anims], [start, start + len(self.long)])
        self.assertEqual([a.ref for a in anims], [2, 2 + len(self.long)])
        self.assertEqual([a.frames for a in anims], [12, 5])
        self.assertEqual(anims[1].end, start + len(self.long) + len(self.short))

    def test_kinds(self):
        a, b = anim3.records(self.data, self.c)
        for f in range(12):
            self.assertEqual(a.value(0, f), 14)
            self.assertEqual(a.value(1, f), 2 * self.table[11 - f])
            self.assertEqual(a.value(2, f), 2 * (5 + ((64 * f) >> 5)))
            self.assertEqual(a.value(3, f), 0)
            self.assertEqual(a.value(5, f), 40000 - 65536)
            self.assertEqual(a.value(30, f), 2 * (3 + ((-40 * f) >> 5)))
        for f in range(5):
            self.assertEqual(b.value(2, f), 2 * (5 + 3 * f))
            self.assertEqual(b.value(3, f), 2 * (10 * (4 - f)))
        self.assertEqual(a.value(0, 99), 14)                         # frames clamp
        self.assertEqual(a.value(2, -3), 10)
        self.assertEqual(len(a.pose(0)), anim3.CHANNELS)

    def test_curve_by_hand(self):
        a = anim3.records(self.data, self.c)[0]
        # keys 100 (f0), 228 (f6), 164 (f11); shift 2
        # f0: u = 0 -> 100
        self.assertEqual(a.value(4, 0), 200)
        # f3: first segment, u = round(128 * 3 / 6) = 64: b3 = round(65536 / 48) = 1365,
        # b2' = round(65536 * 2.375 / 6) = 25941: (1365 * 64 + 25941 * 128) >> 16 = 51 -> 151
        self.assertEqual(a.value(4, 3), 2 * 151)
        # f6: still the first segment, at its end (u = 128): b3 = 10923, b2' = round(65536 * 4 / 6) = 43691:
        # (10923 * 64 + 43691 * 128) >> 16 = 96 -> 196 (a B-spline passes near its keys, not through them)
        self.assertEqual(a.value(4, 6), 2 * (100 + 96))
        # f11: last segment, u = 128: b2' + b3 + 1/6 = 43691 + 10923 + 10923 = 65537: (65537 * -64) >> 16 = -65
        self.assertEqual(a.value(4, 11), 2 * (228 - 65))
        self.assertEqual(anim3.SIXTH, 10923)
        self.assertEqual((anim3.B3[64], anim3.B2_FIRST[64], anim3.B0[0], anim3.B2[0], anim3.B2_FIRST[128]),
                         (1365, 25941, 10923, 10923, 43691))

    def test_curve_middle_segment(self):
        # keys 0 (f0), 32 (f4), 64 (f8), 0 (f12); frame 6 lies in the middle segment (4..8), u = 64:
        # b0 = b3 = 1365, b2 = round(65536 * 23 / 48) = 31403: (1365 * -32 + 1365 * -32 + 31403 * 32) >> 16 = 14
        words = [0, key_word(32, 3, 1), key_word(32, 3, 1), key_word(-64, 3, 1)]
        self.assertEqual(anim3.B2[64], 31403)
        self.assertEqual(anim3.curve(words, 6, 13, 1), 32 + 14)

    def test_padding_ends_the_list(self):
        anims = anim3.records(d_file([self.long], pad=40), self.c)
        self.assertEqual(len(anims), 1)


class Refs(unittest.TestCase):

    def test_keys(self):
        self.assertEqual(anim3.AnimRef(False, 25).key, 'o025')
        self.assertEqual(str(anim3.AnimRef(True, 148)), 'c148')
        self.assertEqual(anim3.AnimRef.from_key('c007'), anim3.AnimRef(True, 7))
        self.assertEqual(anim3.AnimRef.from_key('o1234'), anim3.AnimRef(False, 1234))
        for bad in ('x001', 'o', 'oo1', ''):
            with self.assertRaises(ValueError):
                anim3.AnimRef.from_key(bad)

    def test_move_words(self):
        c = constants()
        own = anim3.records(d_file([record(3, {}), record(4, {0: (1, [1])})]), c)
        common = anim3.records(d_file([record(2, {})] * 3), c)
        lib = anim3.Animations(own, common)
        self.assertEqual(lib.ref(own[1].ref), anim3.AnimRef(False, 1))
        self.assertEqual(lib.ref(anim3.COMMON + common[2].ref), anim3.AnimRef(True, 2))
        self.assertIs(lib[anim3.AnimRef(False, 1)], own[1])
        self.assertEqual([r.key for r in lib.refs()], ['o000', 'o001', 'c000', 'c001', 'c002'])
        with self.assertRaises(ValueError):
            lib.ref(own[1].ref + 2)


# ------------------------------------------------------------------------------------------------ IK and poses
def reach(upper, lower, l1, l2):
    """Where a limb of lengths l1, l2 ends with these local rotations (bones along x)."""
    return upper @ np.array([l1, 0, 0.]) + upper @ lower @ np.array([l2, 0, 0.])


class Ik(unittest.TestCase):

    def test_reaches_targets(self):
        for target in ((450, 0, 0), (200, 150, -100), (-120, 260, 90), (0, 0, -300), (380, -200, 40)):
            for swivel in (0, 0x2000, -0x3000):
                up, lo = anim3.ik(np.array(target, float), swivel, ARM, True)
                self.assertLess(np.linalg.norm(reach(up, lo, 300, 200) - target), 6.0, (target, swivel))
                up, lo = anim3.ik(np.array(target, float), swivel, LEG, False)
                self.assertLess(np.linalg.norm(reach(up, lo, 400, 380) - target), 6.0, (target, swivel))

    def test_legs_bend_the_other_way(self):
        both = anim3.IkNumbers(*ARM)
        target = np.array([300.0, 100.0, 50.0])
        n = target / np.linalg.norm(target)
        ua, _ = anim3.ik(target, 0x1000, both, True)
        ul, _ = anim3.ik(target, 0x1000, both, False)
        ea, el = ua @ [300, 0, 0.], ul @ [300, 0, 0.]
        pa, pl = ea - (ea @ n) * n, el - (el @ n) * n                 # the elbows off the line to the target
        self.assertGreater(np.linalg.norm(pa), 50)
        self.assertLess(np.linalg.norm(pa + pl), 3.0)

    def test_swivel_turns_about_the_target(self):
        target = np.array([0.0, 340.0, 0.0])
        u0, _ = anim3.ik(target, 0, ARM, True)
        u1, _ = anim3.ik(target, 0x4000, ARM, True)
        e0, e1 = u0 @ [300, 0, 0.], u1 @ [300, 0, 0.]
        n = target / np.linalg.norm(target)
        self.assertAlmostEqual(e0 @ n, e1 @ n, delta=1.0)
        self.assertAlmostEqual(np.cross(e0 - (e0 @ n) * n, e1 - (e1 @ n) * n) @ n,
                               np.linalg.norm(e0 - (e0 @ n) * n) ** 2, delta=300.0)

    def test_out_of_reach_straight(self):
        up, lo = anim3.ik(np.array([0.0, 0.0, 900.0]), 0, ARM, True)
        np.testing.assert_array_equal(lo, np.eye(3))
        np.testing.assert_allclose(up[:, 0], [0, 0, 1], atol=1e-3)
        up, lo = anim3.ik(np.zeros(3), 0, ARM, True)
        np.testing.assert_array_equal(up, np.eye(3))
        np.testing.assert_array_equal(lo, np.eye(3))


class Poses(unittest.TestCase):

    def test_euler(self):
        np.testing.assert_allclose(anim3.euler(0x4000, 0, 0), [[1, 0, 0], [0, 0, -1], [0, 1, 0]], atol=1e-12)
        np.testing.assert_allclose(anim3.euler(0, 0x4000, 0), [[0, 0, 1], [0, 1, 0], [-1, 0, 0]], atol=1e-12)
        a, b, c = 0x1234, -0x2345, 0x3456
        rx, ry, rz = anim3.euler(a, 0, 0), anim3.euler(0, b, 0), anim3.euler(0, 0, c)
        np.testing.assert_allclose(anim3.euler(a, b, c), rz @ ry @ rx, atol=1e-12)

    def test_pose_to_local(self):
        c = constants()
        ch = [0] * anim3.CHANNELS
        ch[0:3] = [10, -500, 20]                                    # root
        ch[19 + 3 * 3] = 0x4000                                     # triple 3 = slot 5 (fixed): x 90 degrees
        ch[19 + 3 * 1] = 0x1000                                     # torso x 22.5 degrees
        # arm A's target: the clavicle A frame's origin is root + torso R (0, -300, 0) + torso R R2 (0, -200, 60)
        torso = anim3.euler(0x1000, 0, 0)
        clav = torso @ FIX                                          # slot 2 is fixed too
        origin = torso @ np.array([0, -200, 60.]) + (np.array([0, -300, 0.]) + np.array([10, -500, 20.]))
        want = np.array([250.0, 120.0, -40.0])                      # in the limb root's frame
        target = origin + clav @ (want - np.array([-50, 0, 0.]))
        ch[3:6] = [int(round(v)) for v in target]
        ch[15] = 0x0800
        pose = anim3.pose_to_local(ch, c)
        np.testing.assert_array_equal(pose.root, [10, -500, 20])
        np.testing.assert_allclose(pose.local[5], anim3.euler(0x4000, 0, 0) @ FIX)
        np.testing.assert_allclose(pose.local[1], torso)
        np.testing.assert_allclose(pose.local[2], FIX)
        self.assertEqual(sorted(pose.local), list(range(18)))
        exact = clav.T @ (np.array(ch[3:6], float) - origin) + np.array([-50, 0, 0.])
        up, lo = anim3.ik(exact, 0x0800, ARM, True)
        np.testing.assert_allclose(pose.local[10], up, atol=1e-12)
        np.testing.assert_allclose(pose.local[11], lo, atol=1e-12)
        self.assertLess(np.linalg.norm(reach(pose.local[10], pose.local[11], 300, 200) - want), 6.0)
        np.testing.assert_array_equal(pose.targets[0], ch[3:6])


# ------------------------------------------------------------------------------------------------ reading the program
def fake_program(c, arm_steps, leg_steps):
    """A program holding constants c (and IK multipliers made by the given chains) where from_exe looks."""
    p = FakeProgram()
    p.put(anim3.SHIFTS, bytes(c.shifts))
    p.i_type(anim3.EULER_CHANNEL, anim3.OP_ADDIU, 21, 16, 2 * c.euler_channel)
    p.i_type(anim3.EULER_COUNT, anim3.OP_SLTI, 17, 2, len(c.euler_slots))
    p.put(anim3.EULER_SLOTS, bytes(c.euler_slots))
    p.put(anim3.FIX, struct.pack('<9h', *(int(v * 4096) for v in c.fix.ravel())))
    for at, slot in zip(anim3.FIX_SLOTS, c.fix_slots):
        p.i_type(at, anim3.OP_ADDIU, 20, 4, slot * anim3.MATRIX)
    p.i_type(anim3.TORSO_SLOT, anim3.OP_ADDIU, 20, 5, c.chain[0].slot * anim3.MATRIX)
    p.i_type(anim3.PELVIS_SLOT, anim3.OP_ADDIU, 20, 5, c.chain[3].slot * anim3.MATRIX)
    offsets = [j.offset for j in c.chain] + [lb.offset for lb in c.limbs]
    p.put(anim3.OFFSETS, b''.join(struct.pack('<3i', *o) for o in offsets))
    for i, lb in enumerate(c.limbs):
        p.i_type(anim3.LIMB_TARGETS[i], anim3.OP_ADDIU, 21, 4, 2 * lb.target)
        p.i_type(anim3.LIMB_SWIVELS[i], anim3.OP_LH, 21, 5, 2 * lb.swivel)
        p.i_type(anim3.LIMB_SLOTS[i], anim3.OP_ADDIU, 20, 6, lb.upper * anim3.MATRIX)
        if lb.arm:
            p.i_type(anim3.LIMB_KINDS[i], anim3.OP_ADDIU, 0, 7, 1)
        else:
            p.r_type(anim3.LIMB_KINDS[i], anim3.FN_ADDU, rd=7)       # move $a3, $zero
    for arm, steps in ((True, arm_steps), (False, leg_steps)):
        code = anim3.IK_CODE[arm]
        for name in ('x2', 'c1', 'c2', 's2'):
            p.chain(*code[name], steps[name])
        p.i_type(code['lo'], anim3.OP_SLTI, 11, 2, c.ik[arm].lo)
        p.i_type(code['hi'], anim3.OP_SLTI, 11, 2, c.ik[arm].hi)
    return p


class FromProgram(unittest.TestCase):
    # multipliers as the compiler writes them: ((x << a) +- x) << b ...
    ARM_STEPS = {'x2': [('sll', 3), ('addu',), ('sll', 2)],                      # 36
                 'c1': [('sll', 4), ('subu',)],                                   # 15
                 'c2': [('sll', 2), ('addu',), ('j',), ('sll', 3)],               # 40 (a jump inside)
                 's2': [('sll', 5), ('addu',), ('sll', 1), ('addu',)]}            # 67
    LEG_STEPS = {'x2': [('sll', 1), ('addu',)],                                   # 3
                 'c1': [('sll', 3), ('subu',), ('sll', 1)],                       # 14
                 'c2': [('sll', 6)],                                              # 64
                 's2': [('sll', 2), ('addu',), ('sll', 2), ('subu',)]}            # 19

    def test_round_trip(self):
        c = constants()
        c.ik = {True: anim3.IkNumbers(36, 15, 40, 67, ARM.lo, ARM.hi),
                False: anim3.IkNumbers(3, 14, 64, 19, LEG.lo, LEG.hi)}
        got = anim3.Constants.from_exe(fake_program(c, self.ARM_STEPS, self.LEG_STEPS).exe())
        self.assertEqual(got.shifts, c.shifts)
        self.assertEqual(got.euler_channel, c.euler_channel)
        self.assertEqual(got.euler_slots, c.euler_slots)
        np.testing.assert_array_equal(got.fix, c.fix)
        self.assertEqual(got.fix_slots, c.fix_slots)
        self.assertEqual(got.chain, c.chain)
        self.assertEqual(got.limbs, c.limbs)
        self.assertEqual(got.ik, c.ik)

    def test_wrong_program(self):
        c = constants()
        p = fake_program(c, self.ARM_STEPS, self.LEG_STEPS)
        p.i_type(anim3.EULER_COUNT, anim3.OP_ADDIU, 17, 2, 10)        # not a slti
        with self.assertRaises(ValueError):
            anim3.Constants.from_exe(p.exe())
        p = fake_program(c, self.ARM_STEPS, self.LEG_STEPS)
        p.word(anim3.IK_CODE[True]['c1'][0], 0x00851018)               # mult: not straight-line arithmetic
        with self.assertRaises(ValueError):
            anim3.Constants.from_exe(p.exe())

    def test_evaluate(self):
        p = FakeProgram()
        p.chain(0x80020000, 0x80020010, 4, 2, [('sll', 2), ('subu',), ('sll', 1)])  # ((x << 2) - x) << 1 = 6x
        self.assertEqual(anim3.evaluate(p.exe(), 0x80020000, 0x80020010, {4: 7})[2], 42)
        p.r_type(0x80020020, anim3.FN_ADDU, rs=9, rt=4, rd=2)
        with self.assertRaises(ValueError):                                         # $t1 was never set
            anim3.evaluate(p.exe(), 0x80020020, 0x80020020, {4: 1})


if __name__ == '__main__':
    unittest.main()
