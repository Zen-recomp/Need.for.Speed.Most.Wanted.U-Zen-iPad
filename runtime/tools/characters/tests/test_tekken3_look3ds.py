"""Unit tests of ttt2char.tekken3.look3ds (a Tekken 3 fighter's optional look from a Nintendo 3DS game) on made-up
data only: a made-up 3DS-style skeleton (bone roles by structure), made-up meshes and boxes (welds, smoothing, the
volume fit, the leg weights), made-up colours (the second costume's recolour), a made-up card image holding a made-up
model part and sound archive (identity by size and hashes, the fallback to the Tekken 3 look) and made-up voices (the
voice swap). No game files.

    python3 -m unittest tools/characters/tests/test_tekken3_look3ds.py
"""
import hashlib
import os
import sys
import tempfile
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char.ctr import sound as S, sound_level  # noqa: E402
from ttt2char.tekken3 import look3ds as L, voice3  # noqa: E402

import test_ctr_cgfx as TG  # noqa: E402
import test_ctr_container as TC  # noqa: E402
import test_ctr_sound as TS  # noqa: E402


# ------------------------------------------------------------------------------------------------ a made-up skeleton
class Bone:
    def __init__(self, parent, pos):
        self.parent, self.pos = parent, np.array(pos, float)


class Skeleton:
    def __init__(self, bones):
        self.bones = bones

    def bind(self):
        out = []
        for b in self.bones:
            m = np.eye(4)
            m[:3, 3] = b.pos
            out.append(m)
        return out


class Set:
    def __init__(self, bones):
        self.bones = bones


class Shape:
    def __init__(self, bones):
        self.sets = [Set(bones)]


# (name, parent, position): y up, +z forward, the left side at +x; the last one an unskinned node
BONES = [('root', None, (0, 0, 0)), ('body', 'root', (0, 4.5, 0)), ('pelvis', 'body', (0, 4.4, 0)),
         ('torso', 'body', (0, 5.5, 0))]
for _s, _x in (('L', 1), ('R', -1)):
    BONES += [('thigh' + _s, 'pelvis', (3 * _x, 4.4, 0)), ('knee' + _s, 'thigh' + _s, (4.9 * _x, 4.1, 0)),
              ('ankle' + _s, 'knee' + _s, (4.4 * _x, 1.6, 0)), ('toe' + _s, 'ankle' + _s, (5.9 * _x, 0.2, 0))]
BONES += [('tail1', 'pelvis', (0, 4.4, -1)), ('tail2', 'tail1', (0, 4, -5))]
for _s, _x in (('L', 1), ('R', -1)):
    BONES += [('shoulder' + _s, 'torso', (1.5 * _x, 6.4, 1.5)), ('elbow' + _s, 'shoulder' + _s, (1.6 * _x, 6, 2.3)),
              ('hand' + _s, 'elbow' + _s, (1.7 * _x, 5.8, 3.1))]
BONES += [('neck', 'torso', (0, 7, 0)), ('head', 'neck', (0, 7.1, 0)), ('jaw', 'head', (0, 7.5, 1)),
          ('face', 'head', (0, 9, 1)), ('brow', 'face', (0, 10, 1)), ('node', 'root', (0, 0, 0))]
INDEX = {name: k for k, (name, _, _) in enumerate(BONES)}
SKINNED = [k for name, k in INDEX.items() if name not in ('root', 'body', 'head', 'shoulderL', 'shoulderR', 'node')]


def fake_model(drop=()):
    keep = [b for b in BONES if b[0] not in drop]
    index = {name: k for k, (name, _, _) in enumerate(keep)}
    bones = [Bone(-1 if p is None else index[p], pos) for _, p, pos in keep]
    skinned = [index[BONES[k][0]] for k in SKINNED if BONES[k][0] in index]
    return types.SimpleNamespace(skeleton=Skeleton(bones), shapes=[Shape(skinned)]), index


class TestRoles(unittest.TestCase):
    def test_roles_by_structure(self):
        model, index = fake_model()
        roles = L.bone_roles(model)
        want = {'root': ('root', None), 'body': ('body', None), 'pelvis': ('pelvis', None), 'torso': ('torso', None),
                'tail1': ('tail', None), 'tail2': ('tail', None), 'neck': ('neck', None), 'head': ('head', None),
                'jaw': ('jaw', None), 'face': ('upper face', None), 'brow': ('brow', None)}
        for s in 'LR':
            want.update({'thigh' + s: ('thigh', s), 'knee' + s: ('knee', s), 'ankle' + s: ('ankle', s),
                         'toe' + s: ('toe', s), 'shoulder' + s: ('shoulder', s), 'elbow' + s: ('elbow', s),
                         'hand' + s: ('hand', s)})
        self.assertEqual(roles, {index[n]: r for n, r in want.items()})
        self.assertNotIn(index['node'], roles)              # in no chain to a skinned bone

    def test_missing_part_refused(self):
        model, _ = fake_model(drop=('tail1', 'tail2'))
        with self.assertRaises(L.LookError):
            L.bone_roles(model)

    def test_parts_of_roles(self):
        self.assertEqual(L._part_of('jaw', None), 'head')
        self.assertEqual(L._part_of('toe', 'L'), 'leg L')
        self.assertEqual(L._part_of('elbow', 'R'), 'arm R')
        self.assertEqual(L._part_of('neck', None), 'body')
        self.assertEqual(L._part_of('tail', None), 'tail')


class TestTurn(unittest.TestCase):
    def test_turn_onto(self):
        rng = np.random.default_rng(3)
        for _ in range(20):
            a, b = rng.normal(size=3), rng.normal(size=3)
            r = L._turn(a, b)
            self.assertTrue(np.allclose(r @ r.T, np.eye(3)))
            self.assertAlmostEqual(np.linalg.det(r), 1.0)
            self.assertTrue(np.allclose(r @ (a / np.linalg.norm(a)), b / np.linalg.norm(b)))

    def test_turn_opposite_and_same(self):
        a = np.array([1.0, 2.0, 0.5])
        self.assertTrue(np.allclose(L._turn(a, -a) @ a, -a))
        self.assertTrue(np.allclose(L._turn(a, 3 * a), np.eye(3)))


# ------------------------------------------------------------------------------------------------ mesh blending
class TestBlend(unittest.TestCase):
    def test_welds(self):
        pos = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 0], [1, 0, 0.00001], [2, 0, 0]], float)
        g = L.welds(pos)
        self.assertEqual(g[0], g[2])
        self.assertEqual(g[1], g[3])
        self.assertEqual(len(set(g.tolist())), 3)
        m = L.weld_mean(np.array([[1.0, 0], [0, 1], [0, 0], [1, 1], [5, 5]]), g)
        self.assertTrue(np.allclose(m[0], [0.5, 0]) and np.allclose(m[2], [0.5, 0]))
        self.assertTrue(np.allclose(m[1], [0.5, 1]) and np.allclose(m[4], [5, 5]))

    def test_smooth_makes_a_band(self):
        # a strip of 21 vertices, the left 10 one part, the right 11 another: the shares blend round the middle,
        # stay whole at the ends, keep summing to 1; a vertex in no pair keeps its own
        n = 21
        shares = np.zeros((n + 1, 2))
        shares[:10, 0] = 1
        shares[10:n, 1] = 1
        shares[n, 0] = 1
        pairs = np.array([[i, i + 1] for i in range(n - 1)])
        s = L.smooth(shares, pairs, steps=6)
        self.assertTrue(np.allclose(s.sum(1), 1))
        self.assertAlmostEqual(s[0, 0], 1.0, places=3)
        self.assertAlmostEqual(s[n - 1, 1], 1.0, places=3)
        self.assertTrue(0.2 < s[9, 0] < 0.8 and 0.2 < s[10, 1] < 0.8)
        self.assertTrue(np.all(np.diff(s[:n, 0]) <= 1e-12))              # falls steadily across the band
        self.assertTrue(np.allclose(s[n], [1, 0]))

    def test_neighbours(self):
        src = types.SimpleNamespace(pos=np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 1.001, 0.0], [5, 5, 5]], float),
                                    meshes=[(0, 3, np.array([[0, 1, 2]]), 'a'), (3, 2, np.zeros((0, 3), int), 'b')])
        pairs = L.neighbours(src, 0.01)
        self.assertEqual(sorted(map(tuple, pairs.tolist())), [(0, 1), (0, 2), (1, 2), (2, 3)])

    def test_ramp(self):
        self.assertEqual(float(L._ramp(0.0, 5.0, 1.0)), 0.0)
        self.assertEqual(float(L._ramp(10.0, 5.0, 1.0)), 1.0)
        self.assertAlmostEqual(float(L._ramp(5.0, 5.0, 1.0)), 0.5)


def part_src(parts):
    """A Source-like set of boxes: {part: (low, high)} -> pos (the 8 corners of each box), shares (one part each)."""
    pos, shares = [], []
    for part, (lo, hi) in parts.items():
        for c in range(8):
            pos.append([hi[k] if c >> k & 1 else lo[k] for k in range(3)])
            s = np.zeros(len(L.PARTS))
            s[L.PARTS.index(part)] = 1
            shares.append(s)
    return types.SimpleNamespace(pos=np.array(pos, float), nrm=np.tile([0.0, 0.0, 1.0], (len(pos), 1)),
                                 shares=np.array(shares))


class TestFit(unittest.TestCase):
    def setUp(self):
        self.src = part_src({
            'body': ((-2, 3, -1), (2, 6, 1)), 'head': ((-2, 6, -1), (2, 10, 2)), 'tail': ((-0.5, 3, -6), (0.5, 4, -1)),
            'foot L': ((2, 0, -0.5), (4, 1, 2)), 'arm L': ((2, 5, -0.5), (5, 5.5, 0.5))})
        self.boxes = {'body': (np.array([-100, 300, -80.0]), np.array([100, 600, 80.0])),
                      'head': (np.array([-60, 600, -50.0]), np.array([60, 900, 150.0])),
                      'tail': (np.array([-20, 200, -1000.0]), np.array([20, 330, -100.0])),
                      'foot L': (np.array([10, 0, -40.0]), np.array([90, 60, 300.0])),
                      'arm L': (np.array([30, 520, -20.0]), np.array([330, 560, 20.0]))}
        self.maps = L.fit_maps(self.src, self.boxes)

    def mapped(self, part):
        s, t = self.maps[part]
        sel = self.src.shares[:, L.PARTS.index(part)] == 1
        p = self.src.pos[sel] * s + t
        return p.min(0), p.max(0)

    def test_body_box_onto_box(self):
        lo, hi = self.mapped('body')
        self.assertTrue(np.allclose(lo, self.boxes['body'][0]) and np.allclose(hi, self.boxes['body'][1]))

    def test_head_uniform_on_its_floor(self):
        s, _ = self.maps['head']
        self.assertTrue(np.allclose(s, s[0]))
        self.assertAlmostEqual(s[0], 300 / 4)
        lo, hi = self.mapped('head')
        self.assertAlmostEqual(lo[1], 600)
        self.assertAlmostEqual((lo[0] + hi[0]) / 2, 0)
        self.assertAlmostEqual((lo[2] + hi[2]) / 2, 50)

    def test_foot_uniform_heel_at_back(self):
        s, _ = self.maps['foot L']
        self.assertTrue(np.allclose(s, s[0]))
        self.assertAlmostEqual(s[0], np.sqrt(80 / 2 * 340 / 2.5))
        lo, hi = self.mapped('foot L')
        self.assertAlmostEqual(lo[1], 0)
        self.assertAlmostEqual(lo[2], -40)
        self.assertAlmostEqual((lo[0] + hi[0]) / 2, 50)

    def test_tail_goes_on_from_the_body(self):
        bs, bt = self.maps['body']
        s, t = self.maps['tail']
        self.assertTrue(np.allclose(s[:2], bs[:2]) and np.allclose(t[:2], bt[:2]))
        lo, hi = self.mapped('tail')
        self.assertAlmostEqual(hi[2], -1 * bs[2] + bt[2])             # its root where the body's map puts it
        self.assertAlmostEqual(lo[2], -1000)                         # its tip at the Tekken 3 tail's

    def test_arm_length_and_girth(self):
        bs, _ = self.maps['body']
        s, _ = self.maps['arm L']
        self.assertAlmostEqual(s[0], 300 / 3)
        self.assertAlmostEqual(s[1], bs[1])
        self.assertAlmostEqual(s[2], bs[1])
        lo, hi = self.mapped('arm L')
        self.assertAlmostEqual(lo[0], 30)
        self.assertAlmostEqual((lo[1] + hi[1]) / 2, 540)

    def test_apply_blends_maps(self):
        shares = self.src.shares.copy()
        v = 0                                                        # a body corner, half the head's
        shares[v] = 0
        shares[v, L.PARTS.index('body')] = shares[v, L.PARTS.index('head')] = 0.5
        pos, nrm = L.apply_maps(self.src, self.maps, shares)
        (bs, bt), (hs, ht) = self.maps['body'], self.maps['head']
        want = self.src.pos[v] * (bs + hs) / 2 + (bt + ht) / 2
        self.assertTrue(np.allclose(pos[v], want))
        self.assertTrue(np.allclose(np.linalg.norm(nrm, axis=1), 1))


class TestLegWeights(unittest.TestCase):
    def test_leg_by_height(self):
        joints = {12: np.array([-44, 449, 0.0]), 13: np.array([-44, 251, 0.0]), 14: np.array([-44, 54, 0.0])}
        for s in (0, 1, 11, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 16, 17):
            joints.setdefault(s, np.array([44 if s >= 7 else -44, 400, 0.0]))
        tp = types.SimpleNamespace(joints=joints)
        src = types.SimpleNamespace(shares=np.zeros((4, len(L.PARTS))), bones=np.full((4, 1), -1),
                                    weights=np.zeros((4, 1)), roles={})
        src.shares[:3, L.PARTS.index('leg R')] = 1
        src.shares[3, L.PARTS.index('foot R')] = 1
        pos = np.array([[-44, 420, 0], [-44, 251, 0], [-44, 150, 0], [-44, 0, 0]], float)
        t3 = types.SimpleNamespace()
        real = L.skeleton3.tail_slots
        L.skeleton3.tail_slots = lambda m: (18, 19)
        try:
            w = L.slot_weights(src, pos, t3, tp)
        finally:
            L.skeleton3.tail_slots = real
        self.assertAlmostEqual(w[0].get(12, 0), 1.0)                   # above the knee's band: the thigh
        self.assertAlmostEqual(w[1][12], 0.5)                          # at the knee: half thigh, half shin
        self.assertAlmostEqual(w[1][13], 0.5)
        self.assertAlmostEqual(w[2].get(13, 0), 1.0)
        self.assertAlmostEqual(w[3].get(14, 0), 1.0)                   # under the ankle's band: the foot
        for x in w:
            self.assertAlmostEqual(sum(x.values()), 1.0)


# ------------------------------------------------------------------------------------------------ the recolour
def swatch(hsv_list, size=4):
    rows = [np.concatenate([L.rgb(np.full((size, size, 3), c)) for c in hsv_list], 1)]
    img = np.concatenate(rows, 0)
    out = np.zeros(img.shape[:2] + (4,), np.uint8)
    out[..., :3] = np.round(img * 255)
    out[..., 3] = 200
    return out


class TestRecolour(unittest.TestCase):
    def test_hsv_round_trip(self):
        rng = np.random.default_rng(5)
        c = rng.random((200, 3))
        self.assertTrue(np.allclose(L.rgb(L.hsv(c)), c))

    def test_skin_colour_is_the_common_hue(self):
        img = swatch([(50, 0.7, 0.9)] * 5 + [(220, 0.8, 0.7)] * 2 + [(0, 0.0, 0.9)] * 6)
        c = L.skin_colour(img.reshape(-1, 4))
        self.assertAlmostEqual(c[0], 50, delta=1)
        self.assertAlmostEqual(c[1], 0.7, delta=0.02)
        self.assertAlmostEqual(c[2], 0.9, delta=0.02)
        self.assertIsNone(L.skin_colour(swatch([(0, 0.0, 0.5)]).reshape(-1, 4)))

    def test_recolour_moves_the_skin_only(self):
        img = swatch([(50, 0.7, 0.9), (60, 0.6, 0.8), (220, 0.8, 0.7), (0, 0.0, 0.9)])
        out = L.recolour(img, np.array([50, 0.7, 0.9]), np.array([30, 0.8, 0.85]))
        c = L.hsv(out[..., :3] / 255.0)
        self.assertAlmostEqual(c[0, 0, 0], 30, delta=1.5)                  # the skin itself: onto the target
        self.assertAlmostEqual(c[0, 0, 1], 0.8, delta=0.02)
        self.assertAlmostEqual(c[0, 0, 2], 0.85, delta=0.02)
        self.assertAlmostEqual(c[0, 4, 0], 40, delta=1.5)                  # a near hue: turned by the same amount
        self.assertTrue((out[:, 8:] == img[:, 8:]).all())                  # another hue and grey: kept
        self.assertTrue((out[..., 3] == img[..., 3]).all())

    def test_costume_images(self):
        body = swatch([(50, 0.7, 0.9)] * 4)
        small = swatch([(50, 0.7, 0.9), (220, 0.8, 0.7)], size=2)
        images = {'body': body, 'eye': small}
        same = L.costume_images(images, None)
        self.assertEqual(set(same), {'body', 'eye'})
        self.assertTrue((same['eye'] == small).all())
        out = L.costume_images(images, np.array([30, 0.8, 0.85]))
        self.assertAlmostEqual(L.hsv(out['body'][0, 0, :3] / 255.0)[0], 30, delta=1.5)
        self.assertAlmostEqual(L.hsv(out['eye'][0, 0, :3] / 255.0)[0], 30, delta=1.5)  # by the body's skin colour
        self.assertTrue((out['eye'][:, 2:] == small[:, 2:]).all())


def grid(n=4, size=10.0):
    """A made-up flat sheet in the x/z plane facing up (+y): (n+1)^2 vertices, 2 n^2 triangles wound counter-clockwise
    about +y, normals +y."""
    xs = np.arange(n + 1) * size
    pos = np.array([[x, 0.0, z] for z in xs for x in xs])
    tris = []
    for j in range(n):
        for i in range(n):
            a, b, c, d = j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i, (j + 1) * (n + 1) + i + 1
            tris += [(a, c, b), (b, c, d)]
    return pos, np.tile([0.0, 1.0, 0.0], (len(pos), 1)), np.array(tris, np.int64)


class TestSurface(unittest.TestCase):
    def test_inverted_and_facing(self):
        pos, nrm, tris = grid(2)
        self.assertFalse(L.inverted(pos, nrm, tris).any())
        self.assertTrue(L.inverted(pos, -nrm, tris).all())
        # one triangle folded over keeps its winding (a pose may fold it back); a mesh wound the other way round
        # is turned over whole
        some = tris.copy()
        some[0] = some[0][[0, 2, 1]]
        self.assertTrue((L.facing(some, nrm, pos) == some).all())
        self.assertTrue((L.facing(tris[:, [0, 2, 1]], nrm, pos) == tris).all())

    def test_untangle_smooths_a_fold_out(self):
        pos, nrm, tris = grid(4)
        fine = ~L.inverted(pos, nrm, tris)
        folded = pos.copy()
        folded[12] += [25.0, 0.0, 25.0]                 # the middle vertex pulled past its neighbours: a fold
        self.assertTrue(L.inverted(folded, nrm, tris).any())
        out, left = L.untangle(folded, nrm, tris, fine, L.welds(folded))
        self.assertEqual(left, 0)
        self.assertFalse(L.inverted(out, nrm, tris).any())
        self.assertTrue(np.allclose(out[0], pos[0]))    # far from the fold: not moved
        # a triangle the game itself had inside out is left alone
        out2, left2 = L.untangle(pos, nrm, tris, np.zeros(len(tris), bool), L.welds(pos))
        self.assertTrue(np.allclose(out2, pos))
        self.assertEqual(left2, 0)

    def test_open_loops_and_cap(self):
        pos, nrm, tris = grid(2)
        group = L.welds(pos)
        loops = L.open_loops(tris, group)
        self.assertEqual(len(loops), 1)
        self.assertEqual(sorted(loops[0]), [0, 1, 2, 3, 5, 6, 7, 8])
        # a closed surface has none; split copies (welded) count as one vertex
        both = np.concatenate([tris, tris[:, [0, 2, 1]] + len(pos)])
        twice = np.concatenate([pos, pos])
        self.assertEqual(L.open_loops(both, L.welds(twice)), [])
        r = types.SimpleNamespace(pos=pos, nrm=nrm, uv=np.zeros((len(pos), 2)), slots=[{1: 1.0}] * len(pos),
                                  shares=np.tile(np.eye(len(L.PARTS))[L.PARTS.index('body')], (len(pos), 1)),
                                  meshes=[(0, len(pos), tris, 'skin')])
        self.assertEqual(L.capped(r, group), [8])
        self.assertEqual(len(r.pos), len(pos) + 9)
        f, count, fan, name = r.meshes[-1]
        self.assertEqual((f, count, name), (len(pos), 9, 'skin'))
        all_tris = np.concatenate([tris, fan + f])
        self.assertEqual(L.open_loops(all_tris, L.welds(r.pos)), [])             # closed now
        # the cap faces away from the sheet's front (it closes the sheet's back): it continues the surface
        self.assertTrue((r.nrm[f:] == [0.0, -1.0, 0.0]).all())
        self.assertFalse(L.inverted(r.pos, r.nrm, fan + f).any())
        self.assertEqual(r.slots[-1], {1: 1.0})
        # a loop on another part (the head's own openings) is left open
        r2 = types.SimpleNamespace(pos=pos, nrm=nrm, uv=np.zeros((len(pos), 2)), slots=[{1: 1.0}] * len(pos),
                                   shares=np.tile(np.eye(len(L.PARTS))[L.PARTS.index('head')], (len(pos), 1)),
                                   meshes=[(0, len(pos), tris, 'skin')])
        self.assertEqual(L.capped(r2, group), [])
        self.assertEqual(len(r2.meshes), 1)


# ------------------------------------------------------------------------------------------------ the files
def definition(model=None, archive=None, clips=None):
    d = types.SimpleNamespace(NAME='Somebody', CODE='xyz')
    if model is not None:
        d.LOOK_3DS = {'game': 'a made-up game', 'model': model}
        if archive is not None:
            d.LOOK_3DS['voice'] = {'archive': archive, 'clips': clips or {}}
    return d


class TestOpenLook(unittest.TestCase):
    def setUp(self):
        self.model = TG.make_file()
        self.csar, self.waves = TS.sample_archive()
        index, data = TC.archive([TC.packed([(9, 0, b'another part'), (9, 1, self.model)]), b'\0\0\0\0raw'])
        files = {'/a/one.idx': index, '/a/one.dat': data, '/s/sounds.bin': self.csar, '/x.bin': b'x' * 40}
        self.image = self.write(TC.ncsd(TC.ncch(files)))
        self.pin = (len(self.model), hashlib.sha1(self.model).hexdigest())

    def write(self, data, suffix='.3ds'):
        fd, path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        self.addCleanup(os.unlink, path)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def open(self, path, d):
        logs = []
        return L.open_look(path, d, log=logs.append), logs

    def test_nothing_asked(self):
        self.assertEqual(self.open('', definition(self.pin)), (None, []))
        self.assertEqual(self.open(self.image, definition()), (None, []))

    def test_found_by_hashes(self):
        look, logs = self.open(self.image, definition(self.pin, S.digest(self.csar)))
        self.assertEqual(logs, [])
        self.assertIsNotNone(look.model.skeleton)
        self.assertIsNotNone(look.sounds)
        self.assertEqual(sorted(look.waves), sorted(S.digest(w) for w in self.waves))
        self.assertEqual(bytes(look.sounds.wave(*look.waves[S.digest(self.waves[1])])), self.waves[1])

    def test_trimmed_and_padded_alike(self):
        with open(self.image, 'rb') as f:
            data = f.read()
        padded = self.write(data + b'\xff' * 0x4000)
        look, logs = self.open(padded, definition(self.pin, S.digest(self.csar)))
        self.assertIsNotNone(look)
        self.assertEqual(logs, [])

    def test_other_files_keep_the_look(self):
        for path in (self.write(b'not an image at all' * 100), os.path.join(os.path.dirname(self.image), 'gone.3ds')):
            look, logs = self.open(path, definition(self.pin))
            self.assertIsNone(look)
            self.assertEqual(len(logs), 1)
            self.assertIn('3DS look', logs[0])
            self.assertIn('keeps Tekken 3\'s look', logs[0])
        look, logs = self.open(self.image, definition((self.pin[0], '0' * 40)))       # another version's model
        self.assertIsNone(look)
        self.assertEqual(len(logs), 1)
        self.assertIn('keeps Tekken 3\'s look', logs[0])

    def test_other_sound_archive_keeps_the_voice(self):
        look, logs = self.open(self.image, definition(self.pin, '0123456789abcdef'))
        self.assertIsNotNone(look)
        self.assertIsNone(look.sounds)
        self.assertEqual(len(logs), 1)
        self.assertIn('Tekken 3\'s voice', logs[0])


# ------------------------------------------------------------------------------------------------ the voice
class FakeSounds:
    def __init__(self, waves):
        self.data = waves

    def wave(self, a, n):
        return self.data[n]


class TestVoice(unittest.TestCase):
    def setUp(self):
        _, (self.w0, self.w1) = TS.sample_archive()                  # w0: DSP ADPCM at 32 kHz; w1: PCM16 at 44.1 kHz
        self.d0, self.d1 = S.digest(self.w0), S.digest(self.w1)
        self.look = types.SimpleNamespace(sounds=FakeSounds([self.w0, self.w1]),
                                          waves={self.d0: (0, 0), self.d1: (0, 1)})
        tone = lambda n, a: ('xyz_t3_%02d' % n, voice3.OUT_RATE,
                             (a * np.sin(np.arange(4000) / 7.0))[None, :].astype(np.int16))
        self.t3 = [tone(k, 3000 + 1000 * k) for k in range(5)]
        base = types.SimpleNamespace(native={0: 11025}, clips=list(self.t3), kinds={
            ('atk', 'm'): [self.t3[0], self.t3[1]], ('dmg', 'm'): [self.t3[2]], ('ko', None): [self.t3[3]],
            ('intro', None): [self.t3[4]]})
        self.base = base

    def test_replaced_in_place(self):
        table = {('atk', 'm'): [self.d0, None], ('dmg', 'm'): [self.d1], ('ko', None): ['f' * 16],
                 ('win', None): [self.d0]}
        logs = []
        c = L.Clips(self.base, self.look, table, 'xyz', logs.append)
        self.assertEqual(c.replaced, 2)
        name, rate, a = c.kinds[('atk', 'm')][0]
        self.assertEqual((name, rate), ('xyz_3ds_%s_0' % self.d0[:8], voice3.OUT_RATE))
        _, x = S.Wave(self.w0).decode()
        want = sound_level.match(x, voice3.OUT_RATE, sound_level.level(self.t3[0][2], voice3.OUT_RATE))[0]
        self.assertTrue(np.array_equal(a, want))                     # matched to the clip it stands for
        self.assertIs(c.kinds[('atk', 'm')][1], self.t3[1])          # None: Tekken 3's kept
        name, rate, a = c.kinds[('dmg', 'm')][0]
        self.assertEqual(rate, voice3.OUT_RATE)                      # 44.1 kHz resampled
        _, x = S.Wave(self.w1).decode()
        self.assertEqual(a.shape, voice3.resample(x, 44100, voice3.OUT_RATE).shape)
        self.assertIs(c.kinds[('ko', None)][0], self.t3[3])          # a wave not in the game: Tekken 3's kept
        self.assertNotIn(('win', None), c.kinds)                     # no Tekken 3 list of the kind: nothing added
        self.assertIs(c.kinds[('intro', None)][0], self.t3[4])
        self.assertEqual(len(c.clips), 5)
        self.assertEqual(c.native, self.base.native)
        self.assertEqual(len(logs), 1)
        self.assertIn('2 of Tekken 3\'s voice clips', logs[0])
        self.assertIn('1 waves not in the game', logs[0])

    def test_interface(self):
        c = L.Clips(self.base, self.look, {('atk', 'm'): [self.d0, self.d0]}, 'xyz')
        self.assertEqual(c.replaced, 2)
        self.assertEqual(c.kiai(), c.kinds[('atk', 'm')])
        self.assertEqual(c.damage('m'), [self.t3[2]])
        counter = {}
        picks = [c.pick(('atk', 'm'), counter)[0] for _ in range(3)]
        self.assertEqual(picks, ['xyz_3ds_%s_0' % self.d0[:8], 'xyz_3ds_%s_1' % self.d0[:8],
                                 'xyz_3ds_%s_0' % self.d0[:8]])
        self.assertEqual(c.pick(('atk', 's'), {})[0], picks[0])     # the nearest size

    def test_own_shouts_order(self):
        d = types.SimpleNamespace(LOOK_3DS={'voice': {'moves': {
            'm5': [(1, 'b' * 16), ('hit', 'a' * 16)], 'c2': [(30, 'a' * 16)], 'm9': [(1, 'c' * 16)]}}})
        order, said = L.own_shouts(d)
        self.assertEqual(order, ['b' * 16, 'a' * 16, 'c' * 16])          # the order they are first named
        self.assertEqual(said, {'m5': [(1, 0), ('hit', 1)], 'c2': [(30, 1)], 'm9': [(1, 2)]})
        self.assertEqual(L.own_shouts(types.SimpleNamespace(LOOK_3DS={'voice': {}})), ([], {}))
        self.assertEqual(L.own_shouts(None), ([], {}))

    def test_own_shouts_after_his_listed_ones(self):
        """The look's own shouts come after as many shouts as his Tekken 3 list says (short lists padded with a
        moment of silence, so that shout count + k is the k-th), at his shouts' middle loudness; a wave not in the
        game is a moment of silence in its place."""
        self.base.shouts_listed = 3                                   # his list: 3 shouts, his bank: 2 of them
        own = [self.d1, 'e' * 16, self.d0]
        logs = []
        c = L.Clips(self.base, self.look, {('atk', 'm'): [self.d0]}, 'xyz', logs.append, own=own)
        shouts = c.kinds[('atk', 'm')]
        self.assertEqual(len(shouts), 6)
        self.assertEqual(shouts[0][0], 'xyz_3ds_%s_0' % self.d0[:8])  # replaced in place as before
        self.assertIs(shouts[1], self.t3[1])
        self.assertEqual(shouts[2][0], 'xyz_none_2')                  # the pad: silence
        self.assertFalse(shouts[2][2].any())
        self.assertEqual([s[0] for s in shouts[3:]], ['xyz_3ds_%s_own0' % self.d1[:8], 'xyz_3ds_none_1',
                                                      'xyz_3ds_%s_own2' % self.d0[:8]])
        self.assertFalse(shouts[4][2].any())
        target = float(np.median([sound_level.level(t[2], t[1]) for t in (self.t3[0], self.t3[1])]))
        _, x = S.Wave(self.w0).decode()
        want = sound_level.match(x, voice3.OUT_RATE, target)[0]
        self.assertTrue(np.array_equal(shouts[5][2], want))           # his Tekken 3 shouts' middle loudness
        self.assertEqual(c.own, 2)
        self.assertEqual(c.kiai(), shouts)
        self.assertIn('2 shouts of its own', logs[0])
        self.assertEqual(len(self.base.kinds[('atk', 'm')]), 2)       # Tekken 3's voice untouched
        del self.base.shouts_listed
        c = L.Clips(self.base, self.look, {('atk', 'm'): [self.d0]}, 'xyz', own=[self.d0])
        self.assertEqual(len(c.kinds[('atk', 'm')]), 3)               # (no count: his bank's shouts)

    def test_nothing_to_swap(self):
        d = definition((1, '0' * 40), 'a' * 16, {('atk', 'm'): [self.d0]})
        self.assertIs(L.clips(self.base, None, d), self.base)
        self.assertIs(L.clips(self.base, types.SimpleNamespace(sounds=None), d), self.base)
        self.assertIs(L.clips(self.base, self.look, definition()), self.base)
        self.assertIsInstance(L.clips(self.base, self.look, d), L.Clips)
        self.assertFalse(L.voiced(None, d))                         # (voiced: the moveset's own shouts with it)
        self.assertFalse(L.voiced(types.SimpleNamespace(sounds=None), d))
        self.assertFalse(L.voiced(self.look, definition()))
        self.assertFalse(L.voiced(self.look, types.SimpleNamespace()))
        self.assertTrue(L.voiced(self.look, d))


if __name__ == '__main__':
    unittest.main()
