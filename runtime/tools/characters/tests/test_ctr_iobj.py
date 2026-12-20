"""Unit tests of ttt2char.ctr.iobj (a 3DS game's 2D picture objects) on made-up objects only: a made-up sheet and
made-up pieces. No game files.

    python3 -m unittest tools/characters/tests/test_ctr_iobj.py
"""
import os
import struct
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char import InputError                     # noqa: E402
from ttt2char.ctr import iobj, texture              # noqa: E402


def sheet(w=64, h=32):
    """A made-up upright RGBA sheet: every pixel tells its place (red = x * 4, green = y * 8), alpha by quarter."""
    out = np.zeros((h, w, 4), np.uint8)
    out[..., 0] = (np.arange(w) * 4)[None, :]
    out[..., 1] = (np.arange(h) * 8)[:, None]
    out[..., 2] = 7
    out[..., 3] = 255
    out[:, : w // 4, 3] = 0
    return out


def make(upright, pieces, groups=None, code=4):
    """An IOBJ object: the sheet `upright` (RGBA, in RGBA8 under the format number `code`) and pieces
    [[(x0, y0, x1, y1) in pixels per quad]]."""
    h, w = upright.shape[:2]
    pixels = texture.encode_plain(texture.RGBA8, upright[::-1])     # (the object keeps the last row first)
    groups = groups if groups is not None else [(k, 1) for k in range(len(pieces))]
    head = 0x14
    table = 0x18 + 4 * len(groups)
    group_bytes = b''.join(struct.pack('<HHHH', a, n, 0, 0xFF) for a, n in groups)
    at_pieces = table + len(group_bytes)
    quads_at = at_pieces + 12 + 8 * len(pieces)
    entries, quads = bytearray(), bytearray()
    for k, boxes in enumerate(pieces):
        field = at_pieces + 12 + 8 * k
        entries += struct.pack('<IHBB', quads_at + len(quads) - field, len(boxes), 0, 0)
        for x0, y0, x1, y1 in boxes:
            for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
                quads += struct.pack('<4f', x - x0 - 100.0, y - y0 + 20.0, x / w, y / h)
    body = b'PTGT' + struct.pack('<II', 1, len(pieces)) + bytes(entries) + bytes(quads)
    at_texture = at_pieces + len(body)
    at_texture += -at_texture % 16
    tex = bytearray(iobj.TEXTURE_HEADER)
    struct.pack_into('<4I', tex, 0, len(pixels), w, h, code)
    data = bytearray(b'IOBJ' + struct.pack('<5I', head, at_pieces, 1, at_texture, len(groups)))
    data += b''.join(struct.pack('<I', table - head + 8 * k) for k in range(len(groups)))
    data += group_bytes + body
    data += bytes(at_texture - len(data))
    return bytes(data + tex + pixels)


class PictureTest(unittest.TestCase):
    def setUp(self):
        self.upright = sheet()
        self.boxes = [[(16, 0, 48, 16)], [(0, 8, 8, 24), (40, 16, 64, 32)], [(8, 4, 24, 28)]]
        self.data = make(self.upright, self.boxes, groups=[(0, 2), (2, 1)])

    def test_reads_groups_and_pieces(self):
        p = iobj.Picture(self.data)
        self.assertEqual(p.groups, [(0, 2), (2, 1)])
        self.assertEqual([len(q) for q in p.pieces], [1, 2, 1])
        self.assertEqual((p.width, p.height, p.format), (64, 32, 4))
        quad = p.pieces[1][1]
        np.testing.assert_allclose(quad.uv, [[40 / 64, 0.5], [1, 0.5], [40 / 64, 1], [1, 1]])
        np.testing.assert_allclose(quad.xy[0], [-100.0, 20.0])

    def test_sheet_is_upright(self):
        p = iobj.Picture(self.data)
        np.testing.assert_array_equal(p.sheet(), self.upright)
        s = p.sheet()
        s[...] = 0                                                  # (a copy: the object's own stays)
        np.testing.assert_array_equal(p.sheet(), self.upright)

    def test_piece_is_its_box(self):
        p = iobj.Picture(self.data)
        self.assertEqual(p.box(0), (16, 0, 48, 16))
        np.testing.assert_array_equal(p.piece(0), self.upright[0:16, 16:48])
        self.assertEqual(p.box(1), (0, 8, 64, 32))                  # (several quads: the box round all of them)
        np.testing.assert_array_equal(p.piece(2), self.upright[4:28, 8:24])

    def test_etc1a4_numbers(self):
        for code in (16, 17, 20):
            self.assertEqual(iobj.FORMATS[code], texture.ETC1A4)

    def test_refused(self):
        with self.assertRaises(InputError):
            iobj.Picture(b'IOBX' + self.data[4:])
        with self.assertRaises(iobj.IobjError):
            iobj.Picture(self.data[:len(self.data) - 10])           # (the pixels cut short)
        broken = bytearray(self.data)
        at = struct.unpack_from('<I', broken, 8)[0]
        broken[at:at + 4] = b'XXXX'
        with self.assertRaises(iobj.IobjError):
            iobj.Picture(bytes(broken))
        p = iobj.Picture(self.data)
        for n in (-1, 3):
            with self.assertRaises(iobj.IobjError):
                p.piece(n)
        with self.assertRaises(iobj.IobjError):
            iobj.Picture(make(self.upright, self.boxes, code=99)).sheet()

    def test_empty_piece(self):
        p = iobj.Picture(make(self.upright, [[(10, 10, 10, 20)], []]))
        with self.assertRaises(iobj.IobjError):
            p.piece(0)
        with self.assertRaises(iobj.IobjError):
            p.piece(1)


if __name__ == '__main__':
    unittest.main()
