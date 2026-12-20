"""Tekken 3's program read by address, and the readers of its tables (tekken3/exe.py), on a made-up PS-X EXE.

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_exe.py'
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from ttt2char.tekken3 import exe as X              # noqa: E402

LOAD = 0x80010000
SIZE = 0x87800                                      # past every table's address


class FakeExe:
    """A PS-X EXE built in memory: put(addr, fmt, *values) writes into the image at a RAM address."""

    def __init__(self, size=SIZE, load=LOAD):
        self.load, self.image = load, bytearray(size)

    def put(self, addr, fmt, *values):
        struct.pack_into('<' + fmt, self.image, addr - self.load, *values)

    def data(self):
        head = bytearray(X.HEADER)
        head[:8] = X.MAGIC
        struct.pack_into('<4I', head, 0x10, 0x80020000, 0, self.load, len(self.image))
        head[0x4C:0x4C + 13] = b'made-up text\0'
        return bytes(head) + bytes(self.image)

    def exe(self):
        return X.Exe(self.data())


class Program(unittest.TestCase):
    def setUp(self):
        f = FakeExe()
        f.put(0x80010100, 'BHhIi', 0xAB, 0xBEEF, -2, 0xDEADBEEF, -5)
        f.put(0x80010200, '6s', b'hello\0')
        self.exe = f.exe()

    def test_header(self):
        self.assertEqual((self.exe.pc0, self.exe.load, self.exe.size), (0x80020000, 0x10000, SIZE))
        self.assertEqual(self.exe.region, 'made-up text')

    def test_reads(self):
        e = self.exe
        self.assertEqual(e.u8(0x80010100), 0xAB)
        self.assertEqual(e.u16(0x80010101), 0xBEEF)
        self.assertEqual(e.s16(0x80010103), -2)
        self.assertEqual(e.u32(0x80010105), 0xDEADBEEF)
        self.assertEqual(e.s32(0x80010109), -5)
        self.assertEqual(e.bytes(0x80010101, 2), b'\xef\xbe')
        self.assertEqual(e.cstring(0x80010200), 'hello')

    def test_array(self):
        e = self.exe
        self.assertEqual(e.array('H', 0x80010101, 2), [0xBEEF, 0xFFFE])
        self.assertEqual(e.array('<Bh', 0x80010100, 1), [(0xAB, 0xBEEF - 0x10000)])
        self.assertEqual(e.array('I', 0x80010000, 0), [])

    def test_segments_name_the_same_bytes(self):
        e = self.exe
        self.assertEqual(e.u8(0x00010100), 0xAB)
        self.assertEqual(e.u8(0xA0010100), 0xAB)

    def test_outside(self):
        e = self.exe
        for addr, n in ((0x8000FFFF, 1), (LOAD + SIZE - 1, 2), (LOAD + SIZE, 1)):
            with self.assertRaises(ValueError):
                e.bytes(addr, n)
        self.assertFalse(e.contains(LOAD + SIZE - 3, 4))
        self.assertTrue(e.contains(LOAD + SIZE - 4, 4))
        with self.assertRaises(ValueError):
            e.u32(LOAD + SIZE - 2)

    def test_not_an_exe(self):
        with self.assertRaises(ValueError):
            X.Exe(b'PS-X EXF' + bytes(4096))
        with self.assertRaises(ValueError):
            X.Exe(b'PS-X EXE')


class Cancels(unittest.TestCase):
    def test_record(self):
        data = b'..' + struct.pack('<HBBHHBBBB', 0x0123, 2, 3, 0x0405, 0x0607, 8, 9, 10, 0xFF)
        self.assertEqual(X.cancel(data, 2), X.Cancel(0x0123, 2, 3, 0x0405, 0x0607, 8, 9, 10, 0xFF))

    def test_who(self):
        w = X.who_applies
        self.assertTrue(w(0, 5, 9))
        self.assertTrue(w(1 + 5, 5, 9))
        self.assertFalse(w(1 + 4, 5, 9))
        self.assertTrue(w(0x18 + 4, 5, 9))
        self.assertFalse(w(0x18 + 5, 5, 9))
        self.assertIsNone(w(0x2F + 3, 5, 9))
        self.assertTrue(w(0x2F + 3, 5, 9, opponent_fid=3))
        self.assertFalse(w(0x2F + 3, 5, 9, opponent_fid=4))
        self.assertTrue(w(0x46 + 9, 5, 9))              # the select-grid cell, not the fid
        self.assertFalse(w(0x46 + 5, 5, 9))
        self.assertTrue(w(0x5D + 4, 5, 9))
        self.assertFalse(w(0x5D + 9, 5, 9))


def record(cmd, move=0, who=0, req=0, param=0, flags=0, ws=0, we=0, start=0):
    return struct.pack('<HBBHHBBBB', cmd, who, req, param, move, flags, ws, we, start)


class Tables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = FakeExe()
        # groups: records 0..2 = group 0 (two rows + return), 3..4 = group 3 (one row + return), 5.. nothing
        rows = [record(0x45, 11, ws=1, we=5), record(0x10, 12, who=7), record(X.GROUP_RETURN),
                record(0x2A, 13, req=4, param=99), record(X.GROUP_RETURN)]
        for k, r in enumerate(rows):
            f.put(X.GROUPS + 12 * k, '12s', r)
        # sequences: every pointer to a default one; a few of their own
        default = 0x80011000
        f.put(default, 'hHH', 7, 0x0105, 0)
        for first, table, count in X.SEQUENCE_TABLES:
            for k in range(count):
                f.put(table + 4 * k, 'I', default)
        f.put(X.SEQUENCE_TABLES[0][1] + 4 * 2, 'I', 0x80011010)
        f.put(0x80011010, 'h4H', 12, 0x0002, 0x0003, 0x0806, 0)
        f.put(X.SEQUENCE_TABLES[1][1] + 4 * 0x28, 'I', 0x80011020)
        f.put(0x80011020, 'hH', 3, 0)
        f.put(X.FIXED_SEQUENCES[X.DASH], 'h3H', 0, 0x0006, 0x0005, 0)
        f.put(X.FIXED_SEQUENCES[X.BACK_DASH], 'h3H', 0, 0x0004, 0x0005, 0)
        f.put(0x80011030, 'h' + 'H' * 64, 1, *([5] * 64))       # no end within SEQUENCE_STEPS
        # reactions: record 0 and the last; the id list; the alternatives
        f.put(X.REACTIONS, '21H', *range(100, 121))
        f.put(X.REACTIONS + 42 * (X.REACTION_COUNT - 1), '14H7h', *range(14), -1, -2, 3, 4, 5, -6, 7)
        f.put(X.REACTION_IDS + 2 * 5, '3H', 901, 902, 903)
        f.put(X.REACTION_ALT + 4 * 2, 'HH', 0x1005, 777)
        # voices: fid 3 with counts 2/1/0/1, fid 4 empty
        f.put(X.VOICES + 24 * 3, 'I', 0x80012000)
        f.put(0x80012000, '4h4H', 2, 1, 0, 1, 0xD806, 0xD847, 0xD802, 0xD80B)
        f.put(X.VOICES + 24 * 4, 'I', 0x80012020)
        f.put(0x80012020, '4h', 0, 0, 0, 0)
        f.put(X.VOICES + 24 * 5, 'I', 0x80012040)
        f.put(0x80012040, '4h', 1, -1, 0, 0)
        # hit shapes: keys 0, 0x7FF0.. -> part bytes elsewhere
        for k in range(X.HIT_SHAPE_KEY_COUNT):
            key = 0 if k == 0 else 0x7FEF + k
            f.put(X.HIT_SHAPE_KEYS + 8 * k, 'HHI', key, 0, 0x80013000 + 4 * k)
            f.put(0x80013000 + 4 * k, '4B', k, 0, k + 1, 2)
        # directions, hurt radii, select grid
        f.put(X.DIRECTIONS, '18H', *range(1, 19))
        for k in range(X.HURT_CELLS):
            f.put(X.HURT_RADII + 4 * k, 'I', 0x80014000 + 16 * (k % 2))
        f.put(0x80014000, '8H', *range(10, 18))
        f.put(0x80014010, '8H', *range(20, 28))
        for k in range(X.GRID_CELLS):
            f.put(X.SELECT_GRID + 4 * k, '4B', 2 * k, 2 * k + 1, 0xFF if k % 3 else 50, 0xFF)
        cls.exe = f.exe()

    def test_groups(self):
        e = self.exe
        g = X.groups(e)
        self.assertEqual(sorted(g), [0, 3])
        self.assertEqual([r.move for r in g[0]], [11, 12])
        self.assertEqual((g[0][0].win_start, g[0][0].win_end, g[0][1].who), (1, 5, 7))
        self.assertEqual(X.group(e, 3), [X.Cancel(0x2A, 0, 4, 99, 13, 0, 0, 0, 0)])
        self.assertEqual([r.move for r in X.group(e, 1)], [12])      # a call may start inside a group
        self.assertEqual(len(X.group_table(e)), X.GROUP_RECORDS)
        for k in (5, -1, X.GROUP_RECORDS):
            with self.assertRaises(ValueError):
                X.group(e, k)

    def test_sequences(self):
        e = self.exe
        self.assertEqual(X.sequence(e, 0xC00E), X.Sequence(7, (0x0105,)))
        self.assertEqual(X.sequence(e, 0xC010), X.Sequence(12, (0x0002, 0x0003, 0x0806)))
        self.assertEqual(X.sequence(e, 0xC7FF + 0x28), X.Sequence(3, ()))
        self.assertEqual(X.sequence(e, X.DASH), X.Sequence(0, (6, 5)))
        self.assertEqual(X.sequence(e, X.BACK_DASH).steps, (4, 5))
        for cmd in (0x0123, X.END, X.GROUP_CALL, 0xC00E + 0x3F, 0xC7FF + 0x29, 0xC7FE):
            self.assertIsNone(X.sequence(e, cmd), hex(cmd))
        self.assertEqual(len(X.sequences(e)), 2 + 0x3F + 0x29)
        self.assertEqual((X.step_direction(0x0806), X.step_buttons(0x0806)), (6, 8))

    def test_sequence_without_end(self):
        f = FakeExe()
        f.put(X.SEQUENCE_TABLES[0][1], 'I', 0x80011030)
        f.put(0x80011030, 'h' + 'H' * 70, 1, *([5] * 70))
        with self.assertRaises(ValueError):
            X.sequence(f.exe(), 0xC00E)

    def test_reactions(self):
        e = self.exe
        self.assertEqual(X.reaction(e, 0), tuple(range(100, 121)))
        last = X.reaction(e, X.REACTION_COUNT - 1)
        fields = X.reaction_fields(last)
        self.assertEqual((fields['standing'], fields['down'], fields['push0'], fields['push1']), (0, 13, -1, -2))
        self.assertEqual(fields['guard_push0'], -6)
        self.assertEqual(list(fields), list(X.REACTION_FIELDS))
        window = X.reaction(e, 0x1005)
        self.assertEqual(window[:3], (901, 902, 903))
        self.assertEqual(len(window), X.RECORD)
        self.assertEqual(X.reaction(e, 0x2005), window)                 # any of the top 4 bits
        self.assertEqual(X.reaction_address(7), X.REACTIONS + 42 * 7)
        with self.assertRaises(ValueError):
            X.reaction(e, X.REACTION_COUNT)
        self.assertEqual(len(X.reactions(e)), X.REACTION_COUNT)
        self.assertEqual(X.reactions(e)[0], tuple(range(100, 121)))
        self.assertEqual(X.reaction_alt(e, 2), (0x1005, 777))
        with self.assertRaises(ValueError):
            X.reaction_alt(e, X.REACTION_ALT_COUNT)

    def test_voices(self):
        e = self.exe
        self.assertEqual(X.voice_lists(e, 3), {2: [0xD806, 0xD847], 3: [0xD802], 4: [], 5: [0xD80B]})
        self.assertEqual(X.voice_entry(e, 3, 0x2001), 0xD847)
        self.assertEqual(X.voice_entry(e, 3, 0x5000), 0xD80B)
        self.assertIsNone(X.voice_entry(e, 3, 0x2002))                 # past the list: skipped, as the game does
        self.assertIsNone(X.voice_entry(e, 3, 0x4000))
        self.assertIsNone(X.voice_entry(e, 3, 0x7041))                 # not a voice type
        self.assertEqual(X.voice_lists(e, 4), {2: [], 3: [], 4: [], 5: []})
        self.assertEqual([X.tone(v) for v in X.voice_lists(e, 3)[2]], [6, 7])
        for fid in (5, -1, X.VOICE_RECORDS):
            with self.assertRaises(ValueError):
                X.voice_lists(e, fid)

    def test_hit_shapes(self):
        shapes = X.hit_shape_builtins(self.exe)
        self.assertEqual(len(shapes), X.HIT_SHAPE_KEY_COUNT)
        self.assertEqual(shapes[0], (0, 0, 1, 2))
        self.assertEqual(shapes[0x7FF0], (1, 0, 2, 2))                 # key 0x7FF0 is the table's second entry
        self.assertEqual(shapes[0x7FFB], (12, 0, 13, 2))

    def test_directions(self):
        self.assertEqual(X.directions(self.exe), [list(range(1, 10)), list(range(10, 19))])

    def test_hurt_radii(self):
        radii = X.hurt_radii(self.exe)
        self.assertEqual(len(radii), X.HURT_CELLS)
        self.assertEqual(radii[0], list(range(10, 18)))
        self.assertEqual(radii[21], list(range(20, 28)))

    def test_select_grid(self):
        grid = X.select_grid(self.exe)
        self.assertEqual(len(grid), X.GRID_CELLS)
        self.assertEqual(grid[0], [0, 1, 50])
        self.assertEqual(grid[1], [2, 3])
        self.assertEqual(grid[21], [42, 43, 50])


if __name__ == '__main__':
    unittest.main()
