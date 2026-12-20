"""PICA200 texture decoding (ctr/texture.py) on made-up pixels: every plain format round trip, the 8x8 Morton tiling,
ETC1 against a plain per-pixel reading of the ETC1 rules, ETC1A4 alphas, block order inside a tile, mip levels.

    python3 -m unittest discover tools/characters/tests -p 'test_ctr_texture.py'
"""
import os
import random
import struct
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from ttt2char.ctr import texture as T             # noqa: E402

MODIFIERS = ((2, 8), (5, 17), (9, 29), (13, 42), (18, 60), (24, 80), (33, 106), (47, 183))


def etc1_pixel(block, x, y):
    """One pixel of a standard 64-bit ETC1 block, read bit by bit (the test's own, slow reading of the rules)."""
    def bits(hi, lo):
        return (block >> lo) & ((1 << (hi - lo + 1)) - 1)

    diff, flip = bits(33, 33), bits(32, 32)
    second = (y >= 2) if flip else (x >= 2)
    if diff:
        out = []
        for top in (63, 55, 47):
            base = bits(top, top - 4)
            d = bits(top - 5, top - 7)
            d = d - 8 if d >= 4 else d
            c = base + d if second else base
            out.append((c << 3) | (c >> 2))
    else:
        out = []
        for top in (63, 55, 47):
            c = bits(top - 4, top - 7) if second else bits(top, top - 4 + 1)
            out.append(c * 17)
    table = bits(36, 34) if second else bits(39, 37)
    p = x * 4 + y
    msb, lsb = bits(16 + p, 16 + p), bits(p, p)
    m = MODIFIERS[table][lsb]
    m = -m if msb else m
    return tuple(max(0, min(255, c + m)) for c in out)


def valid(block):
    """False for a differential-mode block whose second colour leaves 0..31 (no ETC1 encoder makes one)."""
    if not (block >> 33) & 1:
        return True
    for top in (63, 55, 47):
        base, d = (block >> (top - 4)) & 31, (block >> (top - 7)) & 7
        if not 0 <= base + (d - 8 if d >= 4 else d) <= 31:
            return False
    return True


def picture(h, w, seed=1):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, (h, w, 4), dtype=np.uint8)


class PlainTest(unittest.TestCase):
    def test_round_trips(self):
        pic = picture(16, 24)
        expect = {
            T.RGBA8: lambda p: p,
            T.RGB8: lambda p: np.concatenate([p[..., :3], np.full(p.shape[:2] + (1,), 255, np.uint8)], 2),
        }
        for fmt in (T.RGBA8, T.RGB8, T.RGBA5551, T.RGB565, T.RGBA4, T.LA8, T.HILO8, T.L8, T.A8, T.LA4, T.L4,
                    T.A4):
            data = T.encode_plain(fmt, pic)
            self.assertEqual(len(data), T.size_of(fmt, 24, 16), T.NAMES[fmt])
            out = T.decode(fmt, data, 24, 16)
            self.assertEqual(out.shape, (16, 24, 4))
            if fmt in expect:
                np.testing.assert_array_equal(out, expect[fmt](pic))
                continue
            r, g, b, a = (pic[..., k].astype(int) for k in range(4))
            if fmt == T.RGBA5551:
                np.testing.assert_array_equal(out[..., 0] >> 3, r >> 3)
                np.testing.assert_array_equal(out[..., 2] >> 3, b >> 3)
                np.testing.assert_array_equal(out[..., 3], np.where(a >= 128, 255, 0))
            elif fmt == T.RGB565:
                np.testing.assert_array_equal(out[..., 1] >> 2, g >> 2)
                self.assertTrue((out[..., 3] == 255).all())
            elif fmt == T.RGBA4:
                np.testing.assert_array_equal(out[..., 0], (r >> 4) * 17)
                np.testing.assert_array_equal(out[..., 3], (a >> 4) * 17)
            elif fmt == T.LA8:
                np.testing.assert_array_equal(out[..., 1], r)
                np.testing.assert_array_equal(out[..., 3], a)
            elif fmt == T.HILO8:
                np.testing.assert_array_equal(out[..., 0], r)
                np.testing.assert_array_equal(out[..., 1], g)
            elif fmt == T.L8:
                np.testing.assert_array_equal(out[..., 2], r)
            elif fmt == T.A8:
                np.testing.assert_array_equal(out[..., 3], a)
                self.assertTrue((out[..., :3] == 0).all())
            elif fmt == T.LA4:
                np.testing.assert_array_equal(out[..., 0], (r >> 4) * 17)
                np.testing.assert_array_equal(out[..., 3], (a >> 4) * 17)
            elif fmt == T.L4:
                np.testing.assert_array_equal(out[..., 0], (r >> 4) * 17)
            elif fmt == T.A4:
                np.testing.assert_array_equal(out[..., 3], (a >> 4) * 17)

    def test_tiling_by_hand(self):
        """RGBA8 8x16: pixel i of tile t in memory -> (x, y) by Morton order, tiles left to right, top row first."""
        w, h = 16, 8
        raw = bytearray()
        for t in range(2):
            for i in range(64):
                raw += bytes((255, i, t, 7))                          # A, B, G, R
        out = T.decode(T.RGBA8, bytes(raw), w, h)
        x = lambda i: (i & 1) | ((i >> 1) & 2) | ((i >> 2) & 4)   # noqa: E731
        y = lambda i: ((i >> 1) & 1) | ((i >> 2) & 2) | ((i >> 3) & 4)   # noqa: E731
        for t in range(2):
            for i in range(64):
                self.assertEqual(tuple(out[y(i), t * 8 + x(i)]), (7, t, i, 255))
        self.assertEqual(tuple(out[0, 1]), (7, 0, 1, 255))           # i = 1: x 1, y 0
        self.assertEqual(tuple(out[1, 0]), (7, 0, 2, 255))           # i = 2: x 0, y 1

    def test_nibble_order(self):
        data = bytes([0x21] * 32)                                     # low nibble 1 first, then 2
        out = T.decode(T.L4, data, 8, 8)
        self.assertEqual(out[0, 0, 0], 17)
        self.assertEqual(out[0, 1, 0], 34)

    def test_errors(self):
        with self.assertRaises(T.TextureError):
            T.decode(T.RGBA8, bytes(10), 8, 8)
        with self.assertRaises(T.TextureError):
            T.decode(T.RGBA8, bytes(4 * 12 * 8), 12, 8)
        with self.assertRaises(T.TextureError):
            T.decode(99, bytes(4096), 8, 8)


class EtcTest(unittest.TestCase):
    def test_blocks_match_the_rules(self):
        rng = random.Random(5)
        blocks = [b for b in (rng.getrandbits(64) for _ in range(600)) if valid(b)][:300]
        blocks += [0, (1 << 64) - 1, 0x0000000200000000, 0x0000000300000000]   # both modes, flip
        got = T.etc1_blocks(np.array(blocks, np.uint64))
        for n, b in enumerate(blocks):
            for x in range(4):
                for y in range(4):
                    self.assertEqual(tuple(got[n, y, x]), etc1_pixel(b, x, y), (hex(b), x, y))

    def test_known_block(self):
        # individual mode: colour 1 = (0xF, 0x0, 0x8) -> (255, 0, 136), table 0, every pixel index 0 -> +2
        block = (0xF << 60) | (0x0 << 52) | (0x8 << 44)
        rgb = T.etc1_blocks(np.array([block], np.uint64))[0]
        self.assertEqual(tuple(rgb[0, 0]), (255, 2, 138))
        # differential mode: base 5-bit 16 (-> 132), delta -1 -> 15 (-> 123) on the right half
        block = (16 << 59) | (7 << 56) | (16 << 51) | (16 << 43) | (1 << 33)
        rgb = T.etc1_blocks(np.array([block], np.uint64))[0]
        self.assertEqual(tuple(rgb[0, 0]), (134, 134, 134))
        self.assertEqual(tuple(rgb[0, 3]), (125, 134, 134))

    def test_layout_and_alpha(self):
        """16x8 ETC1A4: 2 tiles of 4 blocks each in Z order; alpha nibble of pixel (x, y) at bits 4 (x*4 + y)."""
        colours = [sum(c << s for s in (60, 56, 52, 48, 44, 40)) for c in range(8)]   # flat greys 0..7 (x 17, +2)
        raw = bytearray()
        for k, c in enumerate(colours):
            alpha = sum(((x * 4 + y + k) % 16) << (4 * (x * 4 + y)) for x in range(4) for y in range(4))
            raw += struct.pack('<QQ', alpha, c)
        out = T.decode(T.ETC1A4, bytes(raw), 16, 8)
        for k in range(8):
            tile, inner = divmod(k, 4)
            bx, by = tile * 8 + (inner & 1) * 4, (inner >> 1) * 4
            for x in range(4):
                for y in range(4):
                    px = out[by + y, bx + x]
                    self.assertEqual(px[0], min(255, k * 17 + 2))
                    self.assertEqual(px[3], ((x * 4 + y + k) % 16) * 17)
        plain = T.decode(T.ETC1, b''.join(struct.pack('<Q', c) for c in colours), 16, 8)
        np.testing.assert_array_equal(plain[..., :3], out[..., :3])
        self.assertTrue((plain[..., 3] == 255).all())

    def test_levels(self):
        sizes = [(16, 16), (8, 8)]
        data = b''.join(bytes(T.size_of(T.ETC1, w, h)) for w, h in sizes)
        lv = T.levels(T.ETC1, data, 16, 16, 3)       # a third level would be 4x4: below a tile, not read
        self.assertEqual([l.shape for l in lv], [(16, 16, 4), (8, 8, 4)])


if __name__ == '__main__':
    unittest.main()
