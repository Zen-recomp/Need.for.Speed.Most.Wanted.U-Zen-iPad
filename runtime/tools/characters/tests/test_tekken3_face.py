"""Unit tests of ttt2char.tekken3.face3 (a Tekken 3 fighter's face in TTT2: mouth, blinks, shut eyes) on made-up data
only: a made-up executable section (the expression table), made-up moves and their shape commands (the face a frame,
the rows that play it), made-up morphs (the joints fitted to them), a made-up skeleton (the face joints' channels),
a made-up eye atlas (its cells), a made-up jaw and made-up palettes and eye triangles (the closed-eye layer).
No game files.

    python3 -m unittest tools/characters/tests/test_tekken3_face.py
"""
import os
import struct
import sys
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.convert import face as cface, skeleton  # noqa: E402
from ttt2char.tekken3 import face3 as F, moves3  # noqa: E402
from ttt2char.ttt2 import animation  # noqa: E402


# ------------------------------------------------------------------------------------------------ made-up pieces
def table_bytes(rows):
    return b''.join(struct.pack('>3i', *r) for r in rows)


class FakeFighter:
    """Moves {ref: dict(props=[(frame, kind, value)], end=frames, b26, b27, state, clip, links=[(ref, start)])}."""

    def __init__(self, moves):
        self.moves = moves

    def move(self, ref):
        m = self.moves[ref]
        raw = bytearray(0x40)
        raw[0x26], raw[0x27] = m.get('b26', 0), m.get('b27', 0)
        return types.SimpleNamespace(raw=bytes(raw), state=m.get('state', 0), anim=m.get('clip', ref.index))

    def end_row(self, ref):
        return types.SimpleNamespace(win_start=self.moves[ref].get('end', 0))

    def props(self, ref):
        return list(self.moves[ref].get('props', ()))

    def refs(self):
        return list(self.moves)

    def rows(self, src):
        return [types.SimpleNamespace(record=types.SimpleNamespace(move=t, start=st, win_start=st))
                for t, st in self.moves[src].get('links', ())]

    def target(self, move):
        return move

    def keeps_timeline(self, record):
        return False

    def anim_ref(self, ref):
        return types.SimpleNamespace(key=self.moves[ref].get('clip', ref.index))


def cmd(frame, mask, command, frames):
    """A shape command property: (frame, kind, value)."""
    return (frame, F.SHAPE_PROPS[0] + (mask << 4 | command), frames)


def bon():
    """A made-up skeleton: a root, the head (turned), the jaw and an eye under it, a bone under the root."""
    names = ['root', F.HEAD, F.JAW, 'L_Eye_Joint', 'R_UwaMabuta_Joint', 'other']
    parent = [-1, 0, 1, 1, 1, 0]
    t = np.array([(0, 0, 0), (0, 1500, 20), (0, -40, 60), (30, 40, 70), (-30, 45, 70), (100, 0, 0)], np.float32)
    r = np.array([(0, 0, 0), (0.2, 0.1, -0.3), (0.5, 0, 0), (0, 0.3, 0), (0, 0, 0), (0, 0, 0)], np.float32)
    return dict(names=names, parent=parent, t=t, r=r, s=np.ones((6, 3), np.float32))


def world(b, local):
    """World matrices of made-up skeleton b with local matrices {index: (4, 4)} replacing the bind's."""
    from ttt2char.ttt2 import bone
    W = []
    for i, p in enumerate(b['parent']):
        L = local.get(i, bone.local_matrix(b, i))
        W.append(L if p < 0 else W[p] @ L)
    return W


# ------------------------------------------------------------------------------------------------ TTT2's face player
class ExpressionTable(unittest.TestCase):
    def test_finds_the_longest_table_ending_on_the_last_frame(self):
        good = [F.TABLE_FIRST, (4, 26, 0), (28, 98, 0), (100, 100, 1), (102, 120, 0), (122, 130, 1), (132, 140, 0),
                (142, 149, 0)]
        short = [F.TABLE_FIRST, (4, 20, 0), (21, 149, 0)]
        noise = b'\x11' * 6 + table_bytes(short) + b'\x22' * 2 + table_bytes(good) + table_bytes([(1, 0, 5)])
        rpx = types.SimpleNamespace(sections=[('text', b'\x00' * 8), ('data', noise)])
        self.assertEqual(F.expression_table(rpx, 150), good)

    def test_none_when_no_table_fits_the_library(self):
        rows = [F.TABLE_FIRST] + [(10 * k, 10 * k + 5, 0) for k in range(1, 9)]
        rpx = types.SimpleNamespace(sections=[('data', table_bytes(rows))])
        self.assertIsNone(F.expression_table(rpx, 200))        # (its last row does not end on frame 199)
        self.assertEqual(F.expression_table(rpx, 86), rows)


class LibraryPoses(unittest.TestCase):
    def test_blink_closed_and_hurt_segments(self):
        table = [(0, 0, 1), (1, 6, 0), (7, 12, 0), (13, 13, 1), (14, 15, 0), (16, 17, 0), (18, 19, 0), (20, 21, 0),
                 (22, 29, 0)]
        closure = np.zeros(30)
        closure[3:5] = [0.6, 1.0]
        closure[5] = 0.4
        closure[15] = 1.0                                       # (outside BLINK: not his)
        poses = F.library_poses(30, table, closure)
        self.assertEqual([p[1] for p in poses[1:7]], [None, None, 'shut', 'shut', None, None])
        self.assertEqual(poses[13], (0, 'shut'))                # CLOSED
        hurt = [f for f, p in enumerate(poses) if p[1] == 'hurt']
        self.assertEqual(hurt, [8, 9, 23, 24, 25, 26])           # HIT 2 (7..12) and 8 (22..29) less their edges
        self.assertEqual(poses[15], (0, None))
        self.assertTrue(all(p[0] == 0 for p in poses))          # the mouth never opens in the library

    def test_without_a_table_the_donors_lids_rule(self):
        poses = F.library_poses(4, None, np.array([0.0, 0.5, 0.9, 0.2]))
        self.assertEqual([p[1] for p in poses], [None, 'shut', 'shut', None])

    def test_only_the_knock_outs_voice_face_shuts_his_eyes(self):
        shout = F.voice_poses(np.array([0.0, 0.2, 0.3, 0.1]))
        self.assertEqual(shout, [(0, None)] * 4)                  # (an attack's shout: open eyes)
        cry = F.voice_poses(np.array([0.0, 0.6, 0.9, 0.4, 0.1]))
        self.assertEqual(cry, [(0, None)] * 5)                    # (the donor's lids open again: his face neutral)
        ko = F.voice_poses(np.array([0.0, 0.3, 0.7, 1.0, 0.8]))  # (still shut at its end: the knock-out's)
        self.assertEqual([p[1] for p in ko], [None, None, 'shut', 'shut', 'shut'])
        self.assertEqual(F.voice_poses(np.zeros(0)), [])


# ------------------------------------------------------------------------------------------------ Tekken 3's commands
class Shapes(unittest.TestCase):
    def timelines(self, moves, **kw):
        return F.Timelines(FakeFighter(moves), 17, **kw)

    def test_mouth_ramps_open_and_shut(self):
        a = moves3.Ref(False, 1)
        tl = self.timelines({a: dict(props=[cmd(2, 1, 1, 7), cmd(20, 1, 0, 3)], end=30)})
        s = tl.shapes(a)
        # 0x200 / 8 = 64 a frame from frame 2: values 64, 128, ... 512 -> shapes (v >> 7) - 1
        self.assertEqual(s[:12], [0, 0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 3])
        self.assertEqual(s[19:26], [3, 2, 1, 0, 0, 0, 0])
        self.assertEqual(len(s), 31)

    def test_eye_shapes_at_once_and_rest(self):
        a = moves3.Ref(False, 1)
        tl = self.timelines({a: dict(props=[cmd(3, 0, 2, 10), cmd(6, 0, 3, 0), cmd(9, 0, F.REST, 0)], end=12)})
        self.assertEqual(tl.shapes(a), [0, 0, 0, F.SQUEEZE, F.SQUEEZE, F.SQUEEZE, F.SHUT, F.SHUT, F.SHUT, 0, 0, 0, 0])

    def test_a_hand_command_leaves_the_head(self):
        a = moves3.Ref(False, 1)
        tl = self.timelines({a: dict(props=[cmd(1, 2, 1, 0)], end=5)})
        self.assertEqual(tl.shapes(a), [0] * 6)

    def test_eyes_shut_flag(self):
        a, b, c = (moves3.Ref(False, k) for k in (1, 2, 3))
        tl = self.timelines({a: dict(end=3, b26=F.EYES_SHUT), b: dict(end=3, state=F.EYES_SHUT),
                             c: dict(end=3, state=F.EYES_SHUT, b27=F.KEEP_OPEN)})
        self.assertEqual(tl.shapes(a), [0, F.SHUT, F.SHUT, F.SHUT])
        self.assertEqual(tl.shapes(b), [0, F.SHUT, F.SHUT, F.SHUT])
        self.assertEqual(tl.shapes(c), [0, 0, 0, 0])

    def test_the_ramp_goes_on_past_the_moves_end(self):
        a = moves3.Ref(False, 1)
        tl = self.timelines({a: dict(props=[cmd(1, 1, 1, 1), cmd(4, 1, 0, 7)], end=5, b26=F.EYES_SHUT)})
        s = tl.shapes(a)
        self.assertEqual(s[:6], [0, 1, 3, 3, 2, 2])                # (the open mouth over the shut eyes)
        self.assertEqual(s[6:], [1, 1, 0, 0, 0, 0])               # past the end: no eyes-shut flag, the mouth closes


class Rows(unittest.TestCase):
    def test_one_animation_per_sequence_from_the_frame_before(self):
        a, b, c, v = (moves3.Ref(False, k) for k in (1, 2, 3, 4))
        same = [cmd(5, 1, 1, 1), cmd(8, 1, 0, 0)]               # (0 frames: the speed it had)
        tl = F.Timelines(FakeFighter({a: dict(props=same, end=12), b: dict(props=same, end=12, clip='b'),
                                      c: dict(end=12), v: dict(props=same, end=12)}), 30, victims={v})
        ra, rb = tl.rows(a), tl.rows(b)
        self.assertEqual(ra, [(4, F.ANIMATION_PROP, F.PACK_ANIMATION | 30)])
        self.assertEqual(rb, ra)
        self.assertEqual(tl.anims, [((0, 1, 3, 3, 1, 0), False)])
        self.assertEqual(tl.rows(c), [])                          # his neutral face: no row
        self.assertEqual(tl.rows(v), [])                          # a throw victim's move: none

    def test_a_move_entered_later_plays_its_face_from_there_at_its_start(self):
        a, b = moves3.Ref(False, 1), moves3.Ref(False, 2)
        tl = F.Timelines(FakeFighter({a: dict(end=20, clip='x', links=[(b, 12)]),
                                      b: dict(props=[cmd(2, 0, 2, 0), cmd(15, 1, 1, 0)], end=20, clip='x')}), 5)
        self.assertEqual(tl.entries(b), 12)
        self.assertEqual(tl.rows(b), [(F.MOVE_START, F.ANIMATION_PROP, F.PACK_ANIMATION | 5)])
        shapes, _ = tl.anims[0]
        self.assertEqual(shapes[0], F.SQUEEZE)                   # (from frame 12 on)
        self.assertEqual(shapes[-1], F.MOUTH)

    def test_win_moves_are_their_own_animations(self):
        a, w = moves3.Ref(False, 1), moves3.Ref(False, 2)
        same = [cmd(1, 0, 2, 0)]
        tl = F.Timelines(FakeFighter({a: dict(props=same, end=4), w: dict(props=same, end=4)}), 0, wins={w})
        self.assertNotEqual(tl.rows(a), tl.rows(w))
        self.assertEqual([k[1] for k in tl.anims], [False, True])

    def test_a_pose_holds_the_face_it_ends_on(self):
        w, n = moves3.Ref(False, 1), moves3.Ref(False, 2)
        tl = F.Timelines(FakeFighter({w: dict(props=[cmd(8, 0, 2, 0)], end=10), n: dict(end=10)}), 40, wins={w})
        rows = tl.pose_rows(w, 16)                                # (a donor part 16 frames long playing the clip)
        self.assertEqual(rows, [(7, F.ANIMATION_PROP, F.PACK_ANIMATION | 40)])
        shapes, win = tl.anims[0]
        self.assertTrue(win)
        self.assertEqual(shapes, (0,) + (F.SQUEEZE,) * 9)        # frame 7 to 16: squeezed from 8 on, to the end
        held = tl.pose_rows(w, 5, hold=True)                      # (a later part holding the clip's last frame)
        self.assertEqual(held, [(F.MOVE_START, F.ANIMATION_PROP, F.PACK_ANIMATION | 41)])
        self.assertEqual(tl.anims[1], ((F.SQUEEZE,) * 5, True))   # (its frames 1..5)
        self.assertEqual(tl.pose_rows(n, 16), [])                 # a neutral face: the part keeps its own rows
        self.assertEqual(tl.pose_rows(n, 5, hold=True), [])
        voiced = tl.pose_rows(w, 5, hold=True, voices=[F.MOVE_START, 3, 9])
        self.assertEqual(voiced[1], (3, F.ANIMATION_PROP, F.PACK_ANIMATION | 42))   # (after a voice at its frame 3)
        self.assertEqual(tl.anims[2], ((F.SQUEEZE,) * 3, True))   # (frames 3..5; none past the end, none as entered)
        self.assertEqual(len(voiced), 2)


# ------------------------------------------------------------------------------------------------ the rig
class FitJoints(unittest.TestCase):
    def test_recovers_made_up_morphs(self):
        rng = np.random.default_rng(3)
        S = rng.normal(0, 10, (4, 9))
        S *= 30 / np.linalg.norm(S, axis=1, keepdims=True)       # (moves alike in size: the seeding's farthest points)
        W = np.zeros((300, 4))
        for i in range(300):
            if i < 160:                                         # (points wholly on one joint, as the mouth's middle)
                W[i, i % 4] = 1.0
                continue
            k = rng.choice(4, 2, replace=False)
            W[i, k] = rng.dirichlet([1, 1]) * rng.uniform(0.3, 1)
        Y = W @ S
        Sf, Wf = F.fit_joints(Y, 4, influences=2)
        self.assertTrue((Wf >= 0).all())
        self.assertTrue((Wf.sum(1) <= 1 + 1e-9).all())
        self.assertTrue(((Wf > 0).sum(1) <= 2).all())
        err = np.linalg.norm(Wf @ Sf - Y, axis=1)
        self.assertLess(np.sqrt((err ** 2).mean()), 0.05 * np.linalg.norm(Y, axis=1).mean())

    def test_weights_are_non_negative_and_capped(self):
        S = np.eye(3)
        self.assertTrue(np.allclose(F._weights(S, np.array([0.5, 0.2, 0.0]), 3), [0.5, 0.2, 0]))
        w = F._weights(S, np.array([2.0, 2.0, -1.0]), 3)
        self.assertAlmostEqual(w.sum(), 1.0)
        self.assertEqual(w[2], 0)


class Motions(unittest.TestCase):
    def test_morph_rig_amounts(self):
        sig = {F.JAW: {'mouth': np.array([0, -30.0, 0]), 'squeeze': np.zeros(3), 'shut': np.zeros(3)},
               'L_UwaMabuta_Joint': {'mouth': np.zeros(3), 'squeeze': np.array([0, -2.0, 0]),
                                     'shut': np.array([0, -4.0, 0])}}
        rig = F.MorphRig(list(sig), sig, [{}])
        self.assertTrue(np.allclose(rig.motion(2)[F.JAW][1], [0, -20, 0]))
        self.assertTrue(np.allclose(rig.motion(F.SHUT)['L_UwaMabuta_Joint'][1], [0, -4, 0]))
        self.assertTrue(np.allclose(rig.motion(0, 'hurt')['L_UwaMabuta_Joint'][1], [0, -4, 0]))
        self.assertTrue(np.allclose(rig.motion(0, 'win')['L_UwaMabuta_Joint'][1], [0, -2, 0]))
        self.assertTrue(np.allclose(rig.motion(0)[F.JAW][1], 0))

    def test_look_rig_jaw_turns_about_its_hinge_and_layers_come_out(self):
        hinge = np.array([0, 1400.0, 30])
        layers = {('shut', 'L'): ('L_UwaMabuta_Joint', np.array([0, 0, 2.0])),
                  ('hurt', 'L'): ('L_Eye_Joint', np.array([0, 0, 3.0]))}
        rig = F.LookRig([F.JAW, 'L_UwaMabuta_Joint', 'L_Eye_Joint'], hinge, 0.3, layers, {})
        R, t = rig.motion(F.MOUTH)[F.JAW]
        self.assertTrue(np.allclose(R @ hinge + t, hinge))
        self.assertAlmostEqual(np.arccos((np.trace(R) - 1) / 2), 0.3)
        R1, _ = rig.motion(1)[F.JAW]
        self.assertAlmostEqual(np.arccos((np.trace(R1) - 1) / 2), 0.1)
        m = rig.motion(F.SQUEEZE)
        self.assertTrue(np.allclose(m['L_UwaMabuta_Joint'][1], [0, 0, 2]))
        self.assertTrue(np.allclose(m['L_Eye_Joint'][1], 0))
        m = rig.motion(0, 'hurt')
        self.assertTrue(np.allclose(m['L_Eye_Joint'][1], [0, 0, 3]))
        self.assertEqual(rig.eye_layer('win'), 'shut')          # (no happy layer: the calm one)

    def test_jaw_angle_opens_the_front_by_the_gap(self):
        pos = np.array([[0, 0, 100.0], [0, 5, 50], [0, 0, 120]])
        w = np.array([1.0, 1.0, 0.2])
        a = F.jaw_angle(pos, w, np.zeros(3), 40.0)
        c, s = np.cos(a), np.sin(a)
        R = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
        self.assertAlmostEqual(np.linalg.norm(R @ pos[0] - pos[0]), 40.0)
        self.assertEqual(F.jaw_angle(pos, np.zeros(3), np.zeros(3), 40.0), 0.0)


class Reweigh(unittest.TestCase):
    def test_head_share_moves_to_the_face_joints(self):
        bones = np.array([[2, 2, 2, 2], [2, 7, 2, 2], [5, 6, 7, 8]])
        weights = np.array([[1.0, 0, 0, 0], [0.6, 0.4, 0, 0], [0.4, 0.3, 0.2, 0.1]])
        rig = {0: {F.JAW: 0.5}, 1: {F.JAW: 0.5}, 2: {F.JAW: 1.0}}
        b, w = F.reweigh(bones, weights, rig, 2, {F.JAW: 9})
        got = [{int(x): y for x, y in zip(b[v], w[v]) if y > 0} for v in range(3)]
        self.assertEqual(set(got[0]), {2, 9})
        self.assertAlmostEqual(got[0][9], 0.5)
        self.assertAlmostEqual(got[1][2], 0.3)
        self.assertAlmostEqual(got[1][9], 0.3)
        self.assertAlmostEqual(got[1][7], 0.4)
        self.assertEqual(got[2], {5: 0.4, 6: 0.3, 7: 0.2, 8: 0.1})   # (no head weight: kept)
        self.assertTrue(np.allclose(w.sum(1), 1))

    def test_corner_weights(self):
        out = F.reweigh_corner({2: 0.8, 4: 0.2}, {'k': {F.JAW: 0.25}}, 'k', 2, {F.JAW: 9})
        self.assertAlmostEqual(out[9], 0.2)
        self.assertAlmostEqual(out[2], 0.6)
        self.assertEqual(F.reweigh_corner({4: 1.0}, {'k': {F.JAW: 1}}, 'k', 2, {F.JAW: 9}), {4: 1.0})


class Channels(unittest.TestCase):
    def test_joint_motion_reaches_the_vertices(self):
        b = bon()
        a = 0.4
        c, s = np.cos(a), np.sin(a)
        R = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
        hinge = np.array([0, 1460.0, 80])
        rig = F.LookRig([F.JAW, 'R_UwaMabuta_Joint'], hinge, a, {('shut', 'R'): ('R_UwaMabuta_Joint',
                                                                                 np.array([1.0, 2, 3]))}, {})
        extras = np.full((1, cface.CHANNELS - F.EXTRA, 3), 0.25)
        vals = F.channel_values(rig, b, [(0, None), (F.MOUTH, 'shut')], extras)
        self.assertEqual(vals.shape, (2, cface.CHANNELS, 3))
        self.assertTrue(np.allclose(vals[:, F.EXTRA:], 0.25))
        names = {n: i for i, n in enumerate(b['names'])}
        bind = world(b, {})

        def posed(f):
            local = {}
            for name in (F.JAW, 'R_UwaMabuta_Joint', 'L_Eye_Joint'):
                k = skeleton.FACE.index(name)
                L = np.eye(4)
                L[:3, :3] = animation.local_rotation(vals[f, 2 * k + 1], animation.COMPRESSED)
                L[:3, 3] = vals[f, 2 * k]
                local[names[name]] = L
            return world(b, local)
        W0, W1 = posed(0), posed(1)
        x = np.array([3.0, 1420, 110, 1])
        for name in (F.JAW, 'R_UwaMabuta_Joint', 'L_Eye_Joint'):       # frame 0: the bind
            i = names[name]
            self.assertTrue(np.allclose(W0[i], bind[i], atol=1e-4))
        j = names[F.JAW]
        moved = W1[j] @ np.linalg.inv(bind[j]) @ x
        self.assertTrue(np.allclose(moved[:3], R @ (x[:3] - hinge) + hinge, atol=1e-3))
        e = names['R_UwaMabuta_Joint']
        self.assertTrue(np.allclose((W1[e] @ np.linalg.inv(bind[e]) @ x)[:3], x[:3] + [1, 2, 3], atol=1e-3))
        i = names['L_Eye_Joint']
        self.assertTrue(np.allclose(W1[i], bind[i], atol=1e-4))         # (not in the rig: the bind)


class Driven(unittest.TestCase):
    def test_no_morph_or_layer_on_a_joint_the_game_turns(self):
        b = bon()
        joints = F.morph_joints(b)
        self.assertEqual(joints[0], F.JAW)
        self.assertIn('R_UwaMabuta_Joint', joints)
        self.assertFalse(set(joints) & set(F.DRIVEN))
        self.assertIn('L_Eye_Joint', F.DRIVEN)
        self.assertFalse(set(F.LAYER_JOINTS.values()) & set(F.DRIVEN))
        self.assertEqual(len(set(F.LAYER_JOINTS.values())), len(F.LAYER_JOINTS))


class Reroot(unittest.TestCase):
    def test_face_root_moves_under_the_head_bone_at_the_same_place(self):
        from ttt2char.ttt2 import bone
        names = ['root', 'neck', 'ATAMA_jnt', 'assist', F.HEAD, F.JAW]
        b = dict(names=names, parent=[-1, 0, 1, 0, 3, 4],
                 t=np.array([(0, 0, 0), (0, 600, 0), (0, 40, 5), (0, 650, 0), (0, 50, 0), (0, 5, 40)], np.float32),
                 r=np.array([(0, 0, 0), (0.3, 0, 0), (0.2, 0.4, 0), (0, 0, 0.1), (1.5, 0, 1.57), (0, 0, 0)],
                            np.float32),
                 s=np.ones((6, 3), np.float32))
        before = bone.world_matrices(b)
        F.reroot(b, 'ATAMA_jnt')
        self.assertEqual(b['parent'][4], 2)
        self.assertEqual(b['parent'][5], 4)                     # (the face joints keep their root)
        self.assertTrue(np.allclose(bone.world_matrices(b), before, atol=1e-4))
        again = [list(x) for x in b['t']]
        F.reroot(b, 'ATAMA_jnt')                                # (twice: no change)
        self.assertEqual([list(x) for x in b['t']], again)
        b2 = dict(b, names=names[:4] + ['x', 'y'])
        self.assertIs(F.reroot(b2, 'ATAMA_jnt'), b2)            # (no face root: as it was)


# ------------------------------------------------------------------------------------------------ the 3DS eyes
class EyeCells(unittest.TestCase):
    def atlas(self):
        h, w = 128, 256
        img = np.zeros((h, w, 4), np.uint8)
        skin, white, dark = (230, 160, 40, 255), (250, 250, 250, 255), (60, 30, 10, 255)

        def cell(i, j):
            return img[64 * j:64 * j + 64, 64 * i:64 * i + 64]
        o = cell(0, 0)                                          # open: white with a pupil
        o[:] = white
        o[24:40, 24:40] = dark
        for i, sign in ((1, -1), (2, 1)):                       # closed: skin with an arc
            c = cell(i, 0)
            c[:] = skin
            for x in range(8, 56):
                y = int(32 + sign * (x - 32) ** 2 / 40.0)
                c[y:y + 2, x] = dark
        c = cell(1, 1)                                          # half closed: skin over an eye's white
        c[:] = skin
        c[40:, 10:54] = white
        c = cell(0, 1)                                          # looking aside: white, pupil
        c[:] = white
        c[24:40, 4:20] = dark
        cell(3, 0)[:] = skin                                    # (more skin: the skin colour)
        cell(3, 1)[:] = skin
        cell(2, 1)[:] = skin
        return img

    def test_classes_the_cells(self):
        uv = np.array([[0.02, 0.02], [0.23, 0.03], [0.1, 0.48]])
        size, own, states = F.eye_cells(self.atlas(), uv)
        self.assertEqual(list(size), [0.25, 0.5])
        self.assertEqual(own, (0, 0))
        self.assertEqual(states['shut'], (1, 0))
        self.assertEqual(states['win'], (2, 0))
        self.assertEqual(states['hurt'], (1, 1))

    def test_relaid_atlas_keeps_each_cell_and_borders_it_with_its_own_edge(self):
        img = np.zeros((128, 256, 4), np.uint8)
        for i in range(4):
            for j in range(2):
                img[64 * j:64 * j + 64, 64 * i:64 * i + 64] = (40 * i + 10, 100 * j + 20, 7, 255)
        img[64:128, 64:128][0, :] = (1, 2, 3, 255)              # (cell (1, 1)'s top row: its own edge)
        cells = [(0, 0), (1, 0), (2, 0), (1, 1)]
        out, maps = F.padded_atlas(img, (0.25, 0.5), cells)
        H, W = out.shape[:2]
        self.assertEqual((W & (W - 1), H & (H - 1)), (0, 0))   # (powers of two)
        self.assertEqual(sorted(maps), sorted(cells))
        rng = np.random.default_rng(3)
        for i, j in cells:
            scale, offset = maps[(i, j)]
            for u, v in rng.uniform(0.02, 0.98, (20, 2)):
                a = np.array([(i + u) * 0.25, (j + v) * 0.5])
                b = a * scale + offset
                src = img[int(a[1] * 128), int(a[0] * 256)]
                self.assertEqual(tuple(out[int(b[1] * H), int(b[0] * W)]), tuple(src))
            # around the cell: only its own colours (its edge texels), never another cell's
            lo = (np.array([i * 0.25, j * 0.5]) * scale + offset) * (W, H)
            hi = (np.array([(i + 1) * 0.25, (j + 1) * 0.5]) * scale + offset) * (W, H)
            x0, y0 = int(round(lo[0])), int(round(lo[1]))
            x1, y1 = int(round(hi[0])), int(round(hi[1]))
            ring = np.concatenate([out[max(y0 - 20, 0):y0, x0:x1].reshape(-1, 4),
                                   out[y1:y1 + 20, x0:x1].reshape(-1, 4),
                                   out[y0:y1, max(x0 - 20, 0):x0].reshape(-1, 4),
                                   out[y0:y1, x1:x1 + 20].reshape(-1, 4)])
            own = {tuple(c) for c in img[64 * j:64 * j + 64, 64 * i:64 * i + 64].reshape(-1, 4)}
            self.assertTrue(len(ring) and all(tuple(c) in own for c in ring), (i, j))
        # cell (1, 1)'s border above it repeats its own top row
        scale, offset = maps[(1, 1)]
        top = int(round((np.array([0.3, 0.5]) * scale + offset)[1] * H))
        self.assertEqual(tuple(out[top - 5, int((np.array([0.3, 0.5]) * scale + offset)[0] * W)]), (1, 2, 3, 255))


# ------------------------------------------------------------------------------------------------ closed-eye layer
def tim(clut_xy, image_wh):
    """A made-up 4-bit TIM: a 16-colour palette at clut_xy and an image of image_wh (0 x 0: none)."""
    clut = struct.pack('<I4H', 12 + 32, clut_xy[0], clut_xy[1], 16, 1) + struct.pack('<16H', *([0x8000] * 16))
    w, h = image_wh
    image = struct.pack('<I4H', 12 + 2 * w * h, 0, 0, w, h) + bytes(2 * w * h)
    return struct.pack('<II', 0x10, 8) + clut + image


def poly(part, vidx, clut, nrm):
    """A made-up posed triangle (model3.Polygon) of head part `part` drawn with `clut`, its corners' normal nrm
    (game space)."""
    from ttt2char.tekken3 import model3
    p = model3.Polygon()
    p.part, p.slot, p.kind, p.ds, p.bias = part, 0, 'C', False, 0
    p.pos = np.array([(0, 0, 0), (10, 0, 0), (0, 10, 0)], np.float64)
    p.nrm = np.tile(np.array(nrm, np.float64), (3, 1))
    p.uv = np.array([(0, 0), (8, 0), (0, 8)], np.float64)
    p.tpage, p.clut, p.vidx, p.src = 6, clut, list(vidx), None
    return p


EYE, SKIN, LID, SHUT_PALETTE = 100, 200, 300, 999


def head():
    """A made-up head part (19): an eye triangle a side (EYE: folds to a third of its area in the shut shape), a skin
    triangle (unchanged) and a lid triangle (opens from nothing): (model, polys, shapes {(19, v): (6, 3)})."""
    shapes = {}

    def put(v, p, shut=None):
        a = np.tile(np.array(p, np.float64), (F.SHAPES, 1))
        if shut is not None:
            a[F.SQUEEZE] = a[F.SHUT] = shut
        shapes[(19, v)] = a
    for side, x in ((0, -60.0), (1, 60.0)):
        b = 3 * side
        put(b, (x, 900, 40)), put(b + 1, (x, 960, 40)), put(b + 2, (x, 930, 100), shut=(x, 930, 60))
    put(6, (0, 800, 120)), put(7, (20, 800, 120)), put(8, (0, 820, 120))
    put(9, (0, 990, 50)), put(10, (5, 990, 50)), put(11, (0, 990, 50.5), shut=(0, 960, 50))
    polys = [poly(19, (0, 1, 2), EYE, (-1, 0, 0)), poly(19, (3, 4, 5), EYE, (1, 0, 0)),
             poly(19, (6, 7, 8), SKIN, (0, 0, -1)), poly(19, (9, 10, 11), LID, (0, 0, -1))]
    model = types.SimpleNamespace(parts=[types.SimpleNamespace(record=19, present=True, shapes=lambda: F.SHAPES)])
    return model, polys, shapes


def face_bon():
    """A made-up skeleton: the head's face root and five face joints under it."""
    names = ['root', F.HEAD, F.JAW, 'L_UwaMabuta_Joint', 'L_Hoho_Joint', 'R_Hoho_Joint']
    t = np.array([(0, 0, 0), (0, 900, 0), (0, -40, 60), (-60, 60, 40), (-50, 0, 60), (50, 0, 60)], np.float32)
    return dict(names=names, parent=[-1, 0, 1, 1, 1, 1], t=t, r=np.zeros((6, 3), np.float32),
                s=np.ones((6, 3), np.float32))


class ClosedEyeLayer(unittest.TestCase):
    def patched(self):
        from unittest import mock
        from ttt2char.tekken3 import body3
        model, polys, shapes = head()
        return model, polys, shapes, (mock.patch.object(F, 'head_shapes', lambda m, tp: shapes),
                                      mock.patch.object(body3, 'bind_polys', lambda m, tp: polys))

    def test_the_palette_without_an_image(self):
        from ttt2char.tekken3 import model3
        c = types.SimpleNamespace(clut_y=504, tim_x=384)
        v = model3.Vram(model3.tims(tim((240, 2), (0, 0)) + tim((0, 0), (4, 4))), c)
        self.assertEqual(v.bare_palettes, [((2 + 504) << 6) | (240 // 16)])
        self.assertEqual(F.closed_eye_palette(v), v.bare_palettes[0])
        two = model3.Vram(model3.tims(tim((240, 2), (0, 0)) + tim((224, 2), (0, 0))), c)
        self.assertIsNone(F.closed_eye_palette(two))
        self.assertIsNone(F.closed_eye_palette(model3.Vram(model3.tims(tim((0, 0), (4, 4))), c)))

    def test_the_eyes_palette_is_the_one_that_loses_its_area_when_shut(self):
        model, polys, shapes, (p1, p2) = self.patched()
        with p1, p2:
            self.assertEqual(F.eye_clut(model, None), EYE)
        for k in ((19, 2), (19, 5)):            # (eyes that stay open: no eye palette)
            shapes[k][F.SHUT] = shapes[k][0]
        with p1, p2:
            self.assertIsNone(F.eye_clut(model, None))

    def test_layers_shown_outside_the_rigs_shut_eye_and_hidden_inside_it(self):
        model, polys, shapes, (p1, p2) = self.patched()
        sig = {F.JAW: {'mouth': np.array([0, -30.0, 0]), 'squeeze': np.zeros(3), 'shut': np.zeros(3)},
               'L_UwaMabuta_Joint': {'mouth': np.zeros(3), 'squeeze': np.array([0, 0, -5.0]),
                                     'shut': np.array([0, 0, -5.0])}}
        rig = F.MorphRig(list(sig), sig, [{(19, 2): {'L_UwaMabuta_Joint': 1.0}}])
        rig.layers = [None]
        with p1, p2:
            F.eye_layers(rig, [model], None, face_bon(), [SHUT_PALETTE])
        layer = rig.layers[0]
        self.assertEqual((layer['clut'], layer['palette']), (EYE, SHUT_PALETTE))
        self.assertEqual(sorted(layer['pos']), [(19, v) for v in range(6)])
        self.assertEqual(rig.joints[-2:], ['L_Hoho_Joint', 'R_Hoho_Joint'])          # (an eye each, x < 0 first)
        for v, joint, n in ((0, 'L_Hoho_Joint', (-1, 0, 0)), (2, 'L_Hoho_Joint', (-1, 0, 0)),
                            (4, 'R_Hoho_Joint', (1, 0, 0))):
            self.assertEqual(rig.weights[0][(19, (F.LAYER_KEY, v))], {joint: 1.0})
            size = 60.0                                   # (the eye's neutral extent: 900..960)
            shut_eye = shapes[(19, v)][0] + (np.array([0, 0, -5.0]) if v == 2 else 0)   # (the rig's own shut eye)
            shown = layer['pos'][(19, v)] + rig.motion(F.SHUT)[joint][1]
            self.assertTrue(np.allclose(shown, shut_eye + F.EPS * size * np.array(n)), v)
            self.assertTrue(np.allclose(rig.motion(F.SQUEEZE)[joint][1], rig.motion(F.SHUT)[joint][1]))
            self.assertTrue(np.allclose(rig.motion(0, 'hurt')[joint][1], rig.motion(F.SHUT)[joint][1]))
            hidden = layer['pos'][(19, v)] + rig.motion(2)[joint][1]
            self.assertTrue(np.allclose(hidden, shut_eye - (F.DEPTH - F.EPS) * size * np.array(n)), v)

    def test_no_layer_without_a_free_joint(self):
        model, polys, shapes, (p1, p2) = self.patched()
        b = face_bon()
        sig = {j: {'mouth': np.zeros(3), 'squeeze': np.zeros(3), 'shut': np.zeros(3)} for j in b['names'][2:]}
        rig = F.MorphRig(list(sig), sig, [{}])
        rig.layers = [None]
        said = []
        with p1, p2:
            F.eye_layers(rig, [model], None, b, [SHUT_PALETTE], log=said.append)
        self.assertEqual(rig.layers, [None])
        self.assertEqual(len(rig.joints), 4)
        self.assertTrue(said and 'keep their palette' in said[0])

    def test_layer_polygons_copy_the_eyes_with_the_closed_palette(self):
        from ttt2char.tekken3 import model3
        _, polys, shapes = head()
        pos = {(19, v): np.array([v, 2.0 * v, 3.0 * v]) for v in range(6)}
        out = F.eye_layer_polys(polys, dict(clut=EYE, palette=SHUT_PALETTE, pos=pos))
        self.assertEqual(len(out), 2)
        for q, src in zip(out, polys[:2]):
            self.assertEqual(q.clut, SHUT_PALETTE)
            self.assertEqual(q.vidx, [(F.LAYER_KEY, v) for v in src.vidx])
            self.assertTrue(np.allclose(model3.AXES @ q.pos.T, np.array([pos[(19, v)] for v in src.vidx]).T))
            self.assertTrue(np.allclose(q.uv, src.uv))
        self.assertEqual(polys[0].clut, EYE)                   # (the eye itself unchanged)
        m = model3.Mesh(out)
        self.assertEqual(m.pages, [(6, SHUT_PALETTE)])


if __name__ == '__main__':
    unittest.main()
