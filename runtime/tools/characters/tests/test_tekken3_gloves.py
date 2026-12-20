"""Unit tests of ttt2char.tekken3.gloves3 (a TTT2 fighter's boxing gloves put on a Tekken 3 fighter's 3DS look) on
made-up data only: a made-up skeleton (the hand bones by structure), made-up polygons and skins (which polygons are
the gloves), made-up boxes for the gloves, the Tekken 3 hands and the look's forearms (size, place, the forearm drawn
into the cuff, the skin, the hands under the gloves), made-up textures and materials (the colour). No game files.

    python3 -m unittest tools/characters/tests/test_tekken3_gloves.py
"""
import os
import sys
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.tekken3 import gloves3 as G, look3ds as L, model3, skeleton3  # noqa: E402

HAND = {'R': L.ARMS['R'][3], 'L': L.ARMS['L'][3]}
FORE = {'R': L.ARMS['R'][2], 'L': L.ARMS['L'][2]}


# ------------------------------------------------------------------------------------------------ made-up pieces
def skeleton():
    """A made-up TTT2 skeleton: a root, then per side the arm chain (as skeleton3.SLOT_BONE names the slots' bones),
    a finger under the hand and a twist helper under the forearm at the hand's joint; a bone elsewhere."""
    names, parent, t = ['root'], [-1], [(0.0, 0.0, 0.0)]

    def add(name, par, pos):
        names.append(name)
        parent.append(names.index(par))
        t.append(pos)
    for side, out in (('R', -1.0), ('L', 1.0)):
        clav, upper, fore, hand = (skeleton3.SLOT_BONE[s] for s in L.ARMS[side])
        add(clav, 'root', (out * 50.0, 1400.0, 0.0))
        add(upper, clav, (out * 100.0, 0.0, 0.0))
        add(fore, upper, (out * 200.0, 0.0, 0.0))
        add(hand, fore, (out * 200.0, 0.0, 0.0))
        add('finger ' + side, hand, (out * 40.0, 0.0, 0.0))
        add('twist ' + side, fore, (out * 200.0, 0.0, 0.0))
    add('elsewhere', 'root', (0.0, 900.0, 0.0))
    n = len(names)
    return {'names': names, 'parent': parent, 't': np.array(t, np.float32), 'r': np.zeros((n, 3), np.float32)}


def verts(bones, weights, pos=None):
    n = len(bones)
    v = np.zeros(n, [('pos', '<f4', 3), ('bones', '<i4', 4), ('w', '<f4', 4)])
    v['bones'] = bones
    v['w'] = weights
    if pos is not None:
        v['pos'] = pos
    return v


def box(lo, hi):
    """The 8 corners and 12 triangles (outward) of an axis-aligned box."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    c = np.array([[(hi if (k >> a) & 1 else lo)[a] for a in range(3)] for k in range(8)])
    tris = np.array([(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4),
                     (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5)])
    return c, tris


JOINTS = {3: -35.0, 4: -60.0, 5: -130.0, 6: -210.0, 7: 35.0, 8: 60.0, 9: 130.0, 10: 210.0}
Y, Z = 550.0, 100.0


def tpose():
    """A made-up Tekken 3 T-pose: the arm joints along x at (Y, Z); per hand slot a box glove 100 mm past the wrist,
    100 tall, 100 deep (game space: model3.AXES turned back)."""
    tp = types.SimpleNamespace(joints={s: np.array([x, Y, Z]) for s, x in JOINTS.items()}, polys=[])
    for side, out in G.OUT.items():
        jx = JOINTS[HAND[side]]
        corners, _ = box((jx + out * 1, Y - 50, Z - 50), (jx + out * 100, Y + 50, Z + 50))
        tp.polys.append(types.SimpleNamespace(pos=[model3.AXES @ p for p in corners],
                                              src=[[(HAND[side], 0, 1.0)]] * len(corners)))
    return tp


DONOR_J = {'R': np.array([-500.0, 1400.0, 0.0]), 'L': np.array([500.0, 1400.0, 0.0])}


def gloves(palette=True):
    """Made-up donor gloves: per side a box from 50 mm before the wrist to 150 past it, 150 tall and deep, centred on
    the donor's wrist joint (one polygon holding both hands)."""
    pos, tris = [], []
    for side, out in G.OUT.items():
        j = DONOR_J[side]
        a, b = j[0] - out * 50, j[0] + out * 150
        c, t = box((min(a, b), j[1] - 75, j[2] - 75), (max(a, b), j[1] + 75, j[2] + 75))
        tris.append(t + sum(len(p) for p in pos))
        pos.append(c)
    part = G.Part()
    part.pos = np.concatenate(pos)
    part.nrm = np.tile([0.0, 1.0, 0.0], (len(part.pos), 1))
    part.uv = np.zeros((len(part.pos), 2))
    part.tris = np.concatenate(tris)
    part.material = {'props': [], 'textures': [{'id': 1}]}
    part.textures = [(np.full((4, 4, 4), 128, np.uint8), 0)]
    part.palette = palette
    return G.Gloves([part], dict(DONOR_J))


def rebound():
    """A made-up look: per side a thin square tube (the forearm and hand) along x at the joints' (Y, Z), rings at
    |x| 100, 190, 230, 260; skinned by the look's arm rule; plus one body vertex."""
    pos, tris, shares, slots = [], [], [], []
    rings = (100.0, 190.0, 230.0, 260.0)
    for side, out in G.OUT.items():
        first = len(pos)
        for x in rings:
            for dy, dz in ((-5, -5), (5, -5), (5, 5), (-5, 5)):
                pos.append((out * x, Y + dy, Z + dz))
                s = np.zeros(len(L.PARTS))
                s[L.PARTS.index('arm ' + side)] = 1.0
                shares.append(s)
                slots.append(G.arm_slots(out * x, side, {k: np.array([v, Y, Z]) for k, v in JOINTS.items()}))
        for r in range(len(rings) - 1):
            for k in range(4):
                a, b = first + 4 * r + k, first + 4 * r + (k + 1) % 4
                tris += [(a, b, b + 4), (a, b + 4, a + 4)]
    pos.append((0.0, 900.0, 0.0))
    s = np.zeros(len(L.PARTS))
    s[L.PARTS.index('body')] = 1.0
    shares.append(s)
    slots.append({skeleton3.TORSO: 1.0})
    r = types.SimpleNamespace()
    r.pos = np.array(pos, np.float64)
    r.nrm = np.tile([0.0, 1.0, 0.0], (len(pos), 1))
    r.uv = np.zeros((len(pos), 2))
    r.shares = np.array(shares)
    r.slots = slots
    r.meshes = [(0, len(pos), np.array(tris, np.int64), 'skin')]
    return r


# ------------------------------------------------------------------------------------------------ the donor's gloves
class TestDonor(unittest.TestCase):
    def test_hand_bones_by_structure(self):
        bon = skeleton()
        hands, hand = G.hand_bones(bon)
        idx = {n: i for i, n in enumerate(bon['names'])}
        for side in 'RL':
            self.assertEqual(hand[side], idx[skeleton3.SLOT_BONE[HAND[side]]])
            self.assertIn(idx['finger ' + side], hands)             # under the hand
            self.assertIn(idx['twist ' + side], hands)              # at the hand's joint
            self.assertNotIn(idx[skeleton3.SLOT_BONE[FORE[side]]], hands)
        self.assertNotIn(idx['elsewhere'], hands)

    def test_glove_polys_only_on_the_hands(self):
        hands = {4, 5, 6}
        on = {'verts': verts([[4, 5, 0, 0], [6, 0, 0, 0]], [[0.5, 0.5, 0, 0], [1, 0, 0, 0]]), 'materials': [{}]}
        # bone 1 only with no weight: still on the hands
        idle = {'verts': verts([[4, 1, 0, 0]], [[1, 0, 0, 0]]), 'materials': [{}]}
        off = {'verts': verts([[4, 2, 0, 0]], [[0.5, 0.5, 0, 0]]), 'materials': [{}]}
        bare = {'verts': verts([[4, 0, 0, 0]], [[1, 0, 0, 0]]), 'materials': []}
        model = {'meshes': [{'polys': [on, off]}, {'polys': [idle, bare]}]}
        self.assertEqual(G.glove_polys(model, hands), [on, idle])

    def test_find_without_the_fighter_says_one_line(self):
        said = []

        class Archives:
            def read_name(self, name):
                raise KeyError(name)
        self.assertIsNone(G.find(Archives(), 'xyz', log=said.append))
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith(L.LOG_PREFIX))
        self.assertIsNone(G.find(Archives(), None, log=said.append))
        self.assertEqual(len(said), 1)


# ------------------------------------------------------------------------------------------------ size and place
class TestFit(unittest.TestCase):
    def test_scale_is_the_ratio_of_the_gloves(self):
        self.assertAlmostEqual(G.scale(gloves(), None, tpose()), 100.0 / 150.0, places=6)

    def test_scale_none_without_hands(self):
        tp = tpose()
        tp.polys = []
        self.assertIsNone(G.scale(gloves(), None, tp))

    def test_shift_centres_the_cuff_on_the_forearm(self):
        j = np.array([-200.0, 0.0, 0.0])
        cuff, _ = box((-190, -10, -10), (-180, 10, 10))
        arm = np.array([[-185.0, 7.0, -3.0], [-185.0, 13.0, -7.0], [-100.0, 50.0, 50.0]])   # the last: far before
        np.testing.assert_allclose(G.shift_of(cuff, arm, j, -1.0), [0.0, 10.0, -5.0])
        np.testing.assert_allclose(G.shift_of(cuff, arm[:0], j, -1.0), [0.0, 0.0, 0.0])

    def test_into_cuff_draws_points_onto_the_ellipse(self):
        j = np.array([-200.0, 0.0, 0.0])
        cuff, _ = box((-200, -20, -10), (-180, 20, 10))
        pts = np.array([[-190.0, 40.0, 0.0],       # in the cuff's reach, outside: drawn onto keep x half height
                        [-190.0, 5.0, 2.0],        # inside: kept
                        [-100.0, 40.0, 0.0]])      # long before the cuff (past the taper): kept
        out = G.into_cuff(pts, cuff, j, -1.0, keep=0.5, taper=1.0)
        np.testing.assert_allclose(out[0], [-190.0, 10.0, 0.0])
        np.testing.assert_allclose(out[1:], pts[1:])

    def test_inside_a_closed_box_and_an_open_tube(self):
        c, t = box((0, 0, 0), (10, 10, 10))
        tris = [c[t]]
        self.assertEqual(list(G.inside([[5, 5, 5], [15, 5, 5], [5, 15, 5]], tris)), [True, False, False])
        # a tube open at both ends along x (a cuff): the rays across all meet its wall
        tube = c[t[[0, 1, 2, 3, 4, 5, 6, 7]]]        # the four sides across y and z, no end caps
        self.assertTrue(G.inside([[3, 5, 6]], [tube])[0])
        self.assertEqual(int(G.crossings([[3, 5, 6]], (0, 1, 0), tube)[0]), 1)     # (off the faces' diagonals)

    def test_samples_hold_the_corners(self):
        tri = np.array([[[0, 0, 0], [4, 0, 0], [0, 4, 0]]], float)
        s = G.samples(tri)
        for corner in tri[0]:
            self.assertTrue(np.isclose(s, corner).all(1).any())
        self.assertEqual(len(s), (G.SAMPLES + 1) * (G.SAMPLES + 2) // 2)


# ------------------------------------------------------------------------------------------------ the skin
class TestSkin(unittest.TestCase):
    def joints(self):
        return {k: np.array([v, Y, Z]) for k, v in JOINTS.items()}

    def test_arm_ramps_default_unchanged(self):
        j = self.joints()
        for x in (100.0, 190.0, 210.0, 230.0):
            self.assertEqual(L.arm_ramps(x, 'R', j), L.arm_ramps(x, 'R', j, None))

    def test_arm_ramps_wrist_ends_the_hand_ramp(self):
        j = self.joints()
        band = L.BAND * (210.0 - 60.0)
        self.assertAlmostEqual(float(L.arm_ramps(170.0, 'R', j, wrist=170.0)[2]), 1.0)
        self.assertAlmostEqual(float(L.arm_ramps(170.0 - 2 * band, 'R', j, wrist=170.0)[2]), 0.0)
        self.assertAlmostEqual(float(L.arm_ramps(170.0, 'R', j)[2]), 0.0)   # the joint's own ramp: not yet

    def test_rewrist_moves_the_arm_share_only(self):
        j = self.joints()
        pos = np.array([[-100.0, Y, Z], [-185.0, Y, Z], [-185.0, Y, Z]])
        slots = [G.arm_slots(-100.0, 'R', j), G.arm_slots(-185.0, 'R', j),
                 {k: 0.5 * w for k, w in G.arm_slots(-185.0, 'R', j).items()}]
        slots[2][skeleton3.TORSO] = 0.5
        out = G.rewrist(pos, slots, j, {'R': 180.0, 'L': 180.0})
        self.assertEqual(out[0], slots[0])                                  # long before the rim: kept
        self.assertEqual(out[1], {HAND['R']: 1.0})                          # past the rim: the hand alone
        self.assertAlmostEqual(out[2][skeleton3.TORSO], 0.5)                # another part's share: kept
        self.assertAlmostEqual(out[2][HAND['R']], 0.5)
        self.assertAlmostEqual(sum(out[2].values()), 1.0)


class TestPutOn(unittest.TestCase):
    def setUp(self):
        self.r = rebound()
        self.n = len(self.r.pos)
        self.said = []
        self.fitted = G.put_on(gloves(), self.r, None, tpose(), log=self.said.append)

    def test_scale_rims_and_log(self):
        s = 100.0 / 150.0
        self.assertAlmostEqual(self.fitted.scale, s, places=6)
        for side in 'RL':
            self.assertAlmostEqual(self.fitted.rims[side], 210.0 - 50.0 * s, places=4)
            self.assertEqual(self.fitted.rooms[side][1], 0)                 # nothing of the forearm out
        self.assertEqual(len(self.said), 1)

    def test_gloves_on_the_hands_alone(self):
        (part, first), = self.fitted.parts
        self.assertEqual(first, self.n)
        self.assertEqual(len(self.r.pos), self.n + len(part.pos))
        for v in range(first, len(self.r.pos)):
            self.assertEqual(self.r.slots[v], {HAND['R' if self.r.pos[v, 0] < 0 else 'L']: 1.0})
        # placed: scaled about the donor's wrist onto the Tekken 3 one's
        glove = self.r.pos[first:]
        right = glove[glove[:, 0] < 0]
        self.assertAlmostEqual(float(right[:, 0].min()), -210.0 - 150.0 * self.fitted.scale, places=4)
        self.assertAlmostEqual(float(right[:, 1].mean()), Y, places=4)
        self.assertIn((G.NAME, 0), self.r.own)
        self.assertEqual(self.r.meshes[-1][3], (G.NAME, 0))

    def test_the_look_under_the_gloves(self):
        # rings 230 / 260 lie past the wrist: their tube segment (8 triangles a side) is left out
        self.assertEqual(self.fitted.covered, 16)
        self.assertEqual(len(self.r.meshes[0][2]), 3 * 8 * 2 - 16)
        for v in range(self.n):
            x = abs(self.r.pos[v, 0])
            if self.r.shares[v, L.PARTS.index('body')] > 0:
                self.assertEqual(self.r.slots[v], {skeleton3.TORSO: 1.0})
            elif x >= self.fitted.rims['R']:
                self.assertEqual(len(self.r.slots[v]), 1)                    # in the cuff: the hand alone
                self.assertIn(list(self.r.slots[v])[0], (HAND['R'], HAND['L']))
            elif x < 120:
                self.assertNotIn(HAND['R'], self.r.slots[v])
                self.assertNotIn(HAND['L'], self.r.slots[v])

    def test_no_hands_no_gloves(self):
        r = rebound()
        tp = tpose()
        tp.polys = []
        said = []
        self.assertIsNone(G.put_on(gloves(), r, None, tp, log=said.append))
        self.assertEqual(len(said), 1)
        self.assertEqual(len(r.pos), self.n)


# ------------------------------------------------------------------------------------------------ colours
class TestColour(unittest.TestCase):
    def test_coloured_as_ttt2_colours_cloth(self):
        img = np.zeros((2, 2, 4), np.uint8)
        img[..., :3] = 64
        img[..., 3] = 7
        out = G.coloured(img, (1.0, 0.5, 0.0))
        np.testing.assert_array_equal(out[0, 0], [128, 64, 0, 255])       # 2 x grey x colour, opaque

    def test_images_colour_the_palette_polygons_only(self):
        cloth, tape = gloves().parts[0], gloves(palette=False).parts[0]
        tape.textures = [(np.full((2, 2, 4), 200, np.uint8), 0)]
        fitted = types.SimpleNamespace(parts=[(cloth, 0), (tape, 8)])
        out = G.images(fitted, (1.0, 0.0, 0.0))
        self.assertEqual(int(out[(G.NAME, 0)][0, 0, 0]), 255)
        self.assertEqual(int(out[(G.NAME, 0)][0, 0, 1]), 0)
        np.testing.assert_array_equal(out[(G.NAME, 1)], tape.textures[0][0])
        grey = G.images(fitted, None)[(G.NAME, 0)]
        np.testing.assert_array_equal(grey, cloth.textures[0][0])

    def test_material_palette_off_and_own_textures(self):
        part = gloves().parts[0]
        part.material = {'props': [(G.PALETTE, [0.5, 0.5, 0.5, 9.0]), ('other', [1.0, 2.0, 3.0, 4.0])],
                         'textures': [{'id': 1}, {'id': 2}, {'id': 3}]}
        normal = np.zeros((4, 4, 4), np.uint8)
        normal[..., 1] = normal[..., 3] = 128
        part.textures = [(np.zeros((4, 4, 4), np.uint8), 0), (normal, 2), (np.full((4, 4, 4), 90, np.uint8), 2)]
        added = []

        class Bank:
            def add(self, key, rgba, fmt):
                added.append((key, fmt))
                return 100 + len(added)
        template = [{'props': [(G.PALETTE, [0.0, 0.0, 0.0, 0.0])]}]
        mat = G.material(part, template, 55, Bank(), 'n')
        self.assertEqual(dict(mat['props'])[G.PALETTE], [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(dict(mat['props'])['other'], [1.0, 2.0, 3.0, 4.0])
        self.assertEqual([t['id'] for t in mat['textures']], [55, 101, 102])
        self.assertEqual(added, [(('nrm', 'n', 1), 2), ((G.NAME, 'n', 2), 2)])
        self.assertEqual(part.material['textures'][0]['id'], 1)            # the donor's own left as it was


if __name__ == '__main__':
    unittest.main()
