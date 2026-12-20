"""Unit tests of ttt2char.tekken3.moves3 (Tekken 3 movesets) on made-up data: a D file and a common file written here
as the format lays them out, and a made-up PS-X program holding cancel groups, input sequences and hit shapes where
exe.py looks for them (no game files and none of the game's numbers needed).

    python3 -m unittest tools/characters/tests/test_tekken3_moves.py
"""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.tekken3 import exe as X  # noqa: E402
from ttt2char.tekken3 import moves3  # noqa: E402
from ttt2char.tekken3.moves3 import Ref  # noqa: E402


# ------------------------------------------------------------------------------------------------ made-up data
class FakeProgram:
    """A PS-X EXE image to put bytes in by RAM address; exe() -> an exe.Exe of it."""
    LOAD = 0x80010000

    def __init__(self, size=0x86000):
        self.image = bytearray(size)
        self.free = 0x80060000                   # where put_data places what tables point at

    def put(self, addr, data):
        o = addr - self.LOAD
        self.image[o:o + len(data)] = data

    def put_data(self, data):
        addr = self.free
        self.put(addr, data)
        self.free += (len(data) + 3) & ~3
        return addr

    def exe(self):
        header = bytearray(0x800)
        header[:8] = b'PS-X EXE'
        struct.pack_into('<4I', header, 0x10, self.LOAD, 0, self.LOAD, len(self.image))
        header[0x4C:0x4C + 9] = b'test area'
        return X.Exe(bytes(header) + bytes(self.image))


def record(cmd, move=0, req=0, param=0, who=0, flags=6, win=(1, 255), start=None):
    """A cancel record's bytes (start None: the window's first frame)."""
    return X.CANCEL.pack(cmd, who, req, param, move, flags, win[0], win[1], win[0] if start is None else start)


def program(groups=None, sequences=None, builtins=None, reactions=None, pushbacks=None, throw_sequences=None,
            voices=None):
    """A made-up program: groups {first record: [record bytes]} (each ends with a GROUP_RETURN), sequences {cmd:
    (frames, [steps])} (the dashes and the first table's), builtins {key: 4 part bytes}, reactions {index: 21 u16},
    pushbacks {index: (frames, distance a frame, [PUSH_STEPS steps])}, throw_sequences {n: [(frame, kind, value)]},
    voices {fid: [count of types 2..5, entries]}."""
    p = FakeProgram(0x88000 if throw_sequences else 0x86000)        # (the throw sequence table is past 0x86000)
    for n, entries in (throw_sequences or {}).items():
        words = [f | kind << moves3.SEQ_KIND_SHIFT | value << 16 for f, kind, value in entries] + [0]
        p.put(moves3.THROW_SEQUENCES + 4 * n, struct.pack('<I', p.put_data(struct.pack('<%dI' % len(words), *words))))
    for fid, (counts, entries) in (voices or {}).items():
        addr = p.put_data(struct.pack('<4h%dH' % len(entries), *counts, *entries))
        p.put(X.VOICES + X.VOICE_RECORD * fid, struct.pack('<I', addr))
    for index, (frames, per, steps) in (pushbacks or {}).items():
        p.put(moves3.PUSHBACKS + 2 * index, struct.pack('<Hh%dh' % moves3.PUSH_STEPS, frames, per, *steps))
    for k, rows in (groups or {}).items():
        data = b''.join(rows) + record(X.GROUP_RETURN)
        p.put(X.GROUPS + X.CANCEL.size * k, data)
    for cmd, (frames, steps) in (sequences or {}).items():
        addr = p.put_data(struct.pack('<h%dH' % (len(steps) + 1), frames, *steps, 0))
        if cmd in X.FIXED_SEQUENCES:
            p.put(X.FIXED_SEQUENCES[cmd], struct.pack('<h%dH' % (len(steps) + 1), frames, *steps, 0))
        else:
            first, table, _ = X.SEQUENCE_TABLES[0]
            p.put(table + 4 * (cmd - first), struct.pack('<I', addr))
    zero = p.put_data(bytes(4))
    keys = list((builtins or {}).items())
    for k in range(X.HIT_SHAPE_KEY_COUNT):
        key, parts = keys[k] if k < len(keys) else (0 if k == 0 else 0x7FF0 + k, None)
        ptr = p.put_data(bytes(parts)) if parts is not None else zero
        p.put(X.HIT_SHAPE_KEYS + 8 * k, struct.pack('<HHI', key, 0, ptr))
    for v, rec in (reactions or {}).items():
        p.put(X.REACTIONS + 2 * X.RECORD * v, struct.pack('<21H', *rec))
    return p.exe()


def move(anim=0, state=0x842, hit_type=0, hit_flags=0, cancel=0, transition=0, damage=0, air=(0, 0, 0),
         sounds=moves3.NO_LIST, props=moves3.NO_LIST, hit_shape=0, active=(0, 0), reaction=0, hurt=0):
    """A move record's bytes."""
    b = bytearray(moves3.MOVE)
    struct.pack_into('<IIHBBIHHhH', b, 0, anim, state, hit_type, hit_flags, 0, cancel, transition, 0, damage, 0)
    b[0x19:0x1C] = bytes(air)
    struct.pack_into('<II', b, 0x1C, sounds, props)
    struct.pack_into('<I', b, 0x28, hit_shape)
    b[0x2D], b[0x2E] = active
    struct.pack_into('<4H', b, 0x30, hurt, reaction, 0, 0)
    return bytes(b)


def dfile(fid, moves, cancels, ids, sounds=b'', props=b'', borrowed=b'', shapes=b''):
    """A D file: moves [move bytes], cancels [record bytes], ids [u32], the other sections as bytes."""
    parts = [b''.join(cancels), b''.join(moves), struct.pack('<%dI' % len(ids), *ids), sounds, props, borrowed,
             b'', b'', b'', shapes]
    offsets, o = [], moves3.HEADER
    for part in parts:
        offsets.append(o)
        o += len(part)
    offsets += [o] * (moves3.SECTIONS - len(offsets))
    return struct.pack('<BBH%dI' % moves3.SECTIONS, 0, fid, len(moves), *offsets) + b''.join(parts)


NONE, COMMON = moves3.NONE, moves3.COMMON
FID, CELL = 0x13, 17


def D(*numpad):
    """A plain cmd's direction bits (numpad n at bit 4 + n)."""
    return sum(1 << (4 + n) for n in numpad)


STAND = D(4, 5, 6)                       # b, N, f: a standing press


def sample():
    """A fighter (fid FID, cell CELL) and its common file: own moves 0 stance (gid 3), 1 jab (gid 10), 2 a string's
    second hit (gid 11), 3 a throw's victim (gid 12, borrowed by others); common move 0 a crouch (gid 40)."""
    cancels = [
        record(STAND | 1, move=10, win=(1, 255)),                         # 0: stance: 1 -> jab
        record(X.GROUP_CALL, move=5),                                     # 1: the group
        record(D(2) | 2, move=11, who=0x18 + FID),                        # 2: d+2, for the others only
        record(X.DASH, move=10, req=25, param=1800),                      # 3: f,f within 1800
        record(X.END, move=3, win=(0, 0), start=0),                       # 4
        record(0x10, move=11, req=26, win=(8, 10)),                       # 5: jab: on hit, automatic
        record(STAND | 0x10 | 3, move=11, win=(5, 20), flags=0x0E),       # 6: 1|2 -> second hit
        record(X.END, move=3, win=(30, 255)),                             # 7
        record(X.END, move=3, win=(40, 255)),                             # 8: second hit, victim
    ]
    own = [move(cancel=0), move(cancel=5, hit_type=moves3.HIGH, damage=5, active=(8, 8), hit_shape=4, props=0,
                                sounds=0),
           move(cancel=8, hit_type=moves3.MID, damage=12, active=(10, 12), hit_shape=0x7FF0),
           move(cancel=8)]
    ids = [NONE] * 64
    ids[3], ids[10], ids[11], ids[12], ids[40] = 0, 1, 2, 3, COMMON + 0
    sounds = struct.pack('<4H', 0x2003, 0x1001, moves3.SOUND_END, 0)
    props = struct.pack('<HBBHBB', 4, 3, moves3.DAMAGE_PROP, 0, 0, 0)
    borrowed = struct.pack('<4H', 0, 0x1000, 0, 0)                     # gid 28
    shapes = bytes([2, 0, 6, 9])
    data = dfile(FID, own, cancels, ids, sounds, props, borrowed, shapes)
    common = dfile(0, [move(cancel=0, state=0x2021)], [record(X.END, move=3, win=(20, 255))], [NONE] * 64)
    groups = {5: [record(D(1) | 4, move=40, flags=0x0B),                       # d/b+3
                  record(D(8) | 8, move=12, who=0x46 + CELL),                 # u+4, his cell only
                  record(D(8) | 4, move=12, who=0x46 + CELL + 1)]}            # u+3, another cell
    exe = program(groups=groups, sequences={X.DASH: (0, [6, 5, 6]), 0xC00E: (12, [2, 3, 6 | 1 << 8])},
                  builtins={0: bytes(4), 0x7FF0: bytes([24, 0, 0, 0])})
    return data, common, exe


class DFileTest(unittest.TestCase):
    def setUp(self):
        data, common, self.exe = sample()
        self.d = moves3.DFile(data)
        self.c = moves3.DFile(common)

    def test_header_and_moves(self):
        self.assertEqual(self.d.fid, FID)
        self.assertEqual(len(self.d.moves), 4)
        self.assertEqual(self.d.moves[1].hit_type, moves3.HIGH)
        self.assertEqual((self.d.moves[1].first_active, self.d.moves[1].last_active), (8, 8))

    def test_damage_adds_damage_props(self):
        self.assertEqual(self.d.moves[1].damage, 5 + 3)
        self.assertEqual(self.d.moves[2].damage, 12)
        self.assertEqual(self.d.props(0), [(4, moves3.DAMAGE_PROP, 3)])
        self.assertEqual(self.d.props(None), [])

    def test_sounds_end(self):
        self.assertEqual(self.d.sounds(0), [0x2003, 0x1001])
        self.assertEqual(self.d.sounds(None), [])

    def test_id_map(self):
        self.assertEqual(self.d.target(10), (False, 1))
        self.assertEqual(self.d.target(40), (True, 0))
        self.assertIsNone(self.d.target(5))
        self.assertIsNone(self.d.target(999))
        self.assertEqual(self.d.ids_of(0), [3])

    def test_cancels_stop_at_end(self):
        rows = self.d.cancels(0)
        self.assertEqual([r.cmd for r in rows][-1], X.END)
        self.assertEqual(len(rows), 5)
        self.assertEqual(len(self.d.cancels(5)), 3)

    def test_hit_parts(self):
        builtins = X.hit_shape_builtins(self.exe)
        self.assertEqual(self.d.hit_parts(self.d.moves[1], builtins), (2, 0, 6, 9))      # section 9 + v - 4
        self.assertEqual(self.d.hit_parts(self.d.moves[2], builtins), (24, 0, 0, 0))     # a builtin key
        self.assertEqual(self.d.hit_parts(self.d.moves[0], builtins), ())                # none

    def test_hit_points(self):
        def pack(x, y, z):          # 40 bits: x 13, y 13 (biased 0x1000), z 14 (biased 0x2000)
            v = (x + 0x1000) | (y + 0x1000) << 13 | (z + 0x2000) << 26
            return v.to_bytes(5, 'little')
        lead, count = moves3.HIT_POINT_KINDS[1]                  # a lead of one point, then one point a frame
        self.assertEqual((lead, count), (moves3.HIT_POINT, 1))
        shape = bytes([23, 0, 0, 0]) + bytes([0x00, 0x01]) + pack(1, -2, 3) + pack(-400, -500, 600) + pack(7, 8, -9)
        own = [move(), move(hit_type=moves3.MID, active=(5, 6), hit_shape=4), move(hit_type=moves3.MID, active=(5, 6),
                                                                                    hit_shape=0x7FF0)]
        d = moves3.DFile(dfile(FID, own, [record(X.END)], [NONE] * 4, shapes=shape))
        builtins = X.hit_shape_builtins(self.exe)
        self.assertEqual(d.hit_parts(d.moves[1], builtins), (23, 0, 0, 0))
        self.assertEqual(d.hit_points(d.moves[1], builtins), [[(1, -2, 3), (-400, -500, 600)], [(7, 8, -9)]])
        self.assertIsNone(d.hit_points(d.moves[0], builtins))                     # no hit shape
        self.assertIsNone(d.hit_points(d.moves[2], builtins))                     # a builtin: computed in code
        unknown = bytes([23, 0, 0, 0, 0x00, 0x08])                                # a kind without a known layout
        d = moves3.DFile(dfile(FID, own, [record(X.END)], [NONE] * 4, shapes=unknown))
        self.assertEqual(d.hit_points(d.moves[1], builtins), [])

    def test_borrowed(self):
        self.assertTrue(self.d.borrowed(28))
        self.assertFalse(self.d.borrowed(27))

    def test_not_a_moveset(self):
        with self.assertRaises(ValueError):
            moves3.DFile(b'\x01' + bytes(100))


class FighterTest(unittest.TestCase):
    def setUp(self):
        data, common, exe = sample()
        self.f = moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL)

    def test_rows_expand_groups_and_gate(self):
        rows = self.f.rows(Ref(False, 0))
        cmds = [(r.record.cmd, r.group) for r in rows]
        self.assertEqual(cmds, [(STAND | 1, None), (D(1) | 4, 5), (D(8) | 8, 5), (X.DASH, None), (X.END, None)])
        self.assertEqual(self.f.counts['rows for other fighters'], 2)       # d+2 (others), u+3 (another cell)

    def test_rows_ungated(self):
        self.assertEqual(len(self.f.rows(Ref(False, 0), gated=False)), 7)

    def test_targets(self):
        self.assertEqual(self.f.target(40), Ref(True, 0))
        self.assertEqual(self.f.ids_of(Ref(True, 0)), [40])
        self.assertIsNone(self.f.transition(Ref(False, 0)))                 # +0x10 = gid 0: not in the map

    def test_end_row(self):
        self.assertEqual(self.f.end_row(Ref(False, 1)).win_start, 30)

    def test_keeps_timeline(self):
        def rec(cmd=0x10, move=11, flags=0x02, win=(10, 24), start=10):
            return X.Cancel(cmd, 0, 0, 0, move, flags, win[0], win[1], start)
        k = self.f.keeps_timeline
        self.assertTrue(k(rec()))                                       # mode 2, automatic, from frame 10
        self.assertTrue(k(rec(flags=0x82)))                             # the turn bit is not the mode
        self.assertTrue(k(rec(flags=0x19)))
        self.assertFalse(k(rec(flags=0x0C)))                            # a mode that starts at frame 1
        self.assertTrue(k(rec(flags=0x14)))                             # gid 11 has a hit: 0x14 kept
        self.assertFalse(k(rec(flags=0x14, move=12)))                   # gid 12 has none: 0x14 -> 0x0B
        self.assertFalse(k(rec(start=1, win=(1, 8))))                   # frame 1 either way
        self.assertFalse(k(rec(start=moves3.NO_START)))
        self.assertFalse(k(rec(start=12)))                              # starts after its window's first frame
        self.assertTrue(k(rec(cmd=STAND | 1, win=(16, 21), start=16)))  # a press in a short window
        self.assertFalse(k(rec(cmd=STAND | 1, win=(10, 24), start=10)))  # ... in a long one: frame 1 is nearer
        self.assertEqual(moves3.ROW_TURN, 0x80)

    def test_faces_opponent(self):
        def rec(move=10, flags=moves3.KEEP_AIM, cmd=STAND | 1):
            return X.Cancel(cmd, 0, 0, 0, move, flags, 1, 255, 1)
        f, stance, jab = self.f, Ref(False, 0), Ref(False, 1)
        self.assertTrue(f.reaims(stance))                                       # no active frame, on the ground
        self.assertFalse(f.reaims(jab))                                         # an attack keeps its facing
        self.assertTrue(f.faces_opponent(rec(), source=stance))                 # stance -> jab: turned to him
        self.assertTrue(f.faces_opponent(rec(flags=moves3.KEEP_AIM | moves3.ROW_TURN), source=stance))
        self.assertFalse(f.faces_opponent(rec(), source=jab))                   # jab -> jab: kept
        self.assertFalse(f.faces_opponent(rec(flags=0x0E), source=stance))      # a row that aims by itself
        self.assertFalse(f.faces_opponent(rec(move=12), source=stance))         # into a move with no active frame
        self.assertFalse(f.faces_opponent(rec(cmd=X.END), source=stance))
        self.assertTrue(f.faces_opponent(rec(), group=5))                       # group 5's caller: the stance
        self.assertFalse(f.faces_opponent(rec(), group=6))                      # a group nobody calls
        self.assertFalse(f.faces_opponent(rec()))

    def test_reaims_on_the_ground(self):
        own = [move(air=(5, 30, 0)), move(air=(1, 8, 9)), move(active=(8, 8), hit_type=moves3.HIGH)]
        ids = [NONE] * 64
        ids[3], ids[10], ids[11] = 0, 1, 2
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        f = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], ids)), moves3.DFile(common),
                           program(), CELL)
        self.assertFalse(f.reaims(Ref(False, 0)))                               # a jump: no turn in the air
        self.assertTrue(f.reaims(Ref(False, 1)))                                # a hop that lands in the move
        self.assertFalse(f.reaims(Ref(False, 2)))
        self.assertTrue(f.reaims(Ref(True, 0)))

    def test_jumps_aimed(self):
        # rows of TURN_MODE into a jump (in the air, no active frame, not landing in it) turn him to the opponent
        own = [move(air=(5, 30, 0)), move(air=(1, 8, 9)), move(air=(5, 30, 0), active=(8, 8), hit_type=moves3.HIGH),
               move()]
        ids = [NONE] * 64
        ids[3], ids[10], ids[11], ids[12], ids[13] = 3, 0, 1, 2, 3
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        f = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], ids)), moves3.DFile(common),
                           program(), CELL)

        def rec(move=10, flags=moves3.TURN_MODE, cmd=D(9)):
            return X.Cancel(cmd, 0, 0, 0, move, flags, 1, 255, 1)
        self.assertEqual(moves3.TURN_MODE, 0x0B)
        self.assertTrue(f.jumps_aimed(rec()))
        self.assertTrue(f.jumps_aimed(rec(flags=moves3.TURN_MODE | moves3.ROW_TURN)))   # the turn bit aside
        self.assertFalse(f.jumps_aimed(rec(flags=moves3.KEEP_AIM)))                     # a row that keeps the aim
        self.assertFalse(f.jumps_aimed(rec(move=11)))                                   # a hop landing in its move
        self.assertFalse(f.jumps_aimed(rec(move=12)))                                   # a jumping attack
        self.assertFalse(f.jumps_aimed(rec(move=13)))                                   # on the ground
        self.assertFalse(f.jumps_aimed(rec(move=5)))                                    # no such move
        self.assertFalse(f.jumps_aimed(rec(cmd=X.END)))

    def test_pushback_curve(self):
        data, common, _ = sample()
        exe = program(pushbacks={20: (14, -3, (90, 60, -30, 0, 0, 0, 0, 1))})      # (an index counts half-words)
        f = moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL)
        self.assertEqual(f.pushback(20), (14, -3, (90, 60, -30, 0, 0, 0, 0, 1)))
        self.assertEqual(f.pushback(21), (-3 & 0xFFFF, 90, (60, -30, 0, 0, 0, 0, 1, 0)))
        self.assertEqual(f.pushback(0), (0, 0, (0,) * moves3.PUSH_STEPS))

    def test_push_mode(self):
        modes = (0, 0x1, 0x5, 0x6, 0x7, 0x9, 0xF70, 0x1C10, 0x1F06)
        own = [move(hurt=v) for v in modes]
        ids = [NONE] * 64
        ids[3] = 0
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        f = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], ids)), moves3.DFile(common),
                           program(), CELL)
        got = [f.push_mode(Ref(False, i)) for i in range(len(modes))]
        # TTT2 reads the same field: modes 1..5 and mode 0's sphere bits kept, 6 and 7 one up, above 7 the table's
        self.assertEqual(got, [0, 0x1, 0x5, 0x7, 0x8, 0, 0xF70, 0x1C10, 0x1F07])

    def test_paths(self):
        found = moves3.paths(self.f, [3])
        self.assertEqual([r.cmd for r in found[Ref(False, 1)][1]], [STAND | 1])
        self.assertEqual(found[Ref(False, 2)][1][-1].cmd, STAND | 0x13)   # 1|2 from the jab
        self.assertIn(Ref(True, 0), found)


class ThrowSequenceTest(unittest.TestCase):
    """A move's sound value of type THROW_SEQUENCE starts a throw sequence; what it has him say: his own voice
    entries of a voice type, at their frames (the opponent's lines, sounds and calls are not his)."""

    def setUp(self):
        seq = moves3.THROW_SEQUENCE << 12
        sounds = struct.pack('<4H', seq | 5, 0x2000, moves3.SOUND_END, 0)
        own = [move(), move(sounds=0)]
        exe = program(throw_sequences={5: [(13, moves3.SEQ_OWN, 0x2002), (20, moves3.SEQ_OTHER, 0x3001),
                                           (26, moves3.SEQ_OWN, 0x2006), (30, moves3.SEQ_SOUND, 0x123),
                                           (44, moves3.SEQ_CALL, 7), (69, moves3.SEQ_OWN, 0x3001)]},
                      voices={FID: ((3, 2, 0, 0), (0xC006, 0xC007, 0xC008, 0xC009, 0xC00A))})
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        self.f = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], [NONE] * 4, sounds=sounds)),
                                moves3.DFile(common), exe, CELL)

    def test_sequence(self):
        self.assertEqual(self.f.throw_sequence(5)[:2], [(13, moves3.SEQ_OWN, 0x2002), (20, moves3.SEQ_OTHER, 0x3001)])
        self.assertEqual(len(self.f.throw_sequence(5)), 6)                  # up to the entry of frame 0
        self.assertEqual(self.f.throw_sequence(6), [])                      # no sequence there (pointer outside)

    def test_his_voices(self):
        self.assertEqual(self.f.sequence_voices(Ref(False, 1)),
                         [(13, 0x2002, 0xC008), (26, 0x2006, None), (69, 0x3001, 0xC00A)])   # 0x2006: past his list
        self.assertEqual(self.f.sequence_voices(Ref(False, 0)), [])         # no sound list
        self.assertEqual(self.f.voices(Ref(False, 1)), [(0x2000, 0xC006)])  # the move's own shout


class NotationTest(unittest.TestCase):
    def setUp(self):
        data, common, exe = sample()
        self.f = moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL)

    def text(self, cmd):
        return moves3.notation(self.f, X.Cancel(cmd, 0, 0, 0, 0, 0, 1, 255, 1))

    def test_texts(self):
        self.assertEqual(self.text(X.DASH), 'f,f')
        self.assertEqual(self.text(X.BACK_DASH), 'b,b')
        self.assertEqual(self.text(STAND | 1), '1')
        self.assertEqual(self.text(D(1) | 4), 'd/b+3')
        self.assertEqual(self.text(D(2) | 3), 'd+1+2')
        self.assertEqual(self.text(D(2) | 0x10 | 3), 'd+1|2')
        self.assertEqual(self.text(D(2) | 0x10), 'D')
        self.assertEqual(self.text(0xC00E), 'd,d/f,f+1')

    def test_direction_set(self):
        self.assertEqual(moves3.direction_set(STAND | 1), frozenset({4, 5, 6}))
        self.assertEqual(moves3.direction_set(1), frozenset())


if __name__ == '__main__':
    unittest.main()
