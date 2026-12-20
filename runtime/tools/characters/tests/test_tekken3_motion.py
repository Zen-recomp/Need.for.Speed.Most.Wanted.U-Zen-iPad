"""Unit tests of ttt2char.tekken3.motion3 (Tekken 3 animations -> TTT2 body clips) on made-up data: the made-up
donor skeleton and stand-in Tekken 3 model of test_tekken3_body (TTT2's conventions, made-up numbers) and made-up
animations (random local rotations per slot and frame, a root that travels and bobs). No game files.

    python3 -m unittest tools/characters/tests/test_tekken3_motion.py
"""
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char.convert import retarget  # noqa: E402
from ttt2char.tekken3 import anim3, model3, motion3, skeleton3  # noqa: E402
from ttt2char.ttt2 import animation  # noqa: E402
import test_tekken3_body as TB  # noqa: E402

AXES = model3.AXES
SLOTS = list(range(18))


def rotation(rng, scale):
    """A random rotation, at most about `scale` radians."""
    v = rng.normal(size=3)
    v *= scale * rng.uniform() / np.linalg.norm(v)
    return animation.local_rotation(v[None], animation.COMPRESSED)[0]


class FakeAnim:
    """anim3.Anim's interface: frames, local(f, constants) -> anim3.Pose (game-space locals, the root in the generic
    skeleton's units)."""

    def __init__(self, local, root):
        self.frames = len(root)
        self._local, self._root = local, root

    def local(self, f, constants):
        return anim3.Pose({s: R[f] for s, R in self._local.items()}, self._root[f], None)


def random_anim(seed, frames=12, scale=1.2, yaw=0.0):
    rng = np.random.RandomState(seed)
    local = {s: np.stack([rotation(rng, scale) for _ in range(frames)]) for s in SLOTS}
    t = np.linspace(0, 1, frames)
    if yaw:                                  # the root slot turning about the vertical (game y)
        local[0] = np.stack([AXES @ motion3._about_y(a) @ AXES @ R for a, R in zip(yaw * t, local[0])])
    root = np.stack([400 * t + 30, -900 + 60 * np.sin(6 * t), -250 * t + 10], 1)
    return FakeAnim(local, root)


def tpose_anim(tp, model, frames=3):
    sp = model.scale_percent / 100.0
    local = {s: np.repeat(tp.local[s][None], frames, 0) for s in tp.local}
    return FakeAnim(local, np.repeat((np.asarray(tp.base[1], float) / sp)[None], frames, 0))


class Setup:
    def setUp(self):
        self.donor, self.model, self.bon, self.tp = TB.made()
        self.anims = {anim3.AnimRef(False, 1): random_anim(1), anim3.AnimRef(True, 7): random_anim(2, yaw=2.5),
                      anim3.AnimRef(False, 2): tpose_anim(self.tp, self.model)}
        self.conv = motion3.Converter(self.model, self.anims, None, self.bon, self.tp)
        self.sk = retarget.ttt2_skeleton(self.bon)

    def game_world(self, key):
        an = self.anims[anim3.AnimRef.from_key(key)]
        sp = self.model.scale_percent / 100.0
        out = []
        for f in range(an.frames):
            p = an.local(f, None)
            out.append(self.model.fk(p.local, root=(np.eye(3), np.asarray(p.root, float) * sp)))
        return out

    def under(self, i, names):
        """Bone i is one of `names` or under one of them."""
        while i >= 0:
            if self.sk.names[i] in names:
                return True
            i = self.sk.parents[i]
        return False

    def posed(self, key, **kw):
        v = self.conv.values(anim3.AnimRef.from_key(key), **kw)
        return v, retarget.pose(self.sk, v, animation.COMPRESSED)


class TestNearestRotation(unittest.TestCase):
    def test_rotations_unchanged(self):
        rng = np.random.RandomState(4)
        R = np.stack([rotation(rng, 3.0) for _ in range(5)])
        self.assertTrue(np.allclose(motion3.nearest_rotation(R), R, atol=1e-12))

    def test_fixed_point_matrices_made_rotations(self):
        rng = np.random.RandomState(5)
        R = np.stack([rotation(rng, 3.0) for _ in range(6)])
        M = R * np.array([1.01, 0.99, 1.012])[:, None] + rng.uniform(-0.004, 0.004, R.shape)
        N = motion3.nearest_rotation(M)
        self.assertTrue(np.allclose(np.swapaxes(N, -1, -2) @ N, np.eye(3), atol=1e-12))
        self.assertTrue(np.allclose(np.linalg.det(N), 1.0))
        self.assertLess(retarget.angle(N, R).max(), 1.0)

    def test_never_a_reflection(self):
        self.assertAlmostEqual(np.linalg.det(motion3.nearest_rotation(np.diag([1.0, 1.0, -0.02]))), 1.0)


class TestHeading(unittest.TestCase):
    def test_heading_of_turned_pelvis(self):
        facing = TB.cols(TB.X, TB.Z, -TB.Y)                     # local y forward = +Z
        for a in (0.0, 0.7, -2.0, 3.0):
            self.assertAlmostEqual(float(motion3.heading(motion3._about_y(a) @ facing)), a)

    def test_about_y_is_right_handed(self):
        self.assertTrue(np.allclose(motion3._about_y(np.pi / 2) @ TB.Z, TB.X))


class TestCalibration(Setup, unittest.TestCase):
    def test_every_driver_bone(self):
        cal = motion3.Calibration(self.tp, self.bon)
        self.assertEqual(set(cal.drivers), set(motion3.DRIVERS))
        self.assertNotIn('HARA_ROT1', cal.drivers)
        self.assertEqual(cal.drivers['UDE_R_jnt'], motion3.joint(5))

    def test_tpose_gives_the_bind(self):
        v, (WR, Wp) = self.posed('o002')
        DR, DP = self.sk.bind_world()
        n = retarget.ANIMATED
        self.assertLess(retarget.angle(WR[:, :n], DR[None, :n]).max(), 1e-4)       # the .bon holds float32
        self.assertTrue(np.allclose(Wp[:, :n], DP[None, :n], atol=1e-3))
        self.assertTrue(np.allclose(v[:, 0], 0))


class TestChannels(Setup, unittest.TestCase):
    def check(self, key, WR, Wp):
        """G_b = S_j(t) S_j_bind^T B_b for every driven bone; the bones on the slots' joints."""
        DR, _ = self.sk.bind_world()
        world = self.game_world(key)
        worst_r = worst_p = 0.0
        for b, s in motion3.DRIVERS.items():
            i = self.sk.index[b]
            S = np.stack([AXES @ w[s][0] @ AXES for w in world])
            want = S @ self.tp.frames[s].T @ DR[i]
            worst_r = max(worst_r, retarget.angle(WR[:, i], want).max())
            at = 'MUNE1_jnt' if s == skeleton3.TORSO else b
            P = np.stack([AXES @ w[s][1] for w in world])
            worst_p = max(worst_p, np.abs(Wp[:, self.sk.index[at]] - P).max())
        P0 = np.stack([AXES @ w[skeleton3.ROOT_SLOT][1] for w in world])
        worst_p = max(worst_p, np.abs(Wp[:, self.sk.index['HARA_ROT1']] - P0).max())
        self.assertLess(worst_r, 1e-6)
        self.assertLess(worst_p, 1e-6)

    def test_bones_follow_the_slots(self):
        v, (WR, Wp) = self.posed('o001')
        self.assertEqual(v.shape, (12, 23, 3))
        self.check('o001', WR, Wp)
        self.assertTrue(np.allclose(v[:, 0, 1], 0))                       # travel on the floor only
        self.assertTrue(np.allclose(v[:, 2], [-np.pi / 2, 0, 0]))         # no turn
        self.assertTrue(np.allclose(v[:, 6], retarget.SPINE_PARAMETER))
        self.assertLess(retarget.angle(WR[:, self.sk.index['HARA_ROT1']], np.eye(3)).max(), 1e-6)

    def test_root_units(self):
        ref = anim3.AnimRef.from_key('o001')
        v = self.conv.values(ref)
        _, root = self.conv.frames(ref)
        an = self.anims[ref]
        self.assertTrue(np.allclose(root, an._root * 0.5))                # the model's scale percent
        hip = (root[:, None] * 0 + root[:1]).reshape(-1, 3)
        hip[:, 1] = root[:, 1]
        self.assertTrue(np.allclose(v[:, 1] * self.bon['scale'], hip @ AXES.T))
        k = 0.25
        self.assertTrue(np.allclose(self.conv.values(ref, root_scale=k)[:, 1], k * hip @ AXES.T))

    def test_turn_in_channel_2_same_pose(self):
        _, (WR, Wp) = self.posed('c007')
        v, (WR2, Wp2) = self.posed('c007', yaw_to_turn=True)
        self.check('c007', WR, Wp)
        self.assertGreater(np.abs(v[:, 2, 2]).max(), 1.0)                 # the turn moved into channel 2
        # the body the same; HARA_ROT1 (and what hangs on it alone) carries the turn
        turn = animation.local_rotation(v[:, 2], animation.COMPRESSED)
        hara = self.sk.index['HARA_ROT1']
        body = [i for i in range(len(self.sk.names)) if self.under(i, ('MUNE1_jnt', 'KOSHI_jnt'))]
        self.assertGreater(len(body), 30)
        self.assertLess(retarget.angle(WR2[:, body], WR[:, body]).max(), 1e-6)
        self.assertTrue(np.allclose(Wp2[:, body], Wp[:, body], atol=1e-6))
        self.assertLess(retarget.angle(WR2[:, hara], turn @ WR[:, hara]).max(), 1e-6)
        self.assertTrue(np.allclose(Wp2[:, hara], Wp[:, hara], atol=1e-6))
        heading = motion3.heading(WR2[:, self.sk.index['KOSHI_jnt']] @ np.linalg.inv(
            self.sk.bind_world()[0][self.sk.index['KOSHI_jnt']]) @ self.tp.frames[skeleton3.PELVIS])
        self.assertTrue(np.allclose(np.unwrap(heading), -v[:, 2, 2], atol=1e-6))

    def test_skew_removed(self):
        ref = anim3.AnimRef.from_key('o001')
        an = self.anims[ref]
        bent = FakeAnim({s: R * 1.008 for s, R in an._local.items()}, an._root)
        conv = motion3.Converter(self.model, {ref: bent}, None, self.bon, self.tp)
        world, _ = conv.frames(ref)
        for R in world.values():
            self.assertTrue(np.allclose(np.swapaxes(R, -1, -2) @ R, np.eye(3), atol=1e-9))


class TestClips(Setup, unittest.TestCase):
    def test_clip_decodes(self):
        ref = anim3.AnimRef.from_key('o001')
        v = self.conv.values(ref)
        for kind in (animation.COMPRESSED, animation.RAW):
            conv = motion3.Converter(self.model, self.anims, None, self.bon, self.tp, kind=kind)
            d = animation.decode(conv.clip(ref))
            self.assertEqual((d['type'], d['frames']), (kind, 12))
            self.assertEqual(d['values'].shape, (12, 23, 3))
            vk = conv.values(ref)
            WR, Wp = retarget.pose(self.sk, vk, kind)
            WRd, Wpd = retarget.pose(self.sk, d['values'], kind)
            self.assertLess(retarget.angle(WRd[:, :retarget.ANIMATED], WR[:, :retarget.ANIMATED]).max(), 0.2)
            self.assertLess(np.abs(Wpd - Wp).max(), 1.0)
        self.assertEqual(v.shape[1], len(animation.BODY_BONES))

    def test_convert_any_set(self):
        out = motion3.convert(self.conv, ['o001', anim3.AnimRef(True, 7), 'o001'])
        self.assertEqual(sorted(out), ['c007', 'o001'])
        self.assertEqual(out['o001'], self.conv.clip(anim3.AnimRef(False, 1)))
        with self.assertRaises(ValueError):
            motion3.refs_of(['x12'])
        with self.assertRaises(KeyError):
            motion3.convert(self.conv, ['o099'])

    def test_convert_tells_how_far_it_is(self):
        """progress(i, n) before each of the n (the launcher's bar in his clips' part); the clips are the same."""
        told = []
        out = motion3.convert(self.conv, iter(['o001', anim3.AnimRef(True, 7), 'o001']),
                              progress=lambda i, n: told.append((i, n)))
        self.assertEqual(told, [(0, 3), (1, 3), (2, 3)])
        self.assertEqual(out, motion3.convert(self.conv, ['o001', anim3.AnimRef(True, 7), 'o001']))


class FakeMove:
    """moves3.Move's fields velocity_of reads: raw (s16 at +0x16) and the airborne frames."""

    def __init__(self, value, first, last):
        raw = bytearray(56)
        raw[0x16:0x18] = int(value).to_bytes(2, 'little', signed=True)
        self.raw, self.airborne_start, self.airborne_end = bytes(raw), first, last


class FakeFighter:
    """moves3.Fighter's anim_ref / move for velocities(): {ref: (animation key, FakeMove)}."""

    def __init__(self, table):
        self.table = table

    def anim_ref(self, ref):
        return anim3.AnimRef.from_key(self.table[ref][0])

    def move(self, ref):
        return self.table[ref][1]


class TestTravel(Setup, unittest.TestCase):
    def test_velocity_of(self):
        self.assertEqual(motion3.velocity_of(FakeMove(8960, 2, 26)), motion3.Velocity(8960, 2, 26))
        self.assertEqual(motion3.velocity_of(FakeMove(-4608, 2, 13)).value, -4608)
        self.assertIsNone(motion3.velocity_of(FakeMove(0, 2, 26)))        # no travel
        self.assertIsNone(motion3.velocity_of(FakeMove(8960, 0, 26)))     # no airborne frames: never applied

    def test_keys_round_trip(self):
        v = motion3.Velocity(-10240, 1, 40)
        key = motion3.velocity_key('o042', v)
        self.assertEqual(key, 'o042@-10240:1-40')
        self.assertEqual(motion3.split_key(key), ('o042', v))
        self.assertEqual(motion3.split_key('c229'), ('c229', None))
        self.assertEqual(motion3.velocity_key('c229', None), 'c229')
        self.assertEqual(motion3.split_key(('hold', 'o001', 5)), (('hold', 'o001', 5), None))

    def test_travel_counts_the_airborne_frames(self):
        t = motion3.travel(motion3.Velocity(512, 3, 6), 10)           # 2 mm a frame, counters 2..6
        self.assertTrue(np.allclose(t, [0, 0, 2, 4, 6, 8, 10, 10, 10, 10]))
        t = motion3.travel(motion3.Velocity(-256, 1, 255), 4)         # from the first counter, past the end
        self.assertTrue(np.allclose(t, [0, -1, -2, -3]))
        self.assertTrue(np.allclose(motion3.travel(None, 3), 0))

    def test_backward_travel_in_channel_0(self):
        ref = anim3.AnimRef.from_key('o001')
        v0 = self.conv.values(ref)
        vel = motion3.Velocity(35 * 256, 2, 8)
        v1 = self.conv.values(ref, velocity=vel)
        d = (v1[:, 0] - v0[:, 0]) * self.bon['scale']                  # game millimetres again
        self.assertTrue(np.allclose(d[:, :2], 0))
        expect = -motion3.travel(vel, len(d))                            # + = backward: TTT2 faces +Z
        self.assertTrue(np.allclose(d[:, 2], expect))
        self.assertAlmostEqual(d[-1, 2], -35 * 8)                       # counters 1..8
        self.assertTrue(np.allclose(v1[:, 1:], v0[:, 1:]))              # only the ground displacement changes

    def test_convert_with_travel(self):
        vel = motion3.Velocity(-2560, 1, 4)
        key = motion3.velocity_key('o001', vel)
        out = motion3.convert(self.conv, ['o001', key, 'c007'], velocities={'c007': vel})
        self.assertEqual(sorted(out), ['c007', 'o001', key])
        self.assertEqual(out['o001'], self.conv.clip(anim3.AnimRef(False, 1)))
        self.assertEqual(out[key], self.conv.clip(anim3.AnimRef(False, 1), velocity=vel))
        self.assertNotEqual(out[key], out['o001'])
        self.assertEqual(out['c007'], self.conv.clip(anim3.AnimRef(True, 7), velocity=vel))

    def test_victim_heights(self):
        y = np.array([-1000.0, -900.0, -3000.0, -1200.0, -100.0])        # game space: y down; frame 0 standing
        out = motion3.victim_heights(y, 0.5)
        self.assertTrue(np.allclose(out, [-1000, -900, -2000, -1100, -100]))   # only the lift above frame 0 halved

    def test_victim_clip_lift(self):
        ref = anim3.AnimRef.from_key('o001')
        v0, v1 = self.conv.values(ref), self.conv.values(ref, victim=True)
        world, root = self.conv.frames(ref)
        sp = self.model.scale_percent / 100.0
        up0 = -root[:, 1]
        expect = up0[0] + np.where(up0 > up0[0], (up0 - up0[0]) * sp, up0 - up0[0])
        self.assertTrue(np.allclose(v1[:, 1, 1] * self.bon['scale'], expect, atol=1e-3))   # channel 1's height
        self.assertTrue(np.allclose(v1[:, 0], v0[:, 0]))                   # ground travel and rotations unchanged
        self.assertTrue(np.allclose(v1[:, 2:], v0[:, 2:]))
        out = motion3.convert(self.conv, ['o001', 'c007'], victims={'c007'})
        self.assertEqual(out['o001'], self.conv.clip(ref))
        self.assertEqual(out['c007'], self.conv.clip(anim3.AnimRef(True, 7), victim=True))

    def test_anim_keys(self):
        f = FakeFighter({1: ('o047', FakeMove(0, 0, 0)), 2: ('o048', FakeMove(0, 0, 0))})
        self.assertEqual(motion3.anim_keys(f, [1, 2, 9]), {'o047', 'o048'})     # 9: no such move, left out

    def test_velocities_same_or_mixed(self):
        a, b = motion3.Velocity(8960, 2, 26), motion3.Velocity(-14763, 9, 38)
        f = FakeFighter({1: ('o030', FakeMove(8960, 2, 26)), 2: ('o031', FakeMove(0, 9, 38)),
                         3: ('o031', FakeMove(-14763, 9, 38)), 4: ('o025', FakeMove(0, 0, 0)),
                         5: ('o042', FakeMove(-14763, 9, 38)), 6: ('o042', FakeMove(-14763, 9, 38))})
        same, mixed = motion3.velocities(f, [1, 2, 3, 4, 5, 6])
        self.assertEqual(same, {'o030': a, 'o042': b})
        self.assertEqual(mixed, {'o031': {None, b}})


class TestHandoff(Setup, unittest.TestCase):
    """Moves Tekken 3 turns as they end: the clip's tail hands off in the turned facing, the drawn body unchanged."""

    def drawn(self, values):
        """Per frame the drawn world rotation of MUNE1 and KOSHI: the facing's change (the turn's change since frame
        0) times the children's frame T^T H times their own."""
        v = np.asarray(values, np.float64)
        R = lambda c: animation.local_rotation(v[:, c], animation.COMPRESSED)
        T, H = R(2), R(3)
        phi = np.unwrap(np.arctan2(T[:, 0, 2], T[:, 0, 0]))
        F = animation.local_rotation(retarget._turn_values(phi - phi[0], animation.COMPRESSED), animation.COMPRESSED)
        return [F @ np.swapaxes(T, -1, -2) @ H @ R(c) for c in (4, 5)]

    def test_keys(self):
        self.assertEqual(motion3.handoff_key('o080', 'c034', 60, 32767), 'o080>c034:60^32767')
        self.assertEqual(motion3.parse_key('o080>c034:60^32767'), ('o080', None, ('c034', 60, 32767, False)))
        v = motion3.Velocity(-10240, 1, 40)
        key = motion3.handoff_key(motion3.velocity_key('o042', v), 'c044', turn=-16384)
        self.assertEqual(key, 'o042@-10240:1-40>c044^-16384')
        self.assertEqual(motion3.parse_key(key), ('o042', v, ('c044', None, -16384, False)))
        self.assertEqual(motion3.split_key(key), ('o042', v))
        self.assertEqual(motion3.parse_key('o080>c034'), ('o080', None, ('c034', None, None, False)))
        key = motion3.handoff_key('c086', 'c087', None, 0, True)
        self.assertEqual(key, 'c086>c087^0!')
        self.assertEqual(motion3.parse_key(key), ('c086', None, ('c087', None, 0, True)))
        self.assertEqual(motion3.parse_key('c086>c087:9!'), ('c086', None, ('c087', 9, None, True)))

    def test_half_handoff(self):
        """An END row that turns the facing half round (Tekken 3: the next clip's frame 0 = the last pose in the turned
        frame): by the pre-blend the children are the next's frame 0's, HARA_ROT1 carries the half turn, the facing
        (the turn) moves by `turn` only, the drawn body unchanged."""
        R = lambda v: animation.local_rotation(np.asarray(v, np.float64).reshape(-1, 3), animation.COMPRESSED)
        v0 = self.conv.values(anim3.AnimRef.from_key('o001'))
        T, H = R(v0[-1, 2])[0], R(v0[-1, 3])[0]
        half = motion3._about_y(np.pi)
        nxt = v0[-1].copy()                                  # the last pose drawn half a turn round: children turned
        for c in (4, 5):
            L = (T.T @ H).T @ half @ (T.T @ H) @ R(v0[-1, c])[0]
            nxt[c] = animation.axis_angles(L[None, None])[0, 0]
        for turn in (0.0, np.pi / 2):
            v1 = motion3.handoff_values(v0, nxt, kind=animation.COMPRESSED, turn=turn, half=True)
            d = (motion3.turn_of(v1) - motion3.turn_of(v0) - turn) % (2 * np.pi)       # + half a turn at the end
            self.assertAlmostEqual(d, np.pi, places=6)
            d = (motion3.turn_of(v1, frame=-2) - motion3.turn_of(v0, frame=-2) - turn) % (2 * np.pi)
            self.assertAlmostEqual(min(d, 2 * np.pi - d), 0, places=6)                   # not before it
            self.assertTrue(np.allclose(v1[-1, 3:], motion3.handoff_values(v0, nxt, turn=turn, half=True)[-1, 3:]))
            for a, b in zip(self.drawn(v0), self.drawn(v1)):
                self.assertTrue(np.allclose(a, b, atol=1e-6))
            if turn == 0.0:                                  # the pre-blend's target: the clip's own end
                for c in (4, 5):
                    self.assertLess(retarget.angle(R(v1[-1, c])[0], R(nxt[c])[0]), 1e-3)
        self.assertGreater(retarget.angle(R(v0[-1, 5])[0], R(nxt[5])[0]), 90.0)    # the plain clip: half round off

    def test_convert_half_key(self):
        key = motion3.handoff_key('o001', 'c007', turn=0, half=True)
        out = motion3.convert(self.conv, ['o001', key, motion3.handoff_key('o001', 'c007', turn=0)])
        self.assertEqual(len(out), 3)
        self.assertNotEqual(out[key], out['o001'])

    def test_end_turn(self):
        m = FakeMove(0, 0, 0)
        raw = bytearray(m.raw)
        raw[motion3.END_TURN_AT:motion3.END_TURN_AT + 2] = (0x4000).to_bytes(2, 'little')
        m.raw = bytes(raw)
        self.assertEqual(motion3.end_turn_value(m), 0x4000)
        self.assertAlmostEqual(motion3.end_turn(m), -np.pi / 2)          # the game's y points down
        self.assertAlmostEqual(motion3.turn_radians(-0x8000), np.pi)

    def test_turned_handoff_keeps_the_drawn_body(self):
        v0 = self.conv.values(anim3.AnimRef.from_key('o001'))
        nxt = self.conv.values(anim3.AnimRef.from_key('c007'))[0]
        for turn in (np.pi, -np.pi / 2, 0.6):
            v1 = motion3.handoff_values(v0, nxt, kind=animation.COMPRESSED, turn=turn)
            self.assertAlmostEqual(motion3.turn_of(v1) - motion3.turn_of(v0), turn, places=6)
            first = len(v0) - 1 - retarget.PREBLEND - 1 - retarget.HANDOFF_WINDOW
            if first > 0:
                self.assertTrue(np.allclose(v1[:first], v0[:first]))
            for a, b in zip(self.drawn(v0), self.drawn(v1)):
                self.assertTrue(np.allclose(a, b, atol=1e-6))

    def test_turned_handoff_ends_early(self):
        v0 = self.conv.values(anim3.AnimRef.from_key('o001'))
        nxt = self.conv.values(anim3.AnimRef.from_key('c007'))[0]
        v1 = motion3.handoff_values(v0, nxt, end=8, turn=np.pi / 2)        # the move leaves the clip on frame 8
        self.assertAlmostEqual(motion3.turn_of(v1, frame=6), np.pi / 2, places=6)

    def test_convert_handoff_key(self):
        key = motion3.handoff_key('o001', 'c007', turn=0x4000)
        out = motion3.convert(self.conv, ['o001', key])
        self.assertEqual(sorted(out), sorted(['o001', key]))
        self.assertNotEqual(out[key], out['o001'])


class TestToesUp(unittest.TestCase):
    """keep_toes_up on made-up clips: a toe joint under the floor is brought to it by turning only its foot at the
    ankle (the smallest turn), every other joint and every other frame as it was."""

    def setUp(self):
        from test_retarget import ttt2_bon, smooth_values
        self.sk = retarget.ttt2_skeleton(ttt2_bon())
        v = smooth_values(40)
        _, P = retarget.pose(self.sk, v, root_motion=False)
        ankle = P[:, self.sk.index['ASHI_R_jnt'], 1]
        target = 60 + 30 * np.sin(np.linspace(0, 6, len(v)))        # the right ankle 30-90 mm over the floor
        v[:, 1, 1] -= (ankle - target) / self.sk.scale
        self.v = v
        self.toes = [self.sk.index[t] for _, t in motion3.FEET]
        self.ankles = [self.sk.index[a] for a, _ in motion3.FEET]

    def heights(self, v):
        _, P = retarget.pose(self.sk, v, root_motion=False)
        return P

    def test_toes_on_the_floor(self):
        P0 = self.heights(self.v)
        low = P0[:, self.toes[0], 1] < 0
        self.assertTrue(5 < low.sum() < len(self.v) - 5)              # (the made-up clip dips its right toe)
        out = motion3.keep_toes_up(self.sk, self.v)
        P1 = self.heights(out)
        reach = P0[:, self.ankles[0], 1] > 0
        self.assertGreater(P1[reach, self.toes[0], 1].min(), -0.5)
        np.testing.assert_allclose(P1[low & reach, self.toes[0], 1], 0.0, atol=0.5)   # just to the floor
        np.testing.assert_allclose(P1[~low, self.toes[0]], P0[~low, self.toes[0]], atol=1e-6)

    def test_only_the_feet_turn(self):
        out = motion3.keep_toes_up(self.sk, self.v)
        changed = sorted(set(np.nonzero(np.abs(out - self.v).max(axis=(0, 2)) > 1e-12)[0]))
        feet = sorted(c for c, b in enumerate(animation.BODY_BONES) if b in self.ankles)
        self.assertTrue(set(changed) <= set(feet) and changed)
        P0, P1 = self.heights(self.v), self.heights(out)
        others = [b for b in range(22) if b not in self.toes]
        np.testing.assert_allclose(P1[:, others], P0[:, others], atol=1e-6)
        first = int(np.nonzero(np.abs(out - self.v).max(axis=(1, 2)) > 1e-12)[0][0])
        self.assertTrue(np.array_equal(out[:first], self.v[:first]))     # frames before untouched exactly
        WR0, _ = retarget.pose(self.sk, self.v, root_motion=False)
        WR1, _ = retarget.pose(self.sk, out, root_motion=False)
        for a in self.ankles:
            self.assertLessEqual(float(retarget.angle(WR0[:, a], WR1[:, a]).max()),
                                 np.degrees(motion3.FOOT_TURN_MAX) + 1e-6)

    def test_raw_clips(self):
        R = animation.local_rotation(self.v[:, 3:], animation.COMPRESSED)
        raw = self.v.copy()
        raw[:, 3:] = retarget._euler(R)
        raw[:, 2] = 0.0
        out = motion3.keep_toes_up(self.sk, raw, animation.RAW)
        P0 = retarget.pose(self.sk, raw, animation.RAW, root_motion=False)[1]
        P1 = retarget.pose(self.sk, out, animation.RAW, root_motion=False)[1]
        self.assertTrue((P0[:, self.toes[0], 1] < 0).any())
        reach = P0[:, self.ankles[0], 1] > 0
        self.assertGreater(P1[reach, self.toes[0], 1].min(), -0.5)

    def test_above_the_floor_unchanged(self):
        v = self.v.copy()
        v[:, 1, 1] += 3000 / self.sk.scale
        self.assertGreater(self.heights(v)[:, self.toes, 1].min(), 0)
        self.assertTrue(np.array_equal(motion3.keep_toes_up(self.sk, v), v))


if __name__ == '__main__':
    unittest.main()
