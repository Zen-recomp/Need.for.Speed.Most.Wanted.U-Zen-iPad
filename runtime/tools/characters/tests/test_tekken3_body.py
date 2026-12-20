"""Unit tests of ttt2char.tekken3.skeleton3 (the pack skeleton: T-pose, joints, tail, skin weights, springs) and
ttt2char.tekken3.body3 (texel charts, atlas packing, the .nud / .nut of a model) on made-up data: a small TTT2-style
donor skeleton built here (TTT2's axis conventions, made-up lengths), a stand-in Tekken 3 model with the matrix
slots of the format (made-up offsets and a box of geometry per slot) and made-up texture pages. No game files.

    python3 -m unittest tools/characters/tests/test_tekken3_body.py
"""
import collections
import copy
import os
import struct
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.convert import skeleton as cskeleton  # noqa: E402
from ttt2char.tekken3 import body3, model3, skeleton3  # noqa: E402
from ttt2char.ttt2 import bone, mop, nud, nut  # noqa: E402

AXES = model3.AXES
X, Y, Z = np.eye(3)


def cols(*axes):
    return np.stack(axes, 1)


# ------------------------------------------------------------------------------------------------ a donor
# TTT2's bind frames by bone kind (columns = the bone's local x, y, z in model space)
FRAMES = {'MUNE': cols(Y, Z, X), 'KOSHI': cols(-Y, -Z, X), 'HEAD': cols(Z, X, Y), 'SAKOTSU_R': cols(-X, -Y, Z),
          'SAKOTSU_L': cols(X, Y, Z), 'ARM_R': cols(-X, -Z, -Y), 'ARM_L': cols(X, -Z, Y), 'LEG': cols(-Y, -Z, X),
          'TAIL': cols(-Z, Y, X)}


def donor_skeleton():
    """A made-up TTT2 skeleton with every bone skeleton.build and skeleton3 name: (name, parent, position, frame)."""
    B = []

    def add(name, parent, pos, frame=None):
        B.append((name, parent, np.array(pos, float), FRAMES.get(frame, np.eye(3))))
    add('HARA_ROT1', None, (0, 1000, 0))
    add('MUNE1_jnt', 'HARA_ROT1', (0, 1000, 0), 'MUNE')
    add('MUNE2_jnt', 'MUNE1_jnt', (0, 1100, 0), 'MUNE')
    add('KOSHI_jnt', 'HARA_ROT1', (0, 1000, 0), 'KOSHI')
    add('KUBI_jnt', 'MUNE2_jnt', (0, 1300, 0), 'HEAD')
    add('ATAMA_jnt', 'KUBI_jnt', (0, 1400, 0), 'HEAD')
    for s, x in (('R', -1), ('L', 1)):
        add('SAKOTSU_%s_jnt' % s, 'MUNE2_jnt', (x * 80, 1300, 0), 'SAKOTSU_' + s)
        add('KATA_%s_jnt' % s, 'SAKOTSU_%s_jnt' % s, (x * 160, 1300, 0), 'ARM_' + s)
        add('UDE_%s_jnt' % s, 'KATA_%s_jnt' % s, (x * 380, 1300, 0), 'ARM_' + s)
        add('TE_%s_jnt' % s, 'UDE_%s_jnt' % s, (x * 560, 1300, 0), 'ARM_' + s)
    for s, x in (('R', -1), ('L', 1)):
        add('MOMO_%s_jnt' % s, 'KOSHI_jnt', (x * 90, 900, 0), 'LEG')
        add('HIZA_%s_jnt' % s, 'MOMO_%s_jnt' % s, (x * 90, 500, 0), 'LEG')
        add('ASHI_%s_jnt' % s, 'HIZA_%s_jnt' % s, (x * 90, 100, 0), 'LEG')
    for s, x in (('R', -1), ('L', 1)):
        add('TSUMASAKI_%s_jnt' % s, 'ASHI_%s_jnt' % s, (x * 90, 40, 140))
    add('KUBI_jnt_assist', 'MUNE2_jnt', (0, 1390, 0))
    add('ATAMA_jnt_assist', 'KUBI_jnt_assist', (0, 1500, 0))
    add('KUBI_Joint', 'KUBI_jnt_assist', (0, 1390, 0))
    add('ATAMA_Joint', 'ATAMA_jnt_assist', (0, 1500, 0))
    for k, f in enumerate(cskeleton.FACE):
        add(f, 'ATAMA_Joint', (0, 1520 + k, 60))
    add('KATA_50_R', 'KATA_R_jnt', (-270, 1300, 0))                  # a helper along the upper arm
    add('HITO3_R', 'TE_R_jnt', (-620, 1300, 20))                     # a finger
    add('OPT600_JOEY', 'HARA_ROT1', (0, 900, 150))
    for k, (o, p) in enumerate(zip(skeleton3.TAIL_OPT, [(0, 750, -250), (0, 400, -450), (0, 200, -650),
                                                        (0, 120, -850)])):
        add('OPT%d_TAIL%d' % (o, k), 'KOSHI_jnt' if k == 0 else 'OPT%d_TAIL%d' % (skeleton3.TAIL_OPT[k - 1], k - 1),
            p, 'TAIL')
    names = [b[0] for b in B]
    idx = {n: i for i, n in enumerate(names)}
    n = len(B)
    parent = [idx[b[1]] if b[1] else -1 for b in B]
    t, r = np.zeros((n, 3)), np.zeros((n, 3))
    for i, (_, p, pos, R) in enumerate(B):
        if parent[i] < 0:
            t[i], r[i] = pos, bone.euler_xyz_from_matrix(R)
        else:
            Rp, Pp = B[parent[i]][3], B[parent[i]][2]
            t[i], r[i] = Rp.T @ (pos - Pp), bone.euler_xyz_from_matrix(Rp.T @ R)
    s = np.full((n, 3), 0.95)
    for f in cskeleton.FACE + ['KUBI_Joint', 'ATAMA_Joint']:
        s[idx[f]] = 1.0
    return dict(v1=1, v2=100, b0c=b'\x00\x03\x00\x06', scale=0.95, hdr_tail=bytes(12), parent=parent,
                t=t.astype(np.float32), r=r.astype(np.float32), opt=[600] + list(skeleton3.TAIL_OPT),
                params=[1.0] * 8, names_raw=None, names=['cha:' + x for x in names], s=s.astype(np.float32),
                tail=b'')


# ------------------------------------------------------------------------------------------------ a model
class FakeConstants:
    """model3.Constants' draw list (draw index -> (record, slot, second mesh)) and the first procedural index."""

    def __init__(self):
        self.draw = [(s, s, False) for s in range(20)]
        self.procedural = 18


class FakeModel:
    """A stand-in for model3.Model with Tekken 3's matrix slots: joints, rest rotations of the 2 tail slots, fk
    (model3.Model.fk itself) and build (a box per slot, rigid; one 0.5 / 0.5 corner across the right elbow)."""

    scale_percent = 50

    def __init__(self):
        self.constants = FakeConstants()
        q = lambda *v: AXES @ np.array(v, float)          # an offset in TTT2-like terms -> game space
        off = {0: q(0, 0, 0), 1: q(0, 0, 0), 11: q(0, 0, 0), 2: q(120, 0, 0),
               3: q(30, -60, 40), 7: q(30, -60, -40), 4: q(25, 0, 0), 8: q(25, 0, 0), 5: q(70, 0, 0),
               9: q(70, 0, 0), 6: q(70, 0, 0), 10: q(70, 0, 0), 12: q(60, 0, 40), 15: q(60, 0, -40),
               13: q(180, 0, 0), 16: q(180, 0, 0), 14: q(180, 0, 0), 17: q(180, 0, 0), 18: q(150, 200, 0),
               19: q(300, 0, 0)}
        parent = {0: None, 1: 0, 11: 0, 2: 1, 3: 1, 7: 1, 4: 3, 5: 4, 6: 5, 8: 7, 9: 8, 10: 9, 12: 11, 13: 12,
                  14: 13, 15: 11, 16: 15, 17: 16, 18: 11, 19: 18}
        self.joints = {s: model3.Joint(s, s, parent[s], off[s]) for s in parent}
        self.parts = []

    def slots(self):
        return sorted(self.joints)

    def rest_rotations(self):
        # the tail straight back from the hips: the pelvis's T-pose frame (FLIP of KOSHI's) -> x back
        pelvis = FRAMES['KOSHI'] @ skeleton3.FLIP
        tail = FRAMES['TAIL']
        return {18: AXES @ pelvis.T @ tail @ AXES, 19: np.eye(3)}

    def fk(self, local=None, root=None):
        return model3.Model.fk(self, local, root)

    def build(self, world, skin_info=False):
        polys = []
        for s in self.slots():
            if s == 0:
                continue
            R, T = world[s]
            ln = 300.0 if s == 19 else 40.0
            ql = [AXES @ np.array(v, float) for v in ((0, -10, 8), (ln, -10, 8), (0, 10, 8), (ln, 10, 8))]
            if s in (14, 17):                    # a foot: a sole 40 below the ankle
                ql = [AXES @ np.array(v, float) for v in ((-20, -40, 10), (60, -40, 10), (-20, -40, -10),
                                                          (60, -40, -10))]
            pos = np.array([R @ v + T for v in ql])
            src = [[(s, v, 1.0)] for v in ql]
            if s == 5:                           # the elbow corner: half upper arm, half forearm
                R4, T4 = world[4]
                v4 = R4.T @ (pos[0] - T4)
                src[0] = [(4, v4, 0.5), (5, ql[0], 0.5)]
            for tri in ((0, 1, 2), (1, 3, 2)):
                p = model3.Polygon()
                p.part, p.slot, p.kind, p.ds, p.bias = s, s, 'C', False, 0
                p.pos = pos[list(tri)]
                face = np.cross(p.pos[1] - p.pos[0], p.pos[2] - p.pos[0])
                p.nrm = np.tile(face / np.linalg.norm(face), (3, 1))
                p.uv = np.array([(8 * (s % 8), 8 * (s // 8)), (8 * (s % 8) + 6, 8 * (s // 8)),
                                 (8 * (s % 8), 8 * (s // 8) + 6)], float)[[0, 1, 2]]
                p.tpage, p.clut = (7 if s == 2 else 5), 1
                p.vidx = tri
                p.src = [src[i] for i in tri] if skin_info else None
                polys.append(p)
        return polys


class FakeVram:
    """Texture pages: page 5 opaque colours, page 7 with transparent (colour 0) texels in the corner and under the
    head's triangles (FakeModel: u 16-22, v 0-6)."""

    def page(self, tpage, clut):
        img = np.zeros((model3.PAGE, model3.PAGE, 4), np.uint8)
        u, v = np.meshgrid(np.arange(model3.PAGE), np.arange(model3.PAGE))
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = u, v, tpage * 20, 255
        if tpage == 7:
            img[:4, :4, 3] = 0
            img[:3, 16:19, 3] = 0
        return img


def template():
    tex = lambda: dict(id=0, pad4=bytes(6), map=0, wrap_s=3, wrap_t=3, min=1, mag=1, mip=4, b17=0, tail=bytes(6))
    mat = dict(flags=0x24400099, zero=0, src=0, dst=0, alpha_test=0, alpha_func=0, ref=0, cull=0x405, u1=0, u2=0,
               zoff=0, textures=[tex(), tex(), tex()], props=[('NU_vReg_00', [0.5, 1.0, 0.0, 10.0])])
    slots = [dict(fmt=0, mean=np.array([100, 100, 100, 255]), texture=None),
             dict(fmt=2, mean=np.array([0, 128, 0, 128]), texture=None),
             dict(fmt=2, mean=np.array([10, 20, 30, 255]), texture=None)]
    cut = copy.deepcopy(mat)
    cut.update(alpha_test=2, alpha_func=4, ref=64)
    return {'skin': (mat, 0x13, slots), 'skin_alpha': (cut, 0x13, slots)}


def made():
    donor = donor_skeleton()
    model = FakeModel()
    bon, tp = skeleton3.build(model, donor)
    return donor, model, bon, tp


# ------------------------------------------------------------------------------------------------ skeleton3
class TestTPose(unittest.TestCase):
    def setUp(self):
        self.donor, self.model, self.bon, self.tp = made()

    def test_frames_are_rotations_and_follow_the_donor(self):
        W = bone.world_matrices(self.donor)
        idx = skeleton3.names(self.donor)
        for s, R in self.tp.frames.items():
            self.assertTrue(np.allclose(R.T @ R, np.eye(3), atol=1e-6), s)
            self.assertAlmostEqual(np.linalg.det(R), 1.0, places=6)
        self.assertTrue(np.allclose(self.tp.frames[1], W[idx['MUNE2_jnt']][:3, :3] @ skeleton3.FLIP, atol=1e-5))
        self.assertTrue(np.allclose(self.tp.frames[3], W[idx['SAKOTSU_R_jnt']][:3, :3], atol=1e-5))
        self.assertTrue(np.allclose(self.tp.frames[14], skeleton3.FOOT))
        self.assertTrue(np.allclose(self.tp.frames[6], self.tp.frames[5]))        # a straight wrist

    def test_stands_on_the_floor_arms_out_legs_down(self):
        j = self.tp.joints
        self.assertTrue(np.allclose(j[0][[0, 2]], 0, atol=1e-6))
        self.assertAlmostEqual(j[0][1], self.tp.height, places=6)
        self.assertAlmostEqual(self.tp.height, 180 + 180 + 40 + 60, places=4)    # thigh offset, shin, foot, sole
        for right, left in ((6, 10), (5, 9)):
            self.assertLess(j[right][0], -50)                                    # the right arm on -X
            self.assertGreater(j[left][0], 50)
        self.assertLess(j[12][0], 0)
        self.assertGreater(j[15][0], 0)
        self.assertAlmostEqual(j[14][1], 40.0, places=4)                         # ankle over the sole
        self.assertLess(j[19][2], j[18][2])                                      # the tail goes back
        self.assertTrue(np.allclose(self.tp.toes['R'], [j[14][0], 0.0, j[14][2] + 60], atol=1e-4))

    def test_the_mesh_is_bound_in_the_pose(self):
        feet = [AXES @ p for t in self.tp.polys for p in t.pos if t.slot in (14, 17)]
        self.assertAlmostEqual(min(p[1] for p in feet), 0.0, places=6)


class TestBuild(unittest.TestCase):
    def setUp(self):
        self.donor, self.model, self.bon, self.tp = made()
        self.W = bone.world_matrices(self.bon)
        self.idx = skeleton3.names(self.bon)

    def P(self, name):
        return self.W[self.idx[name]][:3, 3]

    def test_keeps_the_donors_bones(self):
        self.assertEqual(self.bon['names'], self.donor['names'])
        self.assertEqual(list(self.bon['parent']), list(self.donor['parent']))
        self.assertEqual(self.bon['opt'], self.donor['opt'])
        tail = {skeleton3.opt_bone(self.bon, o) for o in skeleton3.TAIL_OPT}
        for i in range(len(self.bon['names'])):
            if i not in tail:
                self.assertTrue(np.allclose(self.bon['r'][i], self.donor['r'][i]), self.bon['names'][i])

    def test_bones_sit_at_the_slots(self):
        for s, b in skeleton3.SLOT_BONE.items():
            if s == skeleton3.TORSO:
                b = 'MUNE1_jnt'
            self.assertTrue(np.allclose(self.P(b), self.tp.joints[s], atol=1e-3), b)
        for b in ('MUNE1_jnt', 'KOSHI_jnt', 'HARA_ROT1'):
            self.assertTrue(np.allclose(self.P(b), self.tp.joints[0], atol=1e-3))
        root, head = self.tp.joints[0], self.tp.joints[2]
        for b in ('MUNE2_jnt', 'KUBI_jnt'):          # on the root -> head line, at the donor's fractions
            d = self.P(b) - root
            self.assertTrue(np.allclose(np.cross(d, head - root), 0, atol=1e-2))
        self.assertAlmostEqual(np.linalg.norm(self.P('MUNE2_jnt') - root) / np.linalg.norm(head - root), 0.25, 4)
        self.assertTrue(np.allclose(self.P('TSUMASAKI_R_jnt'), self.tp.toes['R'], atol=1e-3))

    def test_scale_and_shrunk_offsets(self):
        scale = self.tp.height / skeleton3.BASE_HEIGHT
        self.assertAlmostEqual(self.bon['scale'], scale, places=5)
        self.assertAlmostEqual(float(self.bon['s'][self.idx['KOSHI_jnt']][0]), scale, places=5)
        r = scale / 0.95
        # a finger keeps the donor's offset to the hand, shrunk
        dW = bone.world_matrices(self.donor)
        di = skeleton3.names(self.donor)
        want = r * (dW[di['HITO3_R']][:3, 3] - dW[di['TE_R_jnt']][:3, 3])
        self.assertTrue(np.allclose(self.P('HITO3_R') - self.P('TE_R_jnt'), want, atol=1e-3))

    def test_tail_bones_lie_along_the_tail(self):
        tail = [skeleton3.opt_bone(self.bon, o) for o in skeleton3.TAIL_OPT]
        for k, i in enumerate(tail):
            self.assertTrue(np.allclose(self.W[i][:3, 3], self.tp.tail[k], atol=1e-3))
            x = self.W[i][:3, 0]
            d = self.tp.tail[k + 1] - self.tp.tail[k]
            self.assertAlmostEqual(float(x @ d / np.linalg.norm(d)), 1.0, places=5)
        self.assertTrue(np.allclose(self.tp.tail[1], self.tp.joints[19], atol=1e-6))
        self.assertAlmostEqual(self.tp.tail[4][2], self.tp.joints[19][2] - 300.0, places=3)     # the tip
        self.assertTrue(np.allclose(self.tp.tail[2], self.tp.tail[1] + (self.tp.tail[4] - self.tp.tail[1]) / 3))

    def test_writes_and_reads_back(self):
        again = bone.read(bone.write(self.bon))
        self.assertTrue(np.allclose(bone.world_matrices(again), self.W, atol=1e-3))


class TestWeights(unittest.TestCase):
    NODES = [np.array([0, 0, -100.0 * k]) for k in range(5)]

    def test_tail_weights(self):
        w = skeleton3.tail_weights
        self.assertEqual(w(np.array([0, 0, 0.0]), self.NODES), {0: 1.0})
        self.assertEqual(w(np.array([0, 0, -50.0]), self.NODES), {0: 1.0})
        mid = w(np.array([0, 5, -100.0]), self.NODES)
        self.assertAlmostEqual(mid[0], 0.5)
        self.assertAlmostEqual(mid[1], 0.5)
        q = w(np.array([0, 0, -175.0]), self.NODES)
        self.assertAlmostEqual(q[1], 0.75)
        self.assertAlmostEqual(q[2], 0.25)
        self.assertEqual(w(np.array([0, 0, -500.0]), self.NODES), {3: 1.0})

    def test_weights_map_sources(self):
        slot_bones = {0: 0, 4: 7, 5: 8, 11: 3}
        tail = [50, 51, 52, 53]
        w = skeleton3.weights([(4, None, 0.5), (5, None, 0.5)], np.zeros(3), slot_bones, tail, self.NODES, (18, 19))
        self.assertEqual(w, {7: 0.5, 8: 0.5})
        w = skeleton3.weights([(11, None, 0.5), (18, None, 0.5)], np.array([0, 0, -100.0]), slot_bones, tail,
                              self.NODES, (18, 19))
        self.assertAlmostEqual(w[3], 0.5)
        self.assertAlmostEqual(w[50], 0.25)
        self.assertAlmostEqual(w[51], 0.25)
        self.assertAlmostEqual(sum(w.values()), 1.0)


class TestSprings(unittest.TestCase):
    def test_tail_entries_retuned_and_colliders_scaled(self):
        donor, model, bon, tp = made()

        def entry(opt, p1, p2, length):
            r = bytearray(skeleton3.SPRING)
            struct.pack_into('>I11f', r, 0, opt, 30.0, p1, p2, length, 0.7, -0.7, 1.3, 0.2, 1, 1, 0)
            struct.pack_into('>I', r, 0x30, 0x60)
            return bytes(r)
        capsule = bytearray(skeleton3.CAPSULE)
        struct.pack_into('>3I', capsule, 0, 1, 74, 0)
        struct.pack_into('>3f', capsule, 32, 40.0, 0.0, 30.0)
        struct.pack_into('>3f', capsule, 48, 130.0, 130.0, 130.0)
        tail = struct.pack('>I', 1) + bytes(12) + bytes(capsule)
        recs = [entry(600, 50, 100, 300)] + [entry(o, 35, 40, 600 - 100 * k)
                                            for k, o in enumerate(skeleton3.TAIL_OPT)]
        donor_mop = mop.write(dict(records=recs, tail=tail))
        out = mop.read(skeleton3.springs(donor_mop, donor, bon))
        self.assertEqual(out['records'][0], recs[0])                  # other entries as they are

        def length(b):
            W = bone.world_matrices(b)
            p = [W[skeleton3.opt_bone(b, o)][:3, 3] for o in skeleton3.TAIL_OPT]
            return sum(np.linalg.norm(q - a) for a, q in zip(p, p[1:]))
        ratio = length(bon) / length(donor)
        for k, r in enumerate(out['records'][1:]):
            pull, p1, p2, ln = struct.unpack_from('>4f', r, 4)
            self.assertEqual(pull, skeleton3.TAIL_PULL)
            self.assertEqual((p1, p2), skeleton3.TAIL_SPRINGS[k])
            self.assertAlmostEqual(ln, (600 - 100 * k) * ratio, places=2)
            self.assertEqual(r[0x14:0x1c], recs[k + 1][0x14:0x1c])     # limits about Y kept
            z_max, z_min = struct.unpack_from('>2f', r, 0x1c)
            self.assertAlmostEqual(z_max, 1.3, places=5)               # the donor's minimum 0.2 held the rest off:
            self.assertAlmostEqual(z_min, -0.2, places=5)              # the range now holds the rest (0)
            self.assertEqual(r[0x24:], recs[k + 1][0x24:])            # the rest and flags kept
        size = bon['scale'] / 0.95
        self.assertAlmostEqual(struct.unpack_from('>f', out['tail'], 16 + 32)[0], 40.0 * size, places=3)
        self.assertAlmostEqual(struct.unpack_from('>f', out['tail'], 16 + 48)[0], 130.0 * size, places=3)
        self.assertEqual(struct.unpack_from('>I', out['tail'], 16 + 4)[0], 74)


# ------------------------------------------------------------------------------------------------ body3
class TestTexels(unittest.TestCase):
    def test_covered_texels(self):
        t = body3.covered_texels(np.array([(0, 0), (4, 0), (0, 4)], float))
        self.assertIn((0, 0), t)
        self.assertIn((1, 1), t)
        self.assertNotIn((3, 3), t)

    def test_cutout(self):
        page = FakeVram().page(7, 1)
        self.assertTrue(body3.cutout(np.array([(0, 0), (6, 0), (0, 6)], float), page))
        self.assertFalse(body3.cutout(np.array([(10, 10), (16, 10), (10, 16)], float), page))

    def test_charts_merge_overlapping_boxes(self):
        tris = [(0, np.array([(0, 0), (4, 0), (0, 4)], float)), (0, np.array([(5, 0), (9, 0), (5, 4)], float)),
                (0, np.array([(100, 100), (104, 100), (100, 104)], float)),
                (1, np.array([(0, 0), (4, 0), (0, 4)], float))]
        cs = body3.charts(tris, [body3.OPAQUE] * 4, gutter=1)
        self.assertEqual(len(cs), 3)
        first = [c for c in cs if c.page == 0 and 0 in c.tris][0]
        self.assertEqual(first.tris, [0, 1])
        self.assertEqual(first.box, (0, 0, 10, 5))

    def test_pack_no_overlap_and_sizes(self):
        rng = np.random.RandomState(3)
        boxes = []
        for _ in range(40):
            w, h = rng.randint(5, 80), rng.randint(5, 60)
            boxes.append((0, 0, w - 1, h - 1))
        place, sizes = body3.pack(boxes)
        for (w, h) in sizes:
            self.assertEqual(w & (w - 1), 0)
            self.assertEqual(h & (h - 1), 0)
            self.assertGreaterEqual(min(w, h), body3.MIN_SIDE)
            self.assertLessEqual(w, body3.BIN)
        rects = collections.defaultdict(list)
        for b, (a, x, y) in zip(boxes, place):
            w, h = b[2] + 1, b[3] + 1
            self.assertLessEqual(x + w, sizes[a][0])
            self.assertLessEqual(y + h, sizes[a][1])
            for (x2, y2, w2, h2) in rects[a]:
                self.assertFalse(x < x2 + w2 and x2 < x + w and y < y2 + h2 and y2 < y + h)
            rects[a].append((x, y, w, h))

    def test_fill_under(self):
        img = np.zeros((4, 4, 4), np.uint8)
        img[0, 0] = (200, 100, 50, 255)
        out = body3.fill_under(img)
        self.assertTrue((out[..., :3] == (200, 100, 50)).all())
        self.assertTrue((out[..., 3] == img[..., 3]).all())

    def test_atlas_keeps_every_triangles_texels(self):
        vram = FakeVram()
        pages = [vram.page(5, 1), vram.page(7, 1)]
        tris = [(0, np.array([(10, 20), (30, 20), (10, 40)], float)), (1, np.array([(0, 0), (6, 0), (0, 6)], float)),
                (0, np.array([(200, 200), (220, 200), (200, 230)], float))]
        kinds = [body3.OPAQUE, body3.CUTOUT, body3.OPAQUE]
        at = body3.Atlas(tris, kinds, pages)
        self.assertEqual(at.kinds.count(body3.CUTOUT), 1)
        for (p, uv), (a, auv) in zip(tris, at.tri):
            h, w = at.images[a].shape[:2]
            off = np.round(auv * (w, h) - uv).astype(int)
            self.assertTrue((off == off[0]).all())                  # a whole translation, texel for texel
            for u, v in body3.covered_texels(uv):
                src, dst = pages[p][v, u], at.images[a][v + off[0][1], u + off[0][0]]
                if src[3]:
                    self.assertEqual(tuple(src[:3]), tuple(dst[:3]))
                self.assertEqual(dst[3] == 0, at.kinds[a] == body3.CUTOUT and src[3] == 0)

    def test_upscale(self):
        img = np.arange(16, dtype=np.uint8).reshape(2, 2, 4)
        big = body3.upscale(img, 4)
        self.assertEqual(big.shape, (8, 8, 4))
        self.assertTrue((big[:4, :4] == img[0, 0]).all())


class TestConvert(unittest.TestCase):
    def test_model_and_textures(self):
        donor, model, bon, tp = made()
        logs = []
        nb, tb, info = body3.convert(model, FakeVram(), bon, tp, template(), code='xyz', first=0x10408000,
                                     log=logs.append)
        m = nud.read(nb)
        t = nut.read(tb)
        self.assertEqual(len(m['meshes']), 1)
        mesh = m['meshes'][0]
        self.assertEqual(mesh['name'], 'xyz_body')
        self.assertEqual(mesh['singlebind'], skeleton3.names(bon)['KOSHI_jnt'])
        ids = {x['gidx'] for x in t['textures']}
        self.assertEqual(min(ids), 0x10408000)
        cut = [p for p in mesh['polys'] if p['materials'][0]['alpha_test']]
        self.assertEqual(len(cut), 1)
        self.assertEqual(cut[0]['materials'][0]['ref'], 64)
        tris = 0
        nb_bones = len(bon['names'])
        for p in mesh['polys']:
            v = p['verts']
            self.assertTrue(np.allclose(v['w'].sum(1), 1.0, atol=1e-5))
            self.assertTrue((v['bones'] < nb_bones).all())
            self.assertTrue(((v['uv'] >= 0) & (v['uv'] <= 1)).all())
            for tri in nud.strip_to_tris(p['indices']):
                pos = np.asarray(v['pos'][list(tri)], float)
                face = np.cross(pos[1] - pos[0], pos[2] - pos[0])
                self.assertGreater(float(face @ np.asarray(v['nrm'][list(tri), :3], float).sum(0)), 0)  # CCW
                tris += 1
            mat = p['materials'][0]
            self.assertEqual(mat['textures'][0]['id'] in ids, True)
            for tx in mat['textures']:
                self.assertIn(tx['id'], ids)
        self.assertEqual(tris, info['triangles'])
        # the elbow corner: half the upper arm's bone, half the forearm's
        kata, ude = skeleton3.names(bon)['KATA_R_jnt'], skeleton3.names(bon)['UDE_R_jnt']
        found = False
        for p in mesh['polys']:
            for b, w in zip(p['verts']['bones'], p['verts']['w']):
                if set(b[:2]) == {kata, ude} and np.allclose(w[:2], 0.5):
                    found = True
        self.assertTrue(found)
        # every texture: power-of-two sides, at most 3 mips; an atlas: 4 x its texels, its smallest mip 32 or more
        atlases = {p['materials'][0]['textures'][0]['id'] for p in mesh['polys']}
        self.assertEqual(len(atlases), 2)
        for x in t['textures']:
            self.assertLessEqual(len(x['mips']), 3)
            self.assertEqual(x['w'] & (x['w'] - 1), 0)
            self.assertEqual(x['h'] & (x['h'] - 1), 0)
            if x['gidx'] in atlases:
                self.assertGreaterEqual(min(x['w'], x['h']), body3.UPSCALE * body3.MIN_SIDE)
                self.assertGreaterEqual(min(x['w'], x['h']) >> (len(x['mips']) - 1), 32)

    def test_second_costume_ids(self):
        donor, model, bon, tp = made()
        _, tb, _ = body3.convert(model, FakeVram(), bon, tp, template(), first=0x10408000 + body3.COSTUME_GIDX,
                                 log=lambda *_: None)
        self.assertEqual(min(x['gidx'] for x in nut.read(tb)['textures']), 0x10408000 + body3.COSTUME_GIDX)


if __name__ == '__main__':
    unittest.main()
