"""Unit tests of ttt2char.tekken3.model3 (Tekken 3 models and textures) on made-up data: a small 3DMK model written
here as the game lays one out (packed vertex lists, a 0.5 / 0.5 blend across two parts, a second mesh on one matrix,
one primitive of each kind, UV blocks, normals carried between parts, an alternate shape, a procedural slot), two
TIMs placed in VRAM, and a made-up program holding the draw tables where Constants.from_exe looks (no game files
and none of the game's numbers needed).

    python3 -m unittest tools/characters/tests/test_tekken3_model.py
"""
import os
import struct
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char.tekken3 import anim3, model3  # noqa: E402
import test_tekken3_anim as TA  # noqa: E402

H = 0x100                                   # a 9-bit item's 'halve' flag

# made-up program numbers: draw index -> (record, slot, second mesh); slots from draw index 3 on are procedural
CONSTANTS = model3.Constants([(0, 0, False), (1, 1, True), (3, 2, False), (4, 3, False), (5, 4, False)], 3,
                             64, 300, 0, 19198)


# ------------------------------------------------------------------------------------------------ writing a 3DMK
def pack(items, bits):
    """Items packed into u32 words as the game reads them: 32 // bits per word, LSB first (the lists here never end
    a word in zero items, which the reader would skip)."""
    per, words = 32 // bits, []
    for i in range(0, len(items), per):
        w = 0
        for j, it in enumerate(items[i:i + per]):
            w |= it << (bits * j)
        words.append(w)
    return words


def counted(items, bits):
    return struct.pack('<I', len(items)) + struct.pack('<%dI' % len(pack(items, bits)), *pack(items, bits))


def vectors(rows):
    return struct.pack('<I', len(rows)) + b''.join(struct.pack('<4h', *r, 0) for r in rows)


def vertex_block(save_base, verts, borrow=([], []), s1=(), s2=([], []), s3=([], []), s4=()):
    return (struct.pack('<I', save_base) + counted(borrow[0], 8) + counted(borrow[1], 8) + vectors(verts) +
            counted(list(s1), 9) + counted(s2[0], 9) + counted(s2[1], 9) + counted(s3[0], 9) + counted(s3[1], 9) +
            counted(list(s4), 2))


def normal_block(save_base, normals, borrow=([], []), save=([], [])):
    return (struct.pack('<I', save_base) + counted(borrow[0], 8) + counted(borrow[1], 8) + vectors(normals) +
            counted(save[0], 8) + counted(save[1], 8))


def tri_word(v, ds=False, bias=0):
    return v[0] << 2 | v[1] << 9 | v[2] << 16 | int(ds) << 24 | (bias & 0x7F) << 25


def quad_word(v):
    return v[0] << 2 | v[1] << 9 | v[2] << 16 | v[3] << 25


def prim_lists(a=(), b=(), c=(), d=()):
    """a: [(verts, colour, ds, bias)], b likewise (4 verts), c: [(verts, colours (3), ds, bias)], d: [(verts,
    colours (4), ds, bias)] -> the four lists."""
    out = struct.pack('<I', len(a))
    for v, col, ds, bias in a:
        out += struct.pack('<II', tri_word(v, ds, bias), col << 2)
    out += struct.pack('<I', len(b))
    for v, col, ds, bias in b:
        out += struct.pack('<II', quad_word(v), col << 2 | int(ds) << 24 | (bias & 0x7F) << 25)
    out += struct.pack('<I', len(c))
    for v, cols, ds, bias in c:
        out += struct.pack('<II', tri_word(v, ds, bias), cols[0] << 2 | cols[1] << 9 | cols[2] << 18)
    out += struct.pack('<I', len(d))
    for v, cols, ds, bias in d:
        out += struct.pack('<III', quad_word(v), cols[0] << 2 | int(ds) << 24 | (bias & 0x7F) << 25,
                           cols[1] << 2 | cols[2] << 9 | cols[3] << 18)
    return out


def uv_block(attrs, uvs, lists):
    out = struct.pack('<H', 2 + 2 * len(attrs)) + struct.pack('<%dH' % len(attrs), *attrs)
    out += struct.pack('<H', 2 + 2 * len(uvs)) + struct.pack('<%dH' % len(uvs), *uvs)
    for entries in lists:
        out += bytes([len(entries)])
        for ai, ui in entries:
            out += bytes([ai] + list(ui))
    return out


A_VERTS = [(100, 0, 0), (0, 50, 0), (0, 0, 50), (30, 30, 0), (-20, 10, 40)]
A_SHAPE1 = [(110, 0, 0), (0, 60, 0), (0, 0, 60), (40, 40, 0), (-30, 20, 50)]
E_VERT = (7, 8, 9)
B_VERTS = [(-10, 0, 0), (0, -40, 0), (0, 0, -40)]
N = 4096


def model_bytes():
    """Six records: 0 the root (empty); 1 part A on slot 1 (+ record 2, a second mesh on slot 1's matrix); 3 part B
    on slot 2 (a child of slot 1); 4 a procedural slot without a mesh (child of slot 2); 5 an empty procedural one."""
    blocks = {}
    # part A: vertex 0 is a seam: saved halved for part B (s3, persistent); s4 halves vertex 2
    blocks[1] = dict(
        v=vertex_block(2, A_VERTS, s3=([H | 2], []), s4=(1, 2)),
        alt=vertex_block(2, A_SHAPE1, s3=([H | 2], []), s4=(1, 2)),
        n=normal_block(4, [(0, 0, N), (N, 0, 0), (0, -N, 0)], save=([2], [])),
        p=prim_lists(a=[((1, 3, 4), 1, False, -3)], b=[((1, 3, 4, 2), 2, True, 5)],
                     c=[((1, 3, 4), (1, 2, 3), False, 0)], d=[((1, 2, 3, 4), (1, 2, 3, 1), True, 63)]),
        u=uv_block([0x0102, 0x0002], [0x0000, 0x0010, 0x0100, 0x0302, 0x0401],
                   [[(0, (0, 1, 2))], [(1, (0, 1, 2, 3))], [(0, (2, 3, 4))], [(0, (4, 3, 2, 1))]]))
    # record 2 (second mesh on slot 1): borrows A's vertex 1 from the scratch, A's normal 0 from the persistent
    blocks[2] = dict(
        v=vertex_block(2, [E_VERT], borrow=([4], [])),
        n=normal_block(4, [(0, N, 0)], borrow=([], [2])),
        p=prim_lists(c=[((0, 1, 2), (1, 2, 1), False, 0)]),
        u=uv_block([0x0102], [0x0505], [[], [], [(0, (0, 0, 0))], []]))
    # part B: vertex 0 = 0.5 A's vertex 0 + 0.5 its own (s1 accumulates into the persistent entry); s3 copies the
    # halved vertex 1 to scratch entry 3
    blocks[3] = dict(
        v=vertex_block(2, B_VERTS, s1=[H | 2], s3=([], [H | 8])),
        n=normal_block(4, [(0, 0, -N), (0, N, 0)], borrow=([], [2])),
        p=prim_lists(c=[((0, 1, 2), (1, 2, 3), False, 0)], d=[((0, 1, 2, 3), (2, 2, 3, 1), False, 0)]),
        u=uv_block([0x0102], [0x0000, 0x2010], [[], [], [(0, (0, 1, 0))], [(0, (0, 1, 1, 0))]]))
    # records: offset, link, rest
    meta = {0: ((0, 0, 0), -1, (0, 0, 0)), 1: ((0, -100, 50), 0, (0, 0, 0)), 2: ((0, 0, 0), -1, (0, 0, 0)),
            3: ((0, -80, 0), 1, (0, 0, 0)), 4: ((0, 0, 30), 2, (0x12344000, 0, -0x4000)),
            5: ((0, 0, 0), -1, (0, 0, 0))}
    count = 6
    data = bytearray(struct.pack('<II4sI', count, 45, model3.MAGIC, 0) + bytes(count * model3.RECORD))

    def put(blob):
        while len(data) % 4:
            data.append(0)
        at = len(data)
        data.extend(blob)
        return at

    pointers = {}
    for r, b in blocks.items():
        pv, pn, pp, pu = put(b['v']), put(b['n']), put(b['p']), put(b['u'])
        palt = 0
        if 'alt' in b:
            p1 = put(b['alt'])
            palt = put(struct.pack('<%dI' % model3.ALTERNATES, pv, p1, *([pv] * (model3.ALTERNATES - 2))))
        pointers[r] = (pv, palt, pn, pp, pu)
    for r in range(count):
        off, link, rest = meta[r]
        struct.pack_into('<5I3ii3iII', data, model3.HEADER + r * model3.RECORD, *pointers.get(r, (0,) * 5), *off,
                         link, *rest, int(r in pointers), 0)
    return bytes(data)


def rz(deg):
    a = np.radians(deg)
    return np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])


def rx(deg):
    a = np.radians(deg)
    return np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])


class Packing(unittest.TestCase):

    def test_reader(self):
        r = model3.Reader(struct.pack('<3I', 0x6, 3, 77), 0)
        self.assertEqual(r.items(3, 2), [2, 1, 3])                   # the rest of word 0 is 0 -> word 1
        self.assertEqual(r.word(), 77)
        for bits, items in ((8, [2, 4, 200, 6, 8]), (9, [H | 2, 4, H | 254, 12]), (2, [1, 2, 3, 1, 0, 2])):
            self.assertEqual(model3.Reader(counted(items, bits), 0).counted(bits), items)


class Parsing(unittest.TestCase):

    def setUp(self):
        self.model = model3.Model(model_bytes(), CONSTANTS)

    def test_records(self):
        m = self.model
        self.assertEqual(m.scale_percent, 45)
        self.assertEqual([p.present for p in m.parts], [False, True, True, True, False, False])
        a = m.parts[1]
        np.testing.assert_array_equal(a.vertices.verts, A_VERTS)
        self.assertEqual((a.vertices.save_base, a.vertices.s3, a.vertices.s4), (2, [[H | 2], []], [1, 2]))
        self.assertEqual([[(p.kind, p.v, p.c, p.ds, p.bias) for p in lst] for lst in a.prims],
                         [[('A', [1, 3, 4], [1], False, -3)], [('B', [1, 3, 4, 2], [2], True, 5)],
                          [('C', [1, 3, 4], [1, 2, 3], False, 0)], [('D', [1, 2, 3, 4], [1, 2, 3, 1], True, 63)]])
        self.assertEqual(a.attrs, [0x0102, 0x0002])
        self.assertEqual(a.uv_lists[3], [(0, [4, 3, 2, 1])])
        self.assertEqual((a.shapes(), m.parts[3].shapes()), (2, 1))
        self.assertEqual(m.parts[2].vertices.borrow, [[4], []])

    def test_skeleton(self):
        m = self.model
        self.assertEqual(m.slots(), [0, 1, 2, 3])                     # slot 4: empty, procedural, no parent
        self.assertEqual([(j.draw, j.record, j.parent) for j in (m.joints[s] for s in m.slots())],
                         [(0, 0, None), (1, 1, 0), (2, 3, 1), (3, 4, 2)])
        np.testing.assert_array_equal(m.joints[1].offset, [0, -100, -50])
        self.assertEqual([(k, r, s) for k, r, s in m.draw_order()],
                         [(0, 0, 0), (1, 1, 1), (1, 2, 1), (2, 3, 2), (3, 4, 3), (4, 5, 4)])
        rest = m.rest_rotations()
        self.assertEqual(list(rest), [3])
        np.testing.assert_allclose(rest[3], anim3.euler(0x4000, 0, -0x4000))

    def test_fk(self):
        m = self.model
        root = (rz(30), np.array([5.0, -7.0, 2.0]))
        w = m.fk({1: rz(90), 2: rx(45)}, root=root)
        np.testing.assert_allclose(w[1][0], rz(30) @ rz(90))
        np.testing.assert_allclose(w[1][1], rz(30) @ [0, -100, -50] + root[1])
        np.testing.assert_allclose(w[2][0], rz(120) @ rx(45))
        np.testing.assert_allclose(w[2][1], rz(120) @ [0, -80, 0] + w[1][1])
        np.testing.assert_allclose(w[3][0], w[2][0])                  # no local rotation given: identity

    def test_not_a_model(self):
        with self.assertRaises(ValueError):
            model3.Model(b'\0' * 64, CONSTANTS)
        bad = bytearray(model_bytes())
        struct.pack_into('<I', bad, 0, 3)                             # draw index 2 names record 3
        with self.assertRaises(ValueError):
            model3.Model(bytes(bad), CONSTANTS)


class Drawing(unittest.TestCase):

    def setUp(self):
        self.model = model3.Model(model_bytes(), CONSTANTS)
        self.world = self.model.fk({1: rz(90), 2: rx(30)}, root=(np.eye(3), np.array([0.0, -400.0, 0.0])))
        self.polys = self.model.build(self.world, skin_info=True)

    def at(self, slot, v):
        R, T = self.world[slot]
        return R @ np.array(v, float) + T

    def test_polygons(self):
        p = self.polys
        self.assertEqual([(t.part, t.slot, t.kind) for t in p],
                         [(1, 1, 'A'), (1, 1, 'B'), (1, 1, 'C'), (1, 1, 'D'), (2, 1, 'C'), (3, 2, 'C'), (3, 2, 'D')])
        a = p[0]
        np.testing.assert_allclose(a.pos, [self.at(1, A_VERTS[i]) for i in (1, 3, 4)])
        np.testing.assert_allclose(a.nrm, [self.world[1][0] @ [0, 0, 1]] * 3)          # flat: one colour
        np.testing.assert_array_equal(a.uv, [(0, 0), (16, 0), (0, 1)])
        self.assertEqual((a.tpage, a.clut, a.ds, a.bias), (1, 19200, False, -3))
        self.assertEqual((p[1].tpage, p[1].clut, p[1].ds, p[1].bias), (0, 19200, True, 5))
        d = p[3]
        np.testing.assert_allclose(d.pos[1], 0.5 * self.at(1, A_VERTS[2]))             # s4 halved vertex 2
        self.assertEqual([(s, tuple(lc), w) for s, lc, w in d.src[1]], [(1, A_VERTS[2], 0.5)])
        np.testing.assert_allclose(d.nrm, [self.world[1][0] @ n for n in ([0, 0, 1], [1, 0, 0], [0, -1, 0],
                                                                         [0, 0, 1])])

    def test_second_mesh_borrows(self):
        c = self.polys[4]
        np.testing.assert_allclose(c.pos[0], self.at(1, A_VERTS[1]))                  # borrowed from the scratch
        np.testing.assert_allclose(c.pos[1], self.at(1, E_VERT))
        np.testing.assert_allclose(c.pos[2], 0.5 * self.at(1, A_VERTS[2]))            # left in the scratch
        R1 = self.world[1][0]
        np.testing.assert_allclose(c.nrm, [R1 @ [0, 0, 1], R1 @ [0, 1, 0], R1 @ [0, 0, 1]])

    def test_blend(self):
        c, d = self.polys[5], self.polys[6]
        np.testing.assert_allclose(c.pos[0], 0.5 * self.at(1, A_VERTS[0]) + 0.5 * self.at(2, B_VERTS[0]))
        self.assertEqual([(s, tuple(lc), w) for s, lc, w in c.src[0]], [(1, A_VERTS[0], 0.5), (2, B_VERTS[0], 0.5)])
        np.testing.assert_allclose(c.pos[1], 0.5 * self.at(2, B_VERTS[1]))           # s3 halved and copied ...
        np.testing.assert_allclose(d.pos[3], 0.5 * self.at(2, B_VERTS[1]))           # ... to scratch entry 3
        R1, R2 = self.world[1][0], self.world[2][0]
        np.testing.assert_allclose(c.nrm, [R1 @ [0, 0, 1], R2 @ [0, 0, -1], R2 @ [0, 1, 0]])
        self.assertEqual(model3.merge_sources(c.src[0] + [(2, np.array(B_VERTS[0], float), 0.0)])[1][2], 0.5)

    def test_alternate_shape(self):
        self.model.set_shape(1, 1)
        p = self.model.build(self.world)
        np.testing.assert_allclose(p[0].pos, [self.at(1, A_SHAPE1[i]) for i in (1, 3, 4)])
        self.model.set_shape(1, 0)
        np.testing.assert_allclose(self.model.build(self.world)[0].pos, self.polys[0].pos)


class Triangles(unittest.TestCase):

    def poly(self, nrm):
        t = model3.Polygon()
        t.pos = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0]], float)
        t.nrm = np.array([nrm] * 3, float)
        return t

    def test_orientation(self):
        self.assertEqual(model3.oriented(self.poly([0, 0, 1]), (0, 1, 2)), ((0, 1, 2), False))
        self.assertEqual(model3.oriented(self.poly([0, 0, -1]), (0, 1, 2)), ((0, 2, 1), True))
        quad = self.poly([0, 0, 1])
        quad.pos = np.vstack([quad.pos, [10, 10, 0]])
        self.assertEqual(model3.corners(quad), [(0, 1, 2), (1, 3, 2)])

    def test_mesh(self):
        m = model3.Model(model_bytes(), CONSTANTS)
        mesh = model3.Mesh(m.build(m.fk(), skin_info=True))
        self.assertEqual(mesh.pages, [(0, 19200), (1, 19200)])
        self.assertEqual(len(mesh.triangles), 1 + 2 + 1 + 2 + 1 + 1 + 2)
        self.assertEqual(sum(mesh.flips[False]) + sum(mesh.flips[True]), len(mesh.triangles))
        for t in mesh.triangles:
            face = np.cross(t.corners[1].pos - t.corners[0].pos, t.corners[2].pos - t.corners[0].pos)
            self.assertGreaterEqual(face @ sum(c.nrm for c in t.corners), 0)
        blend = [c for t in mesh.triangles for c in t.corners if len(c.sources) == 2]
        self.assertTrue(blend and all(sorted(s for s, _, _ in c.sources) == [1, 2] for c in blend))
        self.assertEqual(mesh.atlas_uv(1, (128, 64)), (0.5, (256 + 64) / 512.0))


# ------------------------------------------------------------------------------------------------ textures
def tim(bpp_mode, clut_rect, clut, rect, image):
    """A TIM: bpp_mode 0 (4-bit) / 1 (8-bit) / 2 (15-bit), with a CLUT when clut_rect is given."""
    out = struct.pack('<II', model3.TIM_MAGIC, bpp_mode | (8 if clut_rect else 0))
    if clut_rect:
        out += struct.pack('<I4H', 12 + 2 * len(clut), *clut_rect) + struct.pack('<%dH' % len(clut), *clut)
    words = [w for row in image for w in row]
    return out + struct.pack('<I4H', 12 + 2 * len(words), *rect) + struct.pack('<%dH' % len(words), *words)


def nibbles(idx):
    return [idx[i] | idx[i + 1] << 4 | idx[i + 2] << 8 | idx[i + 3] << 12 for i in range(0, len(idx), 4)]


RED, GREEN, BLUE, STP_BLACK = 0x001F, 0x03E0, 0x7C00, 0x8000


class Textures(unittest.TestCase):

    def setUp(self):
        clut4 = [0, RED, GREEN, BLUE, STP_BLACK] + [0x1234] * 11
        row0 = nibbles([0, 1, 2, 3, 4, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2])
        row1 = nibbles([3] * 16)
        clut8 = [(7 * i) & 0x7FFF for i in range(256)]
        img8 = [[1 | 255 << 8, 2 | 3 << 8]]                           # 8-bit indices 1, 255, 2, 3
        self.blob = (tim(0, (0, 0, 16, 1), clut4, (0, 0, 4, 2), [row0, row1]) +
                     tim(1, (16, 1, 256, 1), clut8, (64, 0, 2, 1), img8))
        self.vram = model3.Vram(model3.tims(self.blob), CONSTANTS)

    def test_tims(self):
        ts = model3.tims(self.blob + b'junk')
        self.assertEqual([(t.bpp, t.clut_rect, t.rect) for t in ts], [(4, (0, 0, 16, 1), (0, 0, 4, 2)),
                                                                       (8, (16, 1, 256, 1), (64, 0, 2, 1))])
        self.assertEqual(ts[1].end, len(self.blob))

    def test_placement_and_texels(self):
        # images at x + 64: the 4-bit one = page 1 (x 64), the 8-bit one at x 128 = page 2 | 8-bit (0x82)
        # CLUTs at y + 300: id 300 * 64 + 0 = 19200 and 301 * 64 + 1 = 19265
        self.assertEqual(self.vram.words[300, 1], RED)
        self.assertEqual(list(self.vram.texel(1, 19200, [0, 1, 2, 3, 4, 8, 12, 0], [0, 0, 0, 0, 0, 0, 0, 1])),
                         [0, RED, GREEN, BLUE, STP_BLACK, RED, GREEN, BLUE])
        self.assertEqual(list(self.vram.texel(0x82, 19265, [0, 1, 2, 3], [0, 0, 0, 0])), [7, 255 * 7, 14, 21])
        self.assertEqual(int(self.vram.texel(0x100 | 2, 0, 1, 0)), 2 | 3 << 8)    # 15-bit: the word itself

    def test_page(self):
        page = self.vram.page(1, 19200)
        self.assertEqual(page.shape, (256, 256, 4))
        self.assertEqual(list(page[0, 0]), [0, 0, 0, 0])              # colour 0: transparent
        self.assertEqual(list(page[0, 1]), [255, 0, 0, 255])
        self.assertEqual(list(page[0, 3]), [0, 0, 255, 255])
        self.assertEqual(list(page[0, 4]), [0, 0, 0, 255])            # black with the STP bit: opaque
        atlas = self.vram.atlas([(0, 19200), (1, 19200)])
        self.assertEqual(atlas.shape, (512, 256, 4))
        np.testing.assert_array_equal(atlas[256:], page)


class FromProgram(unittest.TestCase):

    def program(self):
        p = TA.FakeProgram()
        n = len(CONSTANTS.draw)
        p.i_type(model3.DRAW_COUNT, anim3.OP_SLTI, 16, 2, n)
        p.put(model3.DRAW_RECORDS, bytes(r for r, _, _ in CONSTANTS.draw))
        p.put(model3.DRAW_SLOTS, bytes(s for _, s, _ in CONSTANTS.draw))
        p.put(model3.DRAW_SECOND, bytes(int(t) for _, _, t in CONSTANTS.draw))
        p.i_type(model3.PROCEDURAL, anim3.OP_SLTI, 18, 2, CONSTANTS.procedural)
        p.i_type(model3.TIM_X, anim3.OP_ADDIU, 2, 4, CONSTANTS.tim_x)
        p.i_type(model3.CLUT_Y, anim3.OP_ADDIU, 3, 3, CONSTANTS.clut_y)
        p.i_type(model3.TPAGE_BASE, anim3.OP_LUI, 0, 24, CONSTANTS.tpage_base)
        p.i_type(model3.CLUT_BASE, anim3.OP_LUI, 0, 25, CONSTANTS.clut_base)
        return p

    def test_round_trip(self):
        got = model3.Constants.from_exe(self.program().exe())
        self.assertEqual(got.draw, CONSTANTS.draw)
        self.assertEqual((got.procedural, got.tim_x, got.clut_y, got.tpage_base, got.clut_base),
                         (CONSTANTS.procedural, CONSTANTS.tim_x, CONSTANTS.clut_y, CONSTANTS.tpage_base,
                          CONSTANTS.clut_base))

    def test_wrong_program(self):
        p = self.program()
        p.i_type(model3.TIM_X, anim3.OP_SLTI, 2, 4, 64)
        with self.assertRaises(ValueError):
            model3.Constants.from_exe(p.exe())


if __name__ == '__main__':
    unittest.main()
