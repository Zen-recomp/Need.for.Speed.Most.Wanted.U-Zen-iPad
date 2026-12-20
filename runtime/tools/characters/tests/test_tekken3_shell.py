"""Unit tests of ttt2char.tekken3.shell3 (a TTT2 fighter's shell put on the back of a Tekken 3 fighter's 3DS look) on
made-up data only: a made-up skeleton and polygons (which polygons are worn on the back), made-up triangles for the
Tekken 3 costumes (the shell one wears over the other), a made-up flat shell over a made-up round back (the wrap), a
made-up tail (its way out) and a made-up two-slot back (the skin). No game files.

    python3 -m unittest tools/characters/tests/test_tekken3_shell.py
"""
import os
import sys
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.tekken3 import gloves3, look3ds as L, shell3 as S, skeleton3  # noqa: E402

PELVIS, TORSO = skeleton3.PELVIS, skeleton3.TORSO


# ------------------------------------------------------------------------------------------------ made-up pieces
def skeleton():
    """A made-up TTT2 skeleton: the root slot's bone, two spine bones up to the torso slot's, a neck under it, an arm
    off the spine."""
    names, parent = [], []

    def add(name, par):
        names.append(name)
        parent.append(names.index(par) if par else -1)
    add(skeleton3.SLOT_BONE[skeleton3.ROOT_SLOT], None)
    add('spine low', skeleton3.SLOT_BONE[skeleton3.ROOT_SLOT])
    add(skeleton3.SLOT_BONE[TORSO], 'spine low')
    add('neck', skeleton3.SLOT_BONE[TORSO])
    add('arm', 'spine low')
    return {'names': names, 'parent': parent}


def verts(bones, z):
    n = len(z)
    v = np.zeros(n, [('pos', '<f4', 3), ('bones', '<i4', 4), ('w', '<f4', 4)])
    v['bones'][:, 0] = bones
    v['w'][:, 0] = 1.0
    v['pos'][:, 2] = z
    return v


def poly(bones, z):
    return {'verts': verts(bones, z), 'materials': [{'textures': []}]}


def grid_mesh(x0, x1, y0, y1, n, z=0.0):
    """A flat square of (n x n) cells in the plane z, wound to face +z: (positions, triangles)."""
    xs, ys = np.linspace(x0, x1, n + 1), np.linspace(y0, y1, n + 1)
    pos = np.array([(x, y, z) for y in ys for x in xs], np.float64)
    tris = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            tris += [(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)]
    return pos, np.array(tris, np.int64)


def spike(x, y, z, size=10.0):
    """A small made-up spike (a tetrahedron) pointing back from (x, y, z)."""
    pos = np.array([(x - size, y - size, z), (x + size, y - size, z), (x, y + size, z), (x, y, z - 3 * size)])
    return pos, np.array([(0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)], np.int64)


# ------------------------------------------------------------------------------------------------ the donor's shell
class TestDonor(unittest.TestCase):
    def test_spine(self):
        bon = skeleton()
        spine, top = S.spine_bones(bon)
        self.assertEqual(top, bon['names'].index(skeleton3.SLOT_BONE[TORSO]))
        self.assertEqual(spine, {1, 2})                 # the torso slot's bone and its ancestor below the root's

    def test_back_polys(self):
        spine = {1, 2}
        behind = poly([1] * 10, [-50.0] * 10)
        mostly = poly([1, 2] * 5, [-50.0] * 9 + [20.0])
        front = poly([1] * 10, [-50.0] * 5 + [50.0] * 5)
        limb = poly([1] * 9 + [4], [-50.0] * 10)
        model = {'meshes': [{'polys': [behind, mostly, front, limb]}]}
        got = S.back_polys(model, spine, 0.0)
        self.assertEqual(len(got), 2)
        self.assertIs(got[0], behind)
        self.assertIs(got[1], mostly)


# ------------------------------------------------------------------------------------------------ the Tekken 3 shell
class TestT3Shell(unittest.TestCase):
    def test_nearest(self):
        d = S.nearest([[0, 0, 0], [10, 0, 0]], [[0, 0, 3], [10, 4, 0]])
        np.testing.assert_allclose(d, [3.0, 4.0])

    def test_worn_over(self):
        # costume 1: a body box's back face; costume 2: the same plus a plate 50 mm behind it on the pelvis slot
        body = np.array([[(-100, 0, -100), (100, 0, -100), (0, 500, -100)]], np.float64)
        plate = np.array([[(-150, 100, -150), (150, 100, -150), (0, 400, -150)],
                          [(-150, 100, -152), (0, 400, -152), (150, 100, -152)]], np.float64)
        made = {'one': (body, np.array([TORSO])),
                'two': (np.concatenate([body, plate]), np.array([TORSO, PELVIS, PELVIS]))}
        tp = types.SimpleNamespace(joints={PELVIS: np.zeros(3), TORSO: np.zeros(3)})
        keep = S.triangles
        S.triangles = lambda model, tp: made[model]
        try:
            (lo, hi), slot = S.t3_shell('one', 'two', tp)
            self.assertIsNone(S.t3_shell('one', 'one', tp))
        finally:
            S.triangles = keep
        self.assertEqual(slot, PELVIS)
        np.testing.assert_allclose(lo, [-150, 100, -152])
        np.testing.assert_allclose(hi, [150, 400, -150])


# ------------------------------------------------------------------------------------------------ on the look
class TestConform(unittest.TestCase):
    def test_wraps_round_back(self):
        # a flat shell plate (z = 0) over a back that curves forward to its sides: z = -100 + |x|
        plate, ptris = grid_mesh(-80, 80, 0, 100, 8)
        sp, stris = spike(0, 50, -20)
        back, btris = grid_mesh(-80, 80, -10, 110, 16)
        back[:, 2] = -100.0 + np.abs(back[:, 0])
        placed = [(plate, np.tile([0.0, 0.0, 1.0], (len(plate), 1)), ptris)]
        pos = np.concatenate([plate, sp])
        tris = np.concatenate([ptris, stris + len(plate)])
        placed = [(pos, np.tile([0.0, 0.0, 1.0], (len(pos), 1)), tris)]
        out, grid, off, after = S.conform(placed, back[btris], skin=4.0, cell=4.0)
        q, n = out[0]
        inner = np.abs(q[:len(plate), 0]) < 70
        want = -104.0 + np.abs(q[:len(plate), 0])
        # every plate point SKIN behind the back (never in front of it by more than the grid's step), near it
        self.assertTrue((q[:len(plate), 2] <= want + 4.0).all())
        self.assertLess(np.abs(q[:len(plate), 2] - want)[inner & (np.abs(q[:len(plate), 0]) > 20)].max(), 25.0)
        # the spike moved whole
        moved = q[len(plate):] - sp
        np.testing.assert_allclose(moved, np.repeat(moved[:1], len(sp), 0))
        self.assertTrue(np.allclose(np.linalg.norm(n, axis=1), 1.0))

    def test_way_out(self):
        shell, tris = grid_mesh(-100, 100, 0, 200, 10, z=-50.0)
        sp, stris = spike(0, 30, -50)
        ring, rtris = grid_mesh(25, 55, 50, 80, 2, z=-52.0)     # (a ring across the U's edge, its middle outside)
        sp2, s2tris = spike(40, 65, -52, size=5.0)               # (the spike standing in it: their boxes overlap)
        parts = [shell, sp, ring, sp2]
        first = np.cumsum([0] + [len(a) for a in parts])
        pos = np.concatenate(parts)
        tris_all = np.concatenate([t + f for t, f in zip([tris, stris, rtris, s2tris], first)])
        nrm = np.tile([0.0, 0.0, 1.0], (len(pos), 1))
        uv = pos[:, :2] / 100.0
        grid = S.Grid(pos.min(0) - 10, pos.max(0) + 10, 5.0)
        # the tail: points behind the plate across x -20..20, y 40..80; and one in front of it (under the shell)
        tail = np.array([(x, y, -120.0) for x in (-20, 0, 20) for y in (40, 60, 80)] + [(0.0, 190.0, 0.0)])
        W, U, T, cut = S.way_out([(pos, nrm)], [uv], [tris_all], tail, grid, room=10.0)
        self.assertGreater(cut, 0)
        q, t = W[0][0], T[0]
        c = q[t].mean(1)
        # nothing left inside the tail's U (its hull carried down, 10 mm wider) but the ring's edge; the spike there
        # left out whole; the ring across the U's edge kept whole with its spike
        ours = np.isin(t, np.arange(first[1], len(pos))).any(1)
        self.assertFalse(((np.abs(c[:, 0]) < 29) & (c[:, 1] < 89) & ~ours).any())
        self.assertFalse(np.isin(np.arange(first[1], first[2]), t).any())
        self.assertTrue(np.isin(np.arange(first[2], first[4]), t).all())
        # cut along it: the new corners on its edge, their uv between their ends' (uv linear here), facing as before
        new = q[len(pos):]
        self.assertGreater(len(new), 0)
        f = S.poly_distance(S.hull2d(np.array([(-20, 80), (20, 80), (-20, -2000), (20, -2000)])), new[:, 0], new[:, 1])
        np.testing.assert_allclose(f, 10.0, atol=1.5)
        np.testing.assert_allclose(U[0][len(pos):], new[:, :2] / 100.0, atol=1e-9)
        nz = np.cross(q[t[:, 1]] - q[t[:, 0]], q[t[:, 2]] - q[t[:, 0]])[:, 2]
        self.assertTrue((nz[~np.isin(t, np.arange(first[1], len(pos))).any(1)] > 0).all())
        # the shell above the tail and beside it kept, the one in front of the plate not a way out
        self.assertTrue((c[:, 1] > 120).any())
        self.assertTrue(((np.abs(c[:, 0]) > 60) & (c[:, 1] < 40)).any())
        self.assertTrue(((np.abs(c[:, 0]) < 10) & (c[:, 1] > 100)).any())

    def test_piece_groups(self):
        # three pieces: a ring and the spike standing in it (boxes overlap), a spike apart
        ring, rt = grid_mesh(0, 30, 0, 30, 2)
        sp, st = spike(15, 15, 0, size=4.0)
        far, ft = spike(100, 100, 0)
        pos = np.concatenate([ring, sp, far])
        tris = np.concatenate([rt, st + len(ring), ft + len(ring) + len(sp)])
        numbers = np.array([0] * len(rt) + [1] * len(st) + [2] * len(ft))
        got = sorted(sorted(g) for g in S.piece_groups(pos, tris, numbers, [0, 1, 2]))
        self.assertEqual(got, [[0, 1], [2]])

    def test_tail_inside_shell_not_cut(self):
        # a dome-ish shell: a flat plate at z = -50 and a back sheet at z = -150; a tail going back from the body: its
        # points in front of the plate (inside the body) are no way out, those behind are
        front, ft = grid_mesh(-100, 100, 0, 200, 10, z=-50.0)
        back, bt = grid_mesh(-100, 100, 0, 200, 10, z=-150.0)
        grid = S.Grid((-120, -20, 0), (120, 220, 0), 5.0)
        tail = np.array([(x, y, z) for x in (-10, 0, 10) for y, z in ((150, -40), (60, -160), (30, -200))])
        n = np.tile([0.0, 0.0, 1.0], (len(front), 1))
        W, U, T, cut = S.way_out([(front, n), (back, n)], [front[:, :2], back[:, :2]], [ft, bt], tail, grid, room=5.0)
        for (q, _), t in zip(W, T):
            c = q[t].mean(1)
            self.assertFalse(((np.abs(c[:, 0]) < 10) & (c[:, 1] < 60)).any())
            self.assertTrue(((np.abs(c[:, 0]) < 10) & (c[:, 1] > 80) & (c[:, 1] < 160)).any())

    def test_clip(self):
        # a square of two triangles, the value along x: kept where x >= 0.5
        pos = np.array([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)], np.float64)
        tris = np.array([(0, 1, 2), (1, 3, 2)])
        (q,), t, cut = S.clip(pos[:, 0] - 0.5, [pos], tris)
        self.assertEqual(cut, 2)
        self.assertTrue((q[t].reshape(-1, 3)[:, 0] >= 0.5 - 1e-9).all())
        area = sum(np.linalg.norm(np.cross(q[b] - q[a], q[c] - q[a])) / 2 for a, b, c in t)
        self.assertAlmostEqual(area, 0.5)
        self.assertTrue((np.cross(q[t[:, 1]] - q[t[:, 0]], q[t[:, 2]] - q[t[:, 0]])[:, 2] > 0).all())
        self.assertEqual(len(q), 4 + 3)                     # (the cut side both triangles share made once)


class TestOutline(unittest.TestCase):
    def test_envelope(self):
        rng = np.random.default_rng(3)
        field = rng.uniform(-50, 50, (12, 9))
        out = S.envelope(field, 4.0, 2.0)
        self.assertTrue((out <= field + 1e-9).all())
        self.assertLessEqual(np.abs(np.diff(out, axis=0)).max(), 2.0 * 4.0 + 1e-9)
        self.assertLessEqual(np.abs(np.diff(out, axis=1)).max(), 2.0 * 4.0 + 1e-9)
        ramp = np.add.outer(np.arange(12) * 4.0, np.zeros(9))             # (a slope of 1: kept as it is)
        np.testing.assert_allclose(S.envelope(ramp, 4.0, 2.0), ramp)

    def test_hull_and_distance(self):
        pts = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1), (0, 0), (0.5, 0.2)], np.float64) * 10
        h = S.hull2d(pts)
        self.assertEqual(len(h), 4)
        a, b = h[1] - h[0], h[2] - h[0]
        self.assertGreater(a[0] * b[1] - a[1] * b[0], 0)                   # (counter-clockwise)
        np.testing.assert_allclose(S.ray_radius(h, (0, 0), np.array([0.0, np.pi / 2, np.pi / 4])),
                                   [10, 10, 10 * np.sqrt(2)])
        d = S.poly_distance(h, np.array([0.0, 15.0, 9.0]), np.array([0.0, 0.0, 0.0]))
        np.testing.assert_allclose(d, [-10, 5, -1])

    def test_fit_outline(self):
        # a round shell (r 100) over a body 80 wide and 300 tall: brought in across to the body (+ room), never
        # widened up and down, a spike moved whole
        ang = np.linspace(-np.pi, np.pi, 72, endpoint=False)
        ring = np.array([(r * np.cos(a), r * np.sin(a), 0.0) for r in (20, 50, 80, 100) for a in ang])
        pos = np.concatenate([[(0.0, 0.0, 0.0)], ring])
        from_centre = [(0, 1 + i, 1 + (i + 1) % 72) for i in range(72)]
        rings = [(1 + 72 * j + i, 1 + 72 * (j + 1) + i, 1 + 72 * (j + 1) + (i + 1) % 72) for j in range(3)
                 for i in range(72)] + [(1 + 72 * j + i, 1 + 72 * (j + 1) + (i + 1) % 72, 1 + 72 * j + (i + 1) % 72)
                                        for j in range(3) for i in range(72)]
        tris = np.array(from_centre + rings, np.int64)
        sp, stris = spike(70, 0, 0, 5.0)
        allp = np.concatenate([pos, sp])
        allt = np.concatenate([tris, stris + len(pos)])
        n = np.tile([0.0, 0.0, 1.0], (len(allp), 1))
        body = np.array([(x, y) for x in (-40, 40) for y in (-150, 150)], np.float64)
        out, k = S.fit_outline([(allp, n, allt)], body, room=10.0)
        q = out[0][0]
        self.assertLessEqual(np.abs(q[:len(pos), 0]).max(), 50.0 + 1.0)
        top = np.argmax(pos[:, 1])
        self.assertAlmostEqual(q[top, 1], pos[top, 1], delta=1.0)
        self.assertLessEqual(k.max(), 1.0 + 1e-9)
        moved = q[len(pos):] - sp
        np.testing.assert_allclose(moved, np.repeat(moved[:1], len(sp), 0))
        self.assertTrue(np.allclose(np.linalg.norm(out[0][1], axis=1), 1.0))
        # no triangle of the disc turned over
        t = tris
        nz = np.cross(q[t[:, 1]] - q[t[:, 0]], q[t[:, 2]] - q[t[:, 0]])[:, 2]
        oz = np.cross(pos[t[:, 1]] - pos[t[:, 0]], pos[t[:, 2]] - pos[t[:, 0]])[:, 2]
        self.assertTrue((np.sign(nz) == np.sign(oz)).all())

    def test_hug(self):
        # a flat shell plate behind a box body (x -50..50, z -100..100): its edge beside the box laid on it, the
        # middle (more than BAND inside the outline) left where it was
        plate, pt = grid_mesh(-80, 80, -30, 230, 16, z=-104.0)
        n = np.tile([0.0, 0.0, -1.0], (len(plate), 1))
        box = []
        for x0, x1, y0, y1, z0, z1 in [(-50, 50, 0, 200, -100, -100), (-50, 50, 0, 200, 100, 100),
                                       (-50, -50, 0, 200, -100, 100), (50, 50, 0, 200, -100, 100)]:
            if x0 == x1:
                q = np.array([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], np.float64)
            else:
                q = np.array([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], np.float64)
            box += [q[[0, 1, 2]], q[[0, 2, 3]]]
        out, move = S.hug([(plate, n)], [pt], np.array(box), skin=4.0, band=60.0)
        q = out[0][0]
        side = (np.abs(plate[:, 0]) > 79) & (np.abs(plate[:, 1] - 100) < 40)
        self.assertTrue((np.abs(q[side, 0]) < 80 - 12).all())           # (brought in towards the box's side)
        self.assertTrue((np.abs(q[side, 0]) > 50 - 1).all())            # (not into it)
        middle = (np.abs(plate[:, 0]) < 10) & (np.abs(plate[:, 1] - 100) < 30)
        np.testing.assert_allclose(q[middle], plate[middle], atol=1e-6)
        self.assertLessEqual(np.hypot(move[:, 0], move[:, 1]).max(), 60.0 / S.FOLD + 1e-6)

    def test_back_through_an_opening(self):
        # a body: its back (z = -100, facing back) with an opening in the middle (where a tail would leave) and its
        # front (z = +100, facing forward); the shell's plate stays SKIN behind the back over the opening too
        b, bt = grid_mesh(-80, 80, 0, 100, 16, z=-100.0)
        bt = bt[:, ::-1]                                     # (wound to face back)
        c = b[bt].mean(1)
        bt = bt[~((np.abs(c[:, 0]) < 25) & (np.abs(c[:, 1] - 50) < 20))]
        f, ftr = grid_mesh(-80, 80, 0, 100, 16, z=100.0)
        trunk = np.concatenate([b[bt], f[ftr]])
        n = S.backward(trunk)
        self.assertTrue((n[:len(bt), 2] < -0.99).all() and (n[len(bt):, 2] > 0.99).all())
        plate, pt = grid_mesh(-60, 60, 10, 90, 12, z=0.0)
        out, grid, off, after = S.conform([(plate, np.tile([0.0, 0.0, 1.0], (len(plate), 1)), pt)], trunk, cell=4.0)
        np.testing.assert_allclose(out[0][0][:, 2], -104.0, atol=0.5)


class TestSkin(unittest.TestCase):
    def test_back_skin_and_spine(self):
        # a back: its lower half on the pelvis, its upper half on the torso, an arm slot's vertex hanging from the
        # torso; slots carried by their spine slot
        back, btris = grid_mesh(-50, 50, 0, 200, 4, z=-100.0)
        arm = 99
        slots = [{PELVIS: 1.0} if p[1] < 100 else ({TORSO: 0.5, arm: 0.5} if p[0] > 0 else {TORSO: 1.0})
                 for p in back]
        grid = S.Grid((-120, -20), (120, 220), 5.0)
        field = S.back_skin(btris, back, slots, {arm: TORSO}, grid, blur_steps=0)
        self.assertEqual(sorted(field), sorted([PELVIS, TORSO]))
        pts = np.array([(0.0, 20.0, -150.0), (0.0, 190.0, -150.0), (110.0, 190.0, -150.0)])
        sk = S.skin_of(pts, np.zeros((0, 3), np.int64), field, grid, steps=0)
        self.assertGreater(sk[0][PELVIS], 0.99)
        self.assertGreater(sk[1][TORSO], 0.99)
        self.assertGreater(sk[2][TORSO], 0.99)          # off the back: its nearest cell's
        for d in sk:
            self.assertAlmostEqual(sum(d.values()), 1.0)

    def test_piece_on_its_mean(self):
        plate, ptris = grid_mesh(-50, 50, -50, 50, 4)
        sp, stris = spike(0, 0, -10)
        pos = np.concatenate([plate, sp])
        tris = np.concatenate([ptris, stris + len(plate)])
        grid = S.Grid((-60, -60), (60, 60), 5.0)
        f = np.zeros(grid.shape)
        f[: grid.shape[0] // 2] = 1.0
        field = {PELVIS: f, TORSO: 1.0 - f}
        sk = S.skin_of(pos, tris, field, grid, steps=0)[len(plate):]
        self.assertEqual(len({tuple(sorted(d.items())) for d in sk}), 1)
        self.assertTrue(0.0 < sk[0].get(PELVIS, 0.0) < 1.0)


class TestPutOn(unittest.TestCase):
    def test_put_on(self):
        # a look: a back plane (body part, slots by height) and a tail behind its middle-bottom
        back, btris = grid_mesh(-100, 100, 200, 600, 8, z=-100.0)
        btris = btris[:, ::-1]                              # (wound to face back)
        tail, ttris = grid_mesh(-20, 20, 250, 300, 2, z=-300.0)
        pos = np.concatenate([back, tail])
        shares = np.zeros((len(pos), len(L.PARTS)))
        shares[:len(back), L.PARTS.index('body')] = 1.0
        shares[len(back):, L.PARTS.index('tail')] = 1.0
        r = types.SimpleNamespace(pos=pos, nrm=np.tile([0.0, 0.0, -1.0], (len(pos), 1)), uv=np.zeros((len(pos), 2)),
                                  shares=shares,
                                  slots=[{PELVIS: 1.0} if p[1] < 400 else {TORSO: 1.0} for p in pos],
                                  meshes=[(0, len(back), btris, 'skin'), (len(back), len(tail), ttris, 'skin')])
        # the donor's shell: a flat plate with a spike
        plate, ptris = grid_mesh(-300, 300, 1000, 1800, 12, z=0.0)
        sp, stris = spike(0, 1400, 0, 30.0)
        part = gloves3.Part()
        part.pos = np.concatenate([plate, sp])
        part.nrm = np.tile([0.0, 0.0, 1.0], (len(part.pos), 1))
        part.uv = np.zeros((len(part.pos), 2))
        part.tris = np.concatenate([ptris, stris + len(plate)])
        part.material, part.palette = {'props': [], 'textures': [{'id': 1}]}, False
        part.textures = [(np.full((4, 4, 4), 90, np.uint8), 0)]
        shell = S.Shell([part], (0.0, 1300.0, 0.0))
        t3model = types.SimpleNamespace(joints={PELVIS: types.SimpleNamespace(parent=None),
                                                TORSO: types.SimpleNamespace(parent=None)})
        tp = types.SimpleNamespace(joints={PELVIS: np.zeros(3), TORSO: np.zeros(3)})
        n0 = len(r.pos)
        fitted = S.put_on(shell, r, t3model, tp, ((-150, 220, -200), (150, 580, -120)), PELVIS)
        self.assertGreaterEqual(len(r.pos), n0 + len(part.pos))       # (and the corners the tail's way out made)
        self.assertEqual(len(r.slots), len(r.pos))
        self.assertEqual(len(r.uv), len(r.pos))
        self.assertEqual(len(r.nrm), len(r.pos))
        self.assertEqual(r.meshes[-1][3], (S.NAME, 0))
        self.assertEqual(r.meshes[-1][1], len(r.pos) - n0)
        self.assertIs(r.own[(S.NAME, 0)], part)
        new = r.pos[n0:]
        # in the Tekken 3 box up, brought in across to the body (100 wide each way, + room): on the back, not past it
        self.assertAlmostEqual(new[:len(plate), 1].max(), 580.0, delta=1.0)
        self.assertLessEqual(np.abs(new[:, 0]).max(), 100.0 + S.OUTLINE_ROOM + 3.0)
        self.assertLess(fitted.narrowed, 1.0)
        # wrapped onto the back: behind it, near it
        self.assertTrue((new[:len(plate), 2] < -100.0).all())
        self.assertLess(np.abs(new[:len(plate), 2] + 104.0).max(), 1.0)
        # the tail's way out: the plate over the tail cut
        self.assertGreater(fitted.cut, 0)
        for d in r.slots[n0:]:
            self.assertAlmostEqual(sum(d.values()), 1.0)
            self.assertTrue(set(d) <= {PELVIS, TORSO})
        self.assertEqual(set(S.images(fitted)), {(S.NAME, 0)})


if __name__ == '__main__':
    unittest.main()
