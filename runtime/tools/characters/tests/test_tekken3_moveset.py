"""Unit tests of ttt2char.tekken3.moveset3 (a Tekken 3 fighter grafted onto a TTT2 moveset) on made-up data: the
made-up D file and program of test_tekken3_moves, their rows converted to TTT2 rows (commands, who, groups,
sequences, requirements, the END), the learnt votes, the donor rows his own input answers, and the reaction a made-up
donor's rows give an attack (no game files and none of the games' numbers needed).

    python3 -m unittest tools/characters/tests/test_tekken3_moveset.py
"""
import collections
import os
import sys
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char.tekken3 import exe as X  # noqa: E402
from ttt2char.tekken3 import moves3  # noqa: E402
from ttt2char.tekken3 import moveset3 as G  # noqa: E402
from ttt2char.tekken3.moves3 import Ref  # noqa: E402
from test_tekken3_moves import CELL, D, FID, NONE, STAND, dfile, move, program, record, sample  # noqa: E402

ALWAYS = 0                                       # the made-up donor's requirement list [(0, 0)]


def cancel(cmd, move_id=10, req=0, param=0, who=0, flags=6, win=(1, 255), start=1):
    return X.Cancel(cmd, who, req, param, move_id, flags, win[0], win[1], start)


def bare(fighter, learnt=None):
    """A Graft3 with only the tables and state its list conversion needs (his own moves at 100 + index, his stance
    own move 0, his crouch the common file's move 0)."""
    g = object.__new__(G.Graft3)
    g.f, g.L, g.d = fighter, learnt or G.Learnt(), None
    g.T = {'requirements': [dict(condition=0, param=0), dict(condition=G.TT_END, param=0)],
           'cancel_extras': [dict(value=128)], 'input_sequences': [], 'inputs': [], 'group_cancels': [],
           'cancels': [], 'moves': []}
    g.req_index = G.Graft3._index_lists(g.T['requirements'], lambda r: r['condition'] == G.TT_END,
                                        lambda r: (r['condition'], r['param']))
    g.extra_index, g.extra_default = {128: 0}, {k: 0 for k in ('press', 'auto', 'end', 'group', 'dash', 'sequence')}
    g.seq_index, g.cache, g.victims, g.connects = {}, {}, {}, {}
    g.stats, g.dropped = collections.Counter(), collections.Counter()
    g.newidx = {Ref(False, i): 100 + i for i in range(len(fighter.own.moves))}
    g.stance, g.crouch = Ref(False, 0), Ref(True, 0)
    g.alloc_ok = g.linking = 0
    g.ref_victim, g.pool, g._pool, g.reaction_choice, g.dn_first = fighter, [], None, {}, {}
    return g


def fighter():
    data, common, exe = sample()
    return moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL)


class CommandTest(unittest.TestCase):
    def test_directions(self):
        self.assertEqual(G.directions(STAND | 1), 0x70)                 # b, N, f
        self.assertEqual(G.directions(D(3) | 1), 0x8)                   # d/f
        self.assertEqual(G.directions(D(*range(1, 10)) | 1), 0)         # every direction: any
        self.assertEqual(G.directions(D(7, 8, 9)), 0x380)

    def test_buttons(self):
        self.assertEqual(G.buttons(STAND | 3), G.PRESS | 3)              # 1+2: a chord
        self.assertEqual(G.buttons(STAND | 0x10 | 3), G.ANY | 3)         # 1|2: either
        self.assertEqual(G.buttons(STAND | 0x10 | 1), G.PRESS | 1)       # one button: pressed
        self.assertEqual(G.buttons(D(2) | 0x10), 0)                      # a direction alone

    def test_window(self):
        self.assertEqual(G.window(moves3.OPEN_WINDOW), G.OPEN)
        self.assertEqual(G.window(30), 30)

    def test_requirements(self):
        self.assertEqual(G.requirement_rows(0, 0), [(0, 0)])
        self.assertEqual(G.requirement_rows(2, 1536), [(3, 1536)])
        self.assertEqual(G.requirement_rows(5, 1536), [(6, 1536)])
        self.assertEqual(G.requirement_rows(25, 1800), [(G.NEAR, 1800)])
        self.assertEqual(G.requirement_rows(36, 0), [(G.BACK_TURNED, 0)])
        self.assertEqual(G.requirement_rows(62, 0), [(G.SIDE[0], 0)])
        self.assertEqual(G.requirement_rows(65, 0), [(G.SIDE_AWAY[1], 0)])     # turned away: one condition
        self.assertIsNone(G.requirement_rows(48, 0))
        self.assertIsNone(G.requirement_rows(51, 0))                            # body contact: TTT2 has none

    def test_throw_states(self):
        # "my throw connected" by the opponent's state and side: TTT2's code is Tekken 3's + 1 (2..19 -> 3..20)
        self.assertEqual(G.THROW_CONNECTS, frozenset(range(2, 20)))
        self.assertEqual(G.requirement_rows(10, 1536), [(11, 1536)])           # lying, caught from the front
        self.assertEqual(G.requirement_rows(19, 900), [(20, 900)])
        self.assertEqual([G.throw_side(c) for c in (3, 4, 5, 6)], [3, 4, 5, 6])
        self.assertEqual([G.throw_side(c) for c in (11, 12, 13, 14, 19)], [3, 4, 5, 6, 3])

    def test_sequence_inputs(self):
        s = X.Sequence(12, (2, 3 | 1 << 8, 6 | 0x13 << 8))
        self.assertEqual(G.sequence_inputs(s), [(0x4, G.RELEASED), (0x8, 1), (0x40, G.ANY | 3)])
        self.assertEqual(G.sequence_inputs(X.Sequence(0, (6, 5, 6))),
                         [(0x40, G.RELEASED), (G.NEUTRAL, G.RELEASED), (0x40, G.RELEASED)])

    def test_hit_locations(self):
        self.assertEqual(G.hit_location(0), 0)
        self.assertEqual(G.hit_location(2), 5)          # the head slot -> ATAMA
        self.assertEqual(G.hit_location(11), 3)         # the pelvis -> KOSHI
        self.assertEqual(G.hit_location(23), 71)        # a point the program names -> a still point
        self.assertIsNone(G.hit_location(40))

    def test_steps(self):
        f = fighter()
        self.assertEqual(G.t3_step(f, cancel(STAND | 1)), ('p', 5, 1))
        self.assertEqual(G.t3_step(f, cancel(STAND | 0x13)), ('p', 5, 1))
        self.assertEqual(G.t3_step(f, cancel(D(2, 3) | 8)), ('p', 2, 8))
        self.assertEqual(G.t3_step(f, cancel(X.DASH)), ('d', 6))
        self.assertEqual(G.t3_step(f, cancel(0x10)), 'auto')
        self.assertIsNone(G.t3_step(f, cancel(D(2))))
        self.assertEqual(G.t3_step(f, cancel(0xC00E)), ('s', ((2, 0), (3, 0), (6, 1))))
        ranks = [G.step_rank(s) for s in ('auto', ('p', 5, 1), ('p', 5, 3), ('p', 2, 1), ('d', 6))]
        self.assertEqual(ranks, sorted(ranks))


class ListTest(unittest.TestCase):
    def setUp(self):
        self.f = fighter()
        self.g = bare(self.f)

    def test_stance_list(self):
        rows = self.g.conv_list(Ref(False, 0))
        self.assertEqual([(r['direction'], r['button'], r['move_id']) for r in rows],
                         [(0x70, G.PRESS | 1, 101), (G.GROUP, 0, 0), (G.DASH_FORWARD, 0, 101),
                          (G.LIST_END, 0, G.STANDING)])
        first, dash, end = rows[0], rows[2], rows[3]
        self.assertEqual((first['req'], first['win_start'], first['win_end'], first['start_frame']),
                         (ALWAYS, 1, G.OPEN, 1))
        self.assertEqual(G.tagsystem.reqs(self.g.T, dash['req']), [(G.NEAR, 1800)])
        self.assertEqual((end['win_start'], end['win_end'], end['start_frame']), (0, 0, 0))
        self.assertEqual(self.g.dropped['row: for other fighters'], 2)        # d+2 here, u+3 in the group

    def test_group(self):
        self.g.conv_list(Ref(False, 0))
        group = self.g.T['group_cancels']
        self.assertEqual([(r['direction'], r['button'], r['move_id']) for r in group],
                         [(0x2, G.PRESS | 4, G.CROUCHING), (0x100, G.PRESS | 8, 103), (G.GROUP_END, 0, 0)])
        self.assertEqual(self.g.conv_group(5), 0)                              # converted once

    def test_jab_list(self):
        rows = self.g.conv_list(Ref(False, 1))
        auto, either, end = rows
        self.assertEqual((auto['direction'], auto['button'], auto['win_start'], auto['win_end'], auto['move_id']),
                         (0, 0, 8, 10, 102))
        self.assertEqual(G.tagsystem.reqs(self.g.T, auto['req']), [(G.HIT, 0)])
        self.assertEqual((either['direction'], either['button']), (0x70, G.ANY | 3))
        self.assertEqual((end['win_start'], end['win_end'], end['move_id']), (30, G.OPEN, G.STANDING))

    def test_learnt_extradata(self):
        L = G.Learnt()
        L.extradata[('press', 0x0E)][150] += 2
        g = bare(self.f, L)
        either = g.conv_list(Ref(False, 1))[1]
        self.assertEqual(g.T['cancel_extras'][either['extradata']]['value'], 150)
        end = g.conv_list(Ref(False, 1))[2]
        self.assertEqual(g.T['cancel_extras'][end['extradata']]['value'], 128)      # nothing learnt: the donor's

    def test_turned_to_him(self):
        # a row that keeps the facing (mode 6) into an attack, from a move that keeps turning to the opponent: the
        # learnt value of a row that aims (made-up values)
        L = G.Learnt()
        L.extradata[('press', moves3.KEEP_AIM)][0x80] += 3
        L.extradata[('press', moves3.AIM_MODE)][0x182] += 3
        g = bare(self.f, L)
        value = lambda row: g.T['cancel_extras'][row['extradata']]['value']
        self.assertEqual(value(g.conv_list(Ref(False, 0))[0]), 0x182)               # stance: 1 -> jab
        self.assertEqual(value(g.conv_row(cancel(STAND | 1), Ref(False, 1))), 0x80)  # from the jab: kept
        self.assertEqual(value(g.conv_row(cancel(STAND | 1), group=5)), 0x182)       # a group the stance calls
        # (and the stance's f,f row into the jab)
        self.assertEqual(g.stats['rows from a move that keeps facing the opponent into an attack: turned to him'], 3)

    def test_jump_takes_the_donor_jump_value(self):
        # a row that turns him to the opponent into a jump (jumps_aimed) takes the donor stance's value for a jump of
        # its input (made-up values); other inputs and other rows keep theirs
        g = self.g
        g.jump_extra = {(0x70, G.PRESS | 1): 0x219}
        value = lambda row: g.T['cancel_extras'][row['extradata']]['value']
        self.f.jumps_aimed = lambda r: r.move == 10
        self.assertEqual(value(g.conv_row(cancel(STAND | 1), Ref(False, 1))), 0x219)
        self.assertEqual(value(g.conv_row(cancel(STAND | 2), Ref(False, 1))), 128)          # no such jump: the donor's
        self.assertEqual(value(g.conv_row(cancel(STAND | 1, move_id=11), Ref(False, 1))), 128)   # not a jump
        self.assertEqual(g.stats["rows into a jump that turns him to the opponent: the donor stance's jump value"], 1)

    def test_capture_only_on_throw_connects(self):
        # the learnt 'auto' value is the capture (a throw pair's row): a walk or follow-up row gets the next one, a
        # throw-connect row into a connect with a victim the donor's capture, one into a move without a victim not
        L = G.Learnt()
        L.extradata[('auto', 6)].update({0x1234: 9, 0x9234: 2, 0x401: 1})
        g = bare(self.f, L)
        g.capture = 0x1234
        value = lambda row: g.T['cancel_extras'][row['extradata']]['value']
        # (rows of no known move: the next move plays its own clip, the frame count is not kept: 0x401 -> 0x1)
        self.assertEqual(value(g.conv_row(cancel(moves3.ANY_OF))), 0x1)
        self.assertEqual(value(g.conv_row(cancel(STAND))), 0x1)                       # a direction row
        self.assertEqual(value(g.conv_row(cancel(moves3.ANY_OF, req=2, param=1536))), 0x1)     # no victim
        self.assertEqual(g.stats['throw-connect rows into a move with no victim: no capture'], 1)
        g.connects[self.f.target(10)] = 0
        row = g.conv_row(cancel(moves3.ANY_OF, req=2, param=1536))
        self.assertEqual(value(row), 0x1234)
        self.assertEqual(G.tagsystem.reqs(g.T, row['req']), [(3, 1536)])
        g.capture = None                                                          # no donor capture: learnt
        self.assertEqual(value(g.conv_row(cancel(moves3.ANY_OF))), 0x1234)

    def test_sequence_row(self):
        row = self.g.conv_row(cancel(0xC00E))
        self.assertEqual(row['direction'], G.SEQ0)
        s = self.g.T['input_sequences'][0]
        self.assertEqual((s['window'], s['amount']), (12, 3))
        self.assertEqual([(x['direction'], x['button']) for x in self.g.T['inputs']],
                         [(0x4, G.RELEASED), (0x8, G.RELEASED), (0x40, G.PRESS | 1)])
        self.assertEqual(self.g.conv_row(cancel(0xC00E))['direction'], G.SEQ0)       # the same sequence again
        self.assertEqual(len(self.g.T['input_sequences']), 1)

    def test_dropped_rows(self):
        self.assertIsNone(self.g.conv_row(cancel(STAND | 1, req=48)))
        self.assertIsNone(self.g.conv_row(cancel(STAND | 1, move_id=5)))                # gid 5: not in his map
        self.assertIsNone(self.g.conv_row(cancel(0xC010)))                              # no such sequence
        self.assertEqual(sum(self.g.dropped.values()), 3)

    def test_unconverted_common_move(self):
        self.g.stance = self.g.crouch = None
        self.assertIsNone(self.g.target(40))                     # not while linking: not converted
        self.assertEqual(self.g.stats['common-file moves converted (his rows go on to them)'], 0)


class KeepFrameTest(unittest.TestCase):
    """A row keeps the frame count (KEEP_FRAME) only into a move of the same clip (a string's part of one clip goes
    on in it; a jump's kick or the stance's jump play their own clip from its first frame)."""

    def setUp(self):
        self.f = fighter()
        clips = {0: 'a', 1: 'b', 2: 'b', 3: 'c'}                 # the jab and its second hit: one clip
        self.f.anim_ref = lambda ref: types.SimpleNamespace(key=clips[ref.index])
        L = G.Learnt()
        L.extradata[('press', 0x0E)][0x401] += 1
        self.g = bare(self.f, L)

    def value(self, row):
        return self.g.T['cancel_extras'][row['extradata']]['value']

    def test_same_clip_keeps_the_frame(self):
        r = cancel(STAND | 0x10 | 3, move_id=11, flags=0x0E)
        self.assertEqual(self.value(self.g.conv_row(r, Ref(False, 1))), 0x401)     # jab -> its second hit
        self.assertEqual(self.value(self.g.conv_row(r, Ref(False, 0))), 0x1)       # stance -> another clip
        self.assertEqual(self.value(self.g.conv_row(r)), 0x1)                      # a group's row: unknown
        self.assertEqual(self.value(self.g.conv_row(cancel(STAND | 0x10 | 3, move_id=12, flags=0x0E),
                                                   Ref(False, 1))), 0x1)          # jab -> the victim's clip

    def test_timeline_mode_keeps_the_frame(self):
        L = G.Learnt()
        L.extradata[('auto', 0x02)][0x401] += 1
        g = bare(self.f, L)
        value = lambda row: g.T['cancel_extras'][row['extradata']]['value']
        r = cancel(0x10, move_id=12, flags=0x02, win=(10, 24), start=10)        # mode 2 from frame 10: kept
        self.assertEqual(value(g.conv_row(r, Ref(False, 0))), 0x401)
        r = cancel(0x10, move_id=12, flags=0x0C, win=(10, 24), start=10)        # a restarting mode
        self.assertEqual(value(g.conv_row(r, Ref(False, 0))), 0x1)

    def test_list_rows_know_their_move(self):
        rows = self.g.conv_list(Ref(False, 1))
        self.assertEqual(self.value(rows[1]), 0x401)                               # 1|2 -> the second hit
        self.assertTrue(self.g.same_clip(Ref(False, 1), 11))
        self.assertFalse(self.g.same_clip(None, 11))
        self.assertFalse(self.g.same_clip(Ref(False, 1), 5))                      # not in his map


class HalfTurnTest(unittest.TestCase):
    """A row with Tekken 3's half-turn bit gives TTT2's (TURN_ROW) and no other row does, whatever was learnt; a move
    whose END record turns hands its clip off with the half mark (handoff_next)."""

    def setUp(self):
        M = types.SimpleNamespace
        moves = {i: M(transition=10, raw=bytes(64)) for i in range(6)}     # 0 the stance, back to it at the END
        moves[1].transition = 13                                  # a roll ending turned (END bit 7) into 3
        raw = bytearray(64)
        raw[0x12:0x14] = (0x4000).to_bytes(2, 'little')
        moves[2] = M(transition=14, raw=bytes(raw))              # a throw ending a quarter round turned into 4
        moves[5].transition = 15                                  # back into its own clip: no hand-off
        self.lists = {1: [cancel(X.END, 13, flags=moves3.ROW_TURN | 0x0B, win=(0, 0))],
                      2: [cancel(X.END, 14, flags=0x06, win=(24, 255))],
                      3: [cancel(X.END, 10, flags=0x06)], 5: [cancel(X.END, 15, flags=moves3.ROW_TURN | 0x0B)]}
        Clip = collections.namedtuple('Clip', 'key')
        f = M(move=lambda r: moves[r.index], end_row=lambda r: self.lists[r.index][-1],
              target=lambda g: Ref(False, g - 10) if 10 <= g < 16 else None,
              anim_ref=lambda r: Clip('o%03d' % r.index), animations={Clip('o%03d' % i): M(frames=30) for i in moves})
        self.g = object.__new__(G.Graft3)
        self.g.f, self.g.stance, self.g.crouch, self.g.victims = f, Ref(False, 0), Ref(True, 0), {}

    def test_handoff_next(self):
        self.assertEqual(self.g.handoff_next(Ref(False, 1)), ('o003', None, 0, True))
        self.assertEqual(self.g.handoff_next(Ref(False, 2)), ('o004', 24, 0x4000, False))    # it ends on 24
        self.assertIsNone(self.g.handoff_next(Ref(False, 3)))                         # no turn
        self.assertIsNone(self.g.handoff_next(Ref(False, 5)))                         # the same clip
        self.g.victims = {Ref(False, 1): 0}
        self.assertIsNone(self.g.handoff_next(Ref(False, 1)))                         # TTT2's down move follows

    def test_turn_bit_follows_tekken3(self):
        L = G.Learnt()
        L.extradata[('auto', 0x0B)][0x8219] += 3                 # learnt with the bit: a row without one drops it
        L.extradata[('auto', 0x8B)][0x80] += 3                   # learnt without: a turning row gets it
        g = bare(fighter(), L)
        value = lambda flags: g.T['cancel_extras'][g.conv_row(cancel(0x10, flags=flags))['extradata']]['value']
        self.assertEqual(value(0x0B), 0x219)
        self.assertEqual(value(0x8B), 0x8080)
        self.assertEqual(g.stats['cancel extradata: half turn taken off (Tekken 3\'s row has none)'], 1)
        self.assertEqual(g.stats['cancel extradata: half turn set as Tekken 3\'s row has it'], 1)


class VictimHandoffTest(unittest.TestCase):
    """A victim clip (HARA_ROT1 upright, as every converted clip) ending in a TTT2 down move (HARA_ROT1 lying): its
    tail is re-split so that HARA_ROT1 is the next's when the game's pre-blend starts, the drawn body unchanged; a clip
    whose HARA_ROT1 already lies as the next's is left as it is."""

    def setUp(self):
        import numpy as np
        from test_retarget import RT, lying_next, smooth_values, ttt2_bon
        from ttt2char.ttt2 import animation
        self.np, self.RT, self.A = np, RT, animation
        self.sk = RT.ttt2_skeleton(ttt2_bon())
        v = smooth_values(40)
        v[:, 3] = 0.0
        v[:, 2, 2] = 0.0                                # no turn: the facing the next lies in is his
        v[:, 6] = RT.SPINE_PARAMETER
        self.data = RT.encode(v)
        self.v = animation.decode(self.data, '>')['values'].astype(np.float64)
        self.nxt = lying_next(self.sk, self.v)

    def preblend_gap(self, values, nxt):
        """Degrees between MUNE1's / KOSHI's world after the game's pre-blend from the clip's last frame and as the
        next move starts (the larger)."""
        from test_retarget import preblend_end
        return max(float(self.RT.angle(a, b)) for a, b in preblend_end(values, nxt))

    def test_resplit(self):
        np, RT = self.np, self.RT
        out = G.victim_handoff(self.data, self.nxt, self.A.COMPRESSED)
        self.assertIsNotNone(out)
        w = self.A.decode(out, '>')['values'].astype(np.float64)
        self.assertEqual(w.shape, self.v.shape)
        W0, P0 = RT.pose(self.sk, self.v, root_motion=False)
        W1, P1 = RT.pose(self.sk, w, root_motion=False)
        self.assertLess(RT.angle(W1[:, 1:22], W0[:, 1:22]).max(), 0.1)           # the drawn body (degrees)
        self.assertLess(np.abs(P1 - P0).max(), 5.0)                               # (mm)
        self.assertLess(self.preblend_gap(w, self.nxt), 0.5)        # the pre-blend lands on the next's pose
        self.assertGreater(self.preblend_gap(self.v, self.nxt), 10.0)  # (which it did not: the sit-up)

    def test_ends_early(self):
        np, RT = self.np, self.RT
        from test_retarget import lying_next
        nxt = lying_next(self.sk, self.v[:31])                     # his move leaves the clip on frame 30
        out = G.victim_handoff(self.data, nxt, self.A.COMPRESSED, end=30)
        w = self.A.decode(out, '>')['values'].astype(np.float64)
        H = self.A.local_rotation(w[:, 3])
        start = 30 - 1 - RT.PREBLEND
        self.assertLess(float(RT.angle(H[start:31], H[start]).max()), 0.5)       # settled as the pre-blend starts
        self.assertGreater(float(RT.angle(H[start - 5], H[start])), 1.0)        # (and not long before)
        self.assertLess(self.preblend_gap(w[:31], nxt), 10.0)                     # (90 without)
        self.assertGreater(self.preblend_gap(self.v[:31], nxt), 45.0)

    def test_no_resplit(self):
        lying = self.nxt.copy()
        lying[:] = self.v[-1]                                       # the next's frame 0 is his last: nothing to do
        self.assertIsNone(G.victim_handoff(self.data, lying, self.A.COMPRESSED))


class VictimThrowTest(unittest.TestCase):
    """A throw connect clip whose frame-0 root offset sits in channel 1 gets it in channel 0 (TTT2's throw clips' place,
    the drawn body the same every frame)."""

    def setUp(self):
        import numpy as np
        from test_retarget import RT, smooth_values, ttt2_bon
        from ttt2char.ttt2 import animation
        self.np, self.RT, self.A = np, RT, animation
        self.sk = RT.ttt2_skeleton(ttt2_bon())
        v = smooth_values(30)
        v[:, 1, 0], v[:, 1, 2] = 40.0, -1100.0             # the thrower 1.1 m behind the shared origin
        v[:, 6] = RT.SPINE_PARAMETER
        self.data = RT.encode(v)
        self.v = animation.decode(self.data, '>')['values'].astype(np.float64)

    def test_offset_into_channel_0(self):
        np, RT = self.np, self.RT
        out = G.victim_thrower(self.data)
        self.assertIsNotNone(out)
        w = self.A.decode(out, '>')['values'].astype(np.float64)
        np.testing.assert_allclose(w[:, 1, [0, 2]], 0.0, atol=0.5)
        np.testing.assert_allclose(w[:, 1, 1], self.v[:, 1, 1], atol=0.5)
        T0 = self.A.local_rotation(self.v[0, 2][None])[0]
        np.testing.assert_allclose(w[0, 0], self.v[0, 0] + T0 @ np.array([self.v[0, 1, 0], 0, self.v[0, 1, 2]]),
                                   atol=1.0)
        _, P0 = RT.pose(self.sk, self.v)
        _, P1 = RT.pose(self.sk, w)
        self.assertLess(np.abs(P1 - P0).max(), 2.0)                    # the drawn body (mm), turn and all
        self.assertTrue(np.array_equal(w[:, 3:], self.v[:, 3:]))        # rotations untouched

    def test_no_offset(self):
        v = self.v.copy()
        v[:, 1, 0] = v[:, 1, 2] = 0.0
        self.assertIsNone(G.victim_thrower(self.RT.encode(v)))


class VictimTurnTest(unittest.TestCase):
    """A throw connect's victim clip starts with its turn half round (TTT2's victim clips do) and turns back to its
    own after `hold` + `ease` frames; every other channel stays as it was."""

    def setUp(self):
        import numpy as np
        from test_retarget import RT, smooth_values
        from ttt2char.ttt2 import animation
        self.np, self.A, self.RT = np, animation, RT
        v = smooth_values(30)
        v[:, 6] = RT.SPINE_PARAMETER
        self.data = RT.encode(v)
        self.v = animation.decode(self.data, '>')['values'].astype(np.float64)

    def turned(self, data, **kw):
        out = G.victim_turned(data, **kw)
        self.assertIsNotNone(out)
        return self.A.decode(out, '>')['values'].astype(self.np.float64)

    def check(self, w, v, hold, ease):
        np = self.np
        self.assertEqual(w.shape, v.shape)
        T0, T1 = self.A.local_rotation(v[:, 2]), self.A.local_rotation(w[:, 2])
        half = np.diag([-1.0, 1.0, -1.0])
        np.testing.assert_allclose(T1[:hold + 1], half @ T0[:hold + 1], atol=1e-3)      # half round
        np.testing.assert_allclose(T1[hold + ease:], T0[hold + ease:], atol=1e-3)       # its own again
        others = [c for c in range(w.shape[1]) if c != 2]
        np.testing.assert_allclose(w[:, others], v[:, others], atol=1e-3)

    def test_turned_at_the_start(self):
        self.check(self.turned(self.data, hold=8, ease=10), self.v, 8, 10)

    def test_short_clip(self):
        self.check(self.turned(self.data), self.v, 10, 10)                 # 30 frames: a third each

    def test_turned_already(self):
        self.assertIsNone(G.victim_turned(G.victim_turned(self.data, hold=8, ease=10)))


class PushedTest(unittest.TestCase):
    """A hit's reaction row takes Tekken 3's pushbacks: each curve his reaction record names (frames, distance a
    frame, PUSH_STEPS steps) becomes one TTT2 pushback with its steps as extras, at the record's angles (made-up
    curves)."""

    CURVES = {0: (0, 0, (0,) * 8), 10: (20, 30, (300, 200, 100, 50, 0, 0, 0, 0)), 30: (12, -5, (100, -100) + (0,) * 6)}

    def setUp(self):
        rec = dict.fromkeys(X.REACTION_FIELDS, 3)
        rec.update(push0=0x4000, push1=10, push2=0, push3=30, push4=0x8000, guard_push0=10, guard_push1=0)
        exe = program(reactions={7: tuple(rec[k] for k in X.REACTION_FIELDS)}, pushbacks=self.CURVES)
        own = [move(), move(hit_type=moves3.MID, damage=12, active=(10, 10), reaction=7),
               move(hit_type=moves3.MID, damage=12, active=(10, 10))]
        ids = [NONE] * 64
        ids[3], ids[10], ids[11] = 0, 1, 2
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        self.f = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], ids)),
                                moves3.DFile(common), exe, CELL)
        self.g = bare(self.f)
        self.g.T.update(reactions=[reaction_row(0)], pushbacks=[], pushback_extras=[])

    def curve(self, i):
        pb = self.g.T['pushbacks'][i]
        steps = [x['value'] for x in self.g.T['pushback_extras'][pb['extradata']:pb['extradata'] + pb['loops']]]
        return pb['duration'], pb['displacement'], steps

    def test_curves_and_angles(self):
        g = self.g
        rr = g.pushed(Ref(False, 1), 0)
        self.assertNotEqual(rr, 0)
        row = g.T['reactions'][rr]
        hit = row['pb_front']
        self.assertEqual({row[k] for k in ('pb_front', 'pb_back', 'pb_left', 'pb_right', 'pb_downed')}, {hit})
        self.assertEqual(self.curve(hit), (20, 30, [300, 200, 100, 50, 0, 0, 0, 0]))
        self.assertEqual(self.curve(row['pb_front_ch']), (12, 0xFFFB, [100, 0xFF9C, 0, 0, 0, 0, 0, 0]))
        self.assertEqual(self.curve(row['pb_block']), (0, 0, [0] * 8))
        self.assertEqual({row[k] for k in ('dir_front', 'dir_back', 'dir_left', 'dir_right', 'dir_front_ch')},
                         {0x4000})
        self.assertEqual(row['dir_downed'], 0x8000)
        self.assertEqual(len(g.T['pushbacks']), 3)                              # one pushback a curve
        self.assertEqual(g.T['reactions'][0]['pb_front'], None)                 # the donor row is left alone

    def test_once(self):
        g = self.g
        rr = g.pushed(Ref(False, 1), 0)
        self.assertEqual(g.pushed(Ref(False, 1), 0), rr)
        self.assertEqual(g.pushed(Ref(False, 1), rr), rr)                       # already Tekken 3's
        self.assertEqual((len(g.T['reactions']), len(g.T['pushbacks'])), (2, 3))

    def test_no_record(self):
        self.assertEqual(self.g.pushed(Ref(False, 2), 0), 0)
        self.assertEqual(self.g.T['pushbacks'], [])


class HitboxTest(unittest.TestCase):
    """Hit parts -> TTT2 hit locations: matrix slots -> bones, the program's points -> still points, and a part
    hitting from a body bone (POINT_FROM) a line from that bone out to its point (made-up builtin shapes)."""

    def test_locations(self):
        own = [move(), move(hit_type=moves3.MID, active=(6, 9), hit_shape=0x7FF3),
               move(hit_type=moves3.MID, active=(5, 5), hit_shape=0x7FF0),
               move(hit_type=moves3.MID, active=(5, 5), hit_shape=0x7FF1)]
        ids = [NONE] * 64
        ids[3], ids[10], ids[11], ids[12] = 0, 1, 2, 3
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        exe = program(builtins={0: bytes(4), 0x7FF0: bytes([24, 0, 0, 0]), 0x7FF1: bytes([6, 0, 6, 5]),
                                0x7FF3: bytes([27, 0, 0, 0])})
        f = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], ids)), moves3.DFile(common), exe,
                           CELL)
        g = bare(f)
        self.assertEqual(g.hitbox(Ref(False, 1)), bytes([G.POINTS[27], G.POINT_FROM[27], 0, 0]))
        self.assertEqual(g.hitbox(Ref(False, 2)), bytes([G.POINTS[24], 0, 0, 0]))
        self.assertEqual(g.hitbox(Ref(False, 3)), bytes([G.SLOT_BONES[6], 0, G.SLOT_BONES[6], G.SLOT_BONES[5]]))
        self.assertEqual(g.stats['hits from a body bone out to a point (POINT_FROM)'], 1)


class ThrowTemplateTest(unittest.TestCase):
    """The throw template is the donor's plain 1+3 throw (its connects carry the camera), not a tag throw earlier in
    its table; a connect the template gives no damage row deals its own damage at his Tekken 3 damage frame."""

    def setUp(self):
        side = lambda c: [dict(condition=c, param=0), dict(condition=G.TT_END, param=0)]
        reqs = [dict(condition=0, param=0), dict(condition=G.TT_END, param=0)]
        for c in G.THROW_SIDES:
            reqs += side(c)                                      # side c's list at 2 + 2 (c - 3)
        row = lambda d, b, m, req=0: dict(direction=d, button=b, req=req, extradata=None, move_id=m, win_start=0)
        connects = lambda m: [row(0, 0, m, 2 + 2 * (c - 3)) for c in G.THROW_SIDES] + [row(G.LIST_END, 0, 0)]
        cancels = [row(0, G.PLAIN_THROW, 3), row(G.LIST_END, 0, 0)]              # 0: the stance: 1+3 -> 3
        cancels += connects(2)                                                   # 2: the tag throw's
        cancels += connects(4)                                                   # 7: the plain throw's
        cancels += [row(G.LIST_END, 0, 0)]                                       # 12: a connect's
        mv = lambda cancel, hitlevel=0, xp=None: dict(cancel=cancel, hitlevel=hitlevel, extraprops=xp, bitfield=0,
                                                      m_56=0, m_a8=0, distance=0, hit_condition=None)
        moves = [mv(0), mv(2, 0x400512), mv(12, G.THROW_LEVEL), mv(7, 0x400512), mv(12, G.THROW_LEVEL, 0)]
        self.donor = FakeMoveset(['S', 'tag', 'tag_n', 'plain', 'plain_n'], moves, [], [])
        self.donor.tables.update(cancels=cancels, requirements=reqs, group_cancels=[], cancel_extras=[],
                                 extra_move_properties=[dict(frame=1, id=G.THROW_CAMERA, value=1),
                                                        dict(frame=0, id=0, value=0)])
        self.donor.aliases[1] = 0

    def graft(self):
        g = object.__new__(G.Graft3)
        g.d, g.T = self.donor, {}
        g._templates()
        return g

    def test_plain_throw_first(self):
        g = self.graft()
        self.assertEqual(g.throw, 3)
        self.assertEqual(g.sides, {c: 4 for c in G.THROW_SIDES})

    def test_tag_throw_without_a_plain_one(self):
        self.donor.tables['cancels'][0] = dict(self.donor.tables['cancels'][1])  # the stance has no 1+3
        g = self.graft()
        self.assertEqual(g.throw, 1)

    def test_connect_deals_at_his_frame(self):
        g = self.graft()
        ref = Ref(False, 5)
        g.f = types.SimpleNamespace(voices=lambda r: [], sequence_voices=lambda r: [],
                                    props=lambda r: [(69, moves3.DAMAGE_PROP, 35)],
                                    end_row=lambda r: types.SimpleNamespace(win_start=90),
                                    move=lambda r: types.SimpleNamespace(throw_attempt=False))
        g.connects, g.T = {ref: 4}, {'extra_move_properties': []}
        g.stats, g.dropped = collections.Counter(), collections.Counter()
        start = g.props(ref, None)
        self.assertEqual([(x['frame'], x['id'], x['value']) for x in g.T['extra_move_properties'][start:]],
                         [(1, G.THROW_CAMERA, 1), (69, G.DAMAGE_DEAL, 0), (0, 0, 0)])
        g.f.props = lambda r: []                                 # no damage row of his: at his end
        start = g.props(ref, None)
        self.assertEqual(g.T['extra_move_properties'][start + 1]['frame'], 90)


class ThrowVoiceTest(unittest.TestCase):
    """His throw connects say what the Tekken 3 throw sequences they start have him say, at the sequences' frames (his
    shout n as TTT2's shout n, his damage voice n as TTT2's damage voice that plays that clip: numbered from the end
    of his own bank's entries); an entry past his list or past the move's clip is left out; any other move that
    starts a sequence keeps only its own voice."""

    CONNECT, OTHER = Ref(False, 5), Ref(False, 6)
    SEQ = [(13, 0x2002, 0xC008), (26, 0x2006, None), (69, 0x3001, 0xC00A), (117, 0x3000, 0xC009),
           (150, 0x2000, 0xC006)]

    def graft(self):
        g = object.__new__(G.Graft3)
        names, moves = ['S', 'tpl'], [dict(cancel=None, extraprops=None), dict(cancel=None, extraprops=None)]
        g.d = FakeMoveset(names, moves, [], [])
        g.f = types.SimpleNamespace(
            voices=lambda r: [(0x2001, 0xC007)], sequence_voices=lambda r: list(self.SEQ), props=lambda r: [],
            end_row=lambda r: types.SimpleNamespace(win_start=140),
            move=lambda r: types.SimpleNamespace(throw_attempt=False), anim_ref=lambda r: 'clip',
            animations={'clip': types.SimpleNamespace(frames=140)}, exe=None, fid=FID)
        g.connects, g.T = {self.CONNECT: 1}, {'extra_move_properties': []}
        g.stats, g.dropped = collections.Counter(), collections.Counter()
        return g

    def rows(self, g, ref):
        start = g.props(ref, None)
        return [(x['frame'], x['id'], x['value']) for x in g.T['extra_move_properties'][start:]
                if x['id'] == G.VOICE_PROP]

    def test_connect_says_his_sequence(self):
        g = self.graft()
        # his damage voices: entries 0 and 2 of his bank (0xC0..), entry 1 another's: his 0 -> TTT2's 1, his 2 -> 0
        lists = {X.VOICE_TYPES[1]: [0xC009, 0x0001, 0xC00A]}
        orig, G.X.voice_lists = G.X.voice_lists, lambda exe, fid: lists
        try:
            got = self.rows(g, self.CONNECT)
        finally:
            G.X.voice_lists = orig
        D3 = G.MS_DAMAGE_VOICE << 24
        self.assertEqual(got, [(G.LIST_VOICE_FRAME, G.VOICE_PROP, 0x2000001),                    # the move's own shout
                               (13, G.VOICE_PROP, 0x2000002), (117, G.VOICE_PROP, D3 | 1)])
        self.assertEqual(g.dropped['throw sequence voice past his voice list (silent in Tekken 3)'], 2)  # 26, 69
        self.assertEqual(g.dropped['throw sequence voice after the move\'s clip'], 1)                     # 150

    def lists(self):
        lists = {X.VOICE_TYPES[1]: [0xC009, 0x0001, 0xC00A]}
        orig, G.X.voice_lists = G.X.voice_lists, lambda exe, fid: lists
        self.addCleanup(setattr, G.X, 'voice_lists', orig)

    def test_other_moves_say_their_sequence(self):
        """(his f,f+1+2's roar, b+4's shouts ...: Tekken 3 says them through the sequences those moves start)"""
        g = self.graft()
        self.lists()
        self.assertEqual(self.rows(g, self.OTHER), [(G.LIST_VOICE_FRAME, G.VOICE_PROP, 0x2000001),
                                                    (13, G.VOICE_PROP, 0x2000002),
                                                    (117, G.VOICE_PROP, G.MS_DAMAGE_VOICE << 24 | 1)])
        self.assertEqual(g.stats['throw sequence voice rows on his other moves'], 2)

    def test_throw_victims_moves_say_nothing_of_it(self):
        """A move the opponent plays in his throw (its victim move and the moves it goes on to) says nothing of its
        sequence: Tekken 3's sequence speaks for the player playing it, the opponent then."""
        g = self.graft()
        self.lists()
        victim, after, end = Ref(False, 7), Ref(False, 8), Ref(False, 9)
        row = lambda cmd, to: types.SimpleNamespace(record=types.SimpleNamespace(cmd=cmd, move=to))
        g.f.rows = lambda r: {victim: [row(0, 'to after'), row(X.END, 'to end')]}.get(r, [])
        g.f.target = {'to after': after, 'to end': end}.get
        g.victims = {victim: None}
        self.assertEqual(g.victim_side(), {victim, after})          # (not the move after the throw: END)
        for ref in (victim, after):
            self.assertEqual(self.rows(g, ref), [(G.LIST_VOICE_FRAME, G.VOICE_PROP, 0x2000001)])
        self.assertEqual(len(self.rows(g, end)), 3)
        self.assertEqual(g.stats['throw victims\' moves whose throw sequence voices are left out (the opponent '
                                 'plays them)'], 2)

    def test_list_voice_on_frame_1(self):
        """Tekken 3 says a move's listed voice on its frame 1 only (a follow-up it enters later says nothing): a row
        on frame 1, which TTT2 fires for the move entered on frame 1 only; the 3DS look's moveset keeps START."""
        self.lists()
        for look_voice, frame in ((False, 1), (True, G.START)):
            g = self.graft()
            g.look_voice = look_voice
            self.assertEqual(self.rows(g, self.OTHER)[0], (frame, G.VOICE_PROP, 0x2000001))
        self.assertEqual(G.LIST_VOICE_FRAME, 1)

    def test_voice_value(self):
        g = self.graft()
        lists = {X.VOICE_TYPES[1]: [0xC009, 0x0001, 0xC00A]}
        orig, G.X.voice_lists = G.X.voice_lists, lambda exe, fid: lists
        try:
            self.assertEqual(g.voice_value(0x2005), 0x2000005)                       # shout n: TTT2's shout n
            self.assertEqual(g.voice_value(0x3000), G.MS_DAMAGE_VOICE << 24 | 1)
            self.assertEqual(g.voice_value(0x3002), G.MS_DAMAGE_VOICE << 24 | 0)
            self.assertIsNone(g.voice_value(0x3001))                                 # not his own bank's
            self.assertIsNone(g.voice_value(0x4000))                                 # a KO cry: not a move's
        finally:
            G.X.voice_lists = orig


VOICE_RATE = 32000
VOICE_LISTS = {2: [0xC006, 0xC007, 0xC008, 0xC009, 0xC00A, 0xC00E], 3: [0xC002, 0x0001, 0xC003]}


def voice_graft(test, clips=True, look_voice=False):
    """A converter with his voice (six 1.44 s shouts, damage voices of 0.5 and 0.2 s) for one_voice and
    pin_donor_shouts; exe.voice_lists patched for the test (undone by its cleanup)."""
    g = object.__new__(G.Graft3)
    g.f = types.SimpleNamespace(exe=None, fid=FID)
    g.stats = collections.Counter()
    g.look_voice = look_voice
    long = lambda s: np.ones((1, int(s * VOICE_RATE)), np.int16)
    g.voice_clips = types.SimpleNamespace(kinds={
        ('atk', 'm'): [('s%d' % k, VOICE_RATE, long(1.44)) for k in range(6)],
        ('dmg', 'm'): [('d0', VOICE_RATE, long(0.5)), ('d1', VOICE_RATE, long(0.2))]}) if clips else None
    g.voice_cuts = {}
    orig, G.X.voice_lists = G.X.voice_lists, lambda exe, fid: VOICE_LISTS
    test.addCleanup(setattr, G.X, 'voice_lists', orig)
    return g


def said(frame, value):
    return dict(frame=frame, id=G.VOICE_PROP, value=value)


class VoiceRecordTest(unittest.TestCase):
    """A fighter's voices are read by his voice table record (moves3.Fighter.voice_record), which a definition may
    set apart from his moveset id; without one it is his moveset id."""

    def test_default_is_the_moveset_id(self):
        self.assertEqual(fighter().voice_record, FID)
        data, common, exe = sample()
        f = moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL, voice_record=FID + 5)
        self.assertEqual((f.fid, f.voice_record), (FID, FID + 5))

    def test_voices_and_sequences_read_the_record(self):
        data, common, exe = sample()
        f = moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL, voice_record=FID + 5)
        orig, moves3.X.voice_entry = moves3.X.voice_entry, lambda exe_, record, v: (record, v)
        self.addCleanup(setattr, moves3.X, 'voice_entry', orig)
        f.sounds = lambda ref: [0x2001, 0x7044]
        self.assertEqual(f.voices(Ref(False, 0)), [(0x2001, (FID + 5, 0x2001))])
        f.sounds = lambda ref: [moves3.THROW_SEQUENCE << 12 | 3]
        f.throw_sequence = lambda n: [(8, moves3.SEQ_OWN, 0x2003), (9, moves3.SEQ_SOUND, 0x2004)]
        self.assertEqual(f.sequence_voices(Ref(False, 0)), [(8, 0x2003, (FID + 5, 0x2003))])

    def test_graft_lists_by_the_record(self):
        g = object.__new__(G.Graft3)
        orig, G.X.voice_lists = G.X.voice_lists, lambda exe, record: {'record': record}
        self.addCleanup(setattr, G.X, 'voice_lists', orig)
        g.f = types.SimpleNamespace(exe=None, fid=FID, voice_record=FID + 5)
        self.assertEqual(g.voice_lists(), {'record': FID + 5})
        g.f = types.SimpleNamespace(exe=None, fid=FID)                # (a fighter without one: his moveset id)
        self.assertEqual(g.voice_lists(), {'record': FID})


class OneVoiceTest(unittest.TestCase):
    """Tekken 3's one voice channel: a voice of his move the next one starts before its clip ends says a copy of the
    clip cut where the next starts (shout shouts_listed + i, one per cut), one the next starts on the same frame says
    nothing; the Tekken 3 look only (voice_clips set, no look_voice)."""

    def test_b4_shout_cut_where_the_next_starts(self):
        """(b+4: shout 1 on frame 8, shout 3 on 26: Tekken 3 stops shout 1 after 18 frames, before its buzz)"""
        g = voice_graft(self)
        out = g.one_voice([said(8, 0x2000001), said(26, 0x2000003)])
        self.assertEqual([(r['frame'], r['value']) for r in out], [(8, 0x2000006), (26, 0x2000003)])
        self.assertEqual(g.voice_cuts, {(2, 1, 18): 0})
        self.assertEqual(list(g._cut_rows.values()), [out[0]])

    def test_same_cut_shared_others_numbered_on(self):
        g = voice_graft(self)
        g.one_voice([said(8, 0x2000001), said(26, 0x2000003)])
        out = g.one_voice([said(1, 0x2000001), said(19, 0x2000005), said(30, 0x2000000)])
        self.assertEqual([r['value'] for r in out], [0x2000006, 0x2000007, 0x2000000])
        self.assertEqual(g.voice_cuts, {(2, 1, 18): 0, (2, 5, 11): 1})

    def test_unchanged_when_the_clip_ends_first(self):
        g = voice_graft(self)
        rows = [said(1, 0x2000001), said(1 + 87, 0x2000003)]        # (1.44 s: 86.4 frames)
        self.assertEqual(g.one_voice([dict(r) for r in rows]), rows)
        self.assertEqual(g.voice_cuts, {})

    def test_same_frame_the_later_alone(self):
        g = voice_graft(self)
        out = g.one_voice([said(5, 0x2000001), said(5, 0x2000003)])
        self.assertEqual([(r['frame'], r['value']) for r in out], [(5, 0x2000003)])
        self.assertEqual(g.voice_cuts, {})

    def test_damage_voice_cut(self):
        """(his damage voice j plays the (own - 1 - j)-th of his own bank's damage entries, voice_value)"""
        g = voice_graft(self)
        D3 = G.MS_DAMAGE_VOICE << 24
        out = g.one_voice([said(117, D3 | 1), said(127, 0x2000002)])
        self.assertEqual(out[0]['value'], 0x2000006)
        self.assertEqual(g.voice_cuts, {(3, 0, 10): 0})                 # TTT2's 1 of 2: his entry 0
        self.assertEqual(g.clip_of(D3 | 0), (3, 1))
        self.assertIsNone(g.clip_of(D3 | 2))
        self.assertIsNone(g.clip_of(0x4000000))

    def test_rows_as_entered_and_others_stay(self):
        g = voice_graft(self)
        rows = [said(G.START, 0x2000001), dict(frame=3, id=0x8145, value=1), said(10, 0x2000002)]
        self.assertEqual(g.one_voice([dict(r) for r in rows]), rows)

    def test_none_in_the_3ds_look_or_without_clips(self):
        for g in (voice_graft(self, look_voice=True), voice_graft(self, clips=False)):
            rows = [said(8, 0x2000001), said(26, 0x2000003)]
            self.assertEqual(g.one_voice([dict(r) for r in rows]), rows)
            self.assertEqual(g.voice_cuts, {})


class PinDonorShoutsTest(unittest.TestCase):
    """With cut copies after his shouts, the donor's shout rows of n >= his list say n mod the list (as TTT2 played
    them with his 6 shouts), one_voice's own rows keep theirs; nothing changes without cut copies."""

    def test_pins_donor_rows_only(self):
        g = voice_graft(self)
        ours = g.one_voice([said(8, 0x2000001), said(26, 0x2000003)])[0]
        donor = [said(20, 0x200000D), said(1, 0x2000007), said(1, 0x20003E7), said(1, 0x3000009),
                 said(1, 0x2000004), dict(frame=1, id=0x82FB, value=0x200000D)]
        g.T = {'extra_move_properties': donor[:2] + [ours] + donor[2:]}
        self.assertEqual(g.pin_donor_shouts(), 2)
        self.assertEqual([r['value'] for r in g.T['extra_move_properties']],
                         [0x2000001, 0x2000001, 0x2000006, 0x20003E7, 0x3000009, 0x2000004, 0x200000D])

    def test_nothing_without_cut_copies(self):
        g = voice_graft(self)
        g.T = {'extra_move_properties': [said(20, 0x200000D)]}
        self.assertEqual(g.pin_donor_shouts(), 0)
        self.assertEqual(g.T['extra_move_properties'][0]['value'], 0x200000D)

    def test_copied_cut_row_is_an_error(self):
        g = voice_graft(self)
        ours = g.one_voice([said(8, 0x2000001), said(26, 0x2000003)])[0]
        g.T = {'extra_move_properties': [dict(ours)]}
        with self.assertRaises(ValueError):
            g.pin_donor_shouts()


class CutTest(unittest.TestCase):
    """voice3.Cut: his voice with cut copies after his shouts (shout shouts_listed + i: the i-th cut), each the clip's
    first frames' samples faded out at the end; the shouts padded to shouts_listed first."""

    def base(self, shouts=6):
        from ttt2char.tekken3 import voice3
        clip = lambda name, n: (name, voice3.OUT_RATE, (np.arange(n, dtype=np.int64) % 2000 + 1000)
                                .astype(np.int16)[None, :])
        return types.SimpleNamespace(kinds={('atk', 'm'): [clip('s%d' % k, 46080) for k in range(shouts)],
                                            ('dmg', 'm'): [clip('d0', 16000)]}, shouts_listed=6, native={})

    def test_cut_copies_after_the_shouts(self):
        from ttt2char.tekken3 import voice3
        base = self.base()
        c = voice3.Cut(base, [(2, 1, 18), (3, 0, 8)], 'gon')
        kiai = c.kiai()
        self.assertEqual(len(kiai), 8)
        self.assertEqual(kiai[:6], base.kinds[('atk', 'm')])
        name, rate, a = kiai[6]
        self.assertEqual((name, rate, a.shape), ('s1_cut0', voice3.OUT_RATE, (1, round(18 * voice3.OUT_RATE / 60))))
        np.testing.assert_array_equal(a[:, :1000], base.kinds[('atk', 'm')][1][2][:, :1000])
        self.assertEqual(int(a[0, -1]), 0)                               # (faded out: no click)
        self.assertEqual(kiai[7][0], 'd0_cut1')
        self.assertEqual(kiai[7][2].shape[1], round(8 * voice3.OUT_RATE / 60))
        self.assertEqual(len(base.kinds[('atk', 'm')]), 6)                # (the base keeps its own)
        self.assertEqual(len(c.clips), 9)

    def test_padded_to_the_list(self):
        from ttt2char.tekken3 import voice3
        c = voice3.Cut(self.base(shouts=4), [(2, 1, 16)], 'gon')
        self.assertEqual([k[0] for k in c.kiai()[4:]], ['gon_none_4', 'gon_none_5', 's1_cut0'])

    def test_bad_cut(self):
        from ttt2char.tekken3 import voice3
        for cut in ((2, 6, 16), (3, 1, 8), (2, 0, 0), (4, 0, 8)):
            with self.assertRaises(ValueError):
                voice3.Cut(self.base(), [cut], 'gon')


class LookVoiceTest(unittest.TestCase):
    """The 3DS look's own shouts (the definition's LOOK_3DS voice 'moves') on the moves it names, in the 3DS look's
    moveset only (look_voice): shout (his Tekken 3 shouts' count + k) at the frame given (1: as the move starts,
    'hit': its first active frame). The Tekken 3 look's has none: TTT2 says shout n modulo the list's count."""

    def graft(self, moves, look_voice=True):
        g = object.__new__(G.Graft3)
        g.look_voice = look_voice
        g.defn = types.SimpleNamespace(LOOK_3DS={'voice': {'moves': moves}})
        g.f = types.SimpleNamespace(exe=None, fid=FID, move=lambda r: types.SimpleNamespace(first_active=r.index * 10))
        g.stats = collections.Counter()
        lists = {X.VOICE_TYPES[0]: [0xC001, 0x0002, 0xC003, 0xC004]}     # his shouts: 3 of his own bank's
        orig, G.X.voice_lists = G.X.voice_lists, lambda exe, fid: lists
        self.addCleanup(setattr, G.X, 'voice_lists', orig)
        return g

    def test_rows(self):
        g = self.graft({'m4': [(1, 'b' * 16), ('hit', 'a' * 16)], 'c2': [(30, 'a' * 16)], 'm0': [('hit', 'b' * 16)]})
        S = G.VOICE_TYPES[2] << 24
        self.assertEqual([(r['frame'], r['id'], r['value']) for r in g.look_voice_rows(Ref(False, 4))],
                         [(G.START, G.VOICE_PROP, S | 3), (40, G.VOICE_PROP, S | 4)])
        self.assertEqual([(r['frame'], r['value']) for r in g.look_voice_rows(Ref(True, 2))], [(30, S | 4)])
        self.assertEqual([r['frame'] for r in g.look_voice_rows(Ref(False, 0))], [G.START])   # no hit: its start
        self.assertEqual(g.look_voice_rows(Ref(False, 5)), [])
        self.assertEqual(g.stats['voice rows of the 3DS look\'s own shouts (its moveset only)'], 4)

    def test_none_in_the_tekken3_look(self):
        moves = {'m4': [(1, 'b' * 16), ('hit', 'a' * 16)], 'c2': [(30, 'a' * 16)]}
        g = self.graft(moves, look_voice=False)
        self.assertEqual(g.look_voice_rows(Ref(False, 4)), [])
        self.assertEqual(g.look_voice_rows(Ref(True, 2)), [])
        self.assertEqual(sum(g.stats.values()), 0)
        g = self.graft(moves)
        del g.look_voice                                            # (a converter made before: Tekken 3's look)
        self.assertEqual(g.look_voice_rows(Ref(False, 4)), [])

    def test_bad_entries(self):
        with self.assertRaises(ValueError):
            self.graft({'x4': [(1, 'a' * 16)]}).look_voice_rows(Ref(False, 4))
        with self.assertRaises(ValueError):
            self.graft({'m4': [(0, 'a' * 16)]}).look_voice_rows(Ref(False, 4))
        with self.assertRaises(ValueError):
            self.graft({'m4': [('later', 'a' * 16)]}).look_voice_rows(Ref(False, 4))

    def test_none_without_a_table(self):
        g = self.graft({})
        g.defn = None
        self.assertEqual(g.look_voice_rows(Ref(False, 4)), [])


class RandomShoutTest(unittest.TestCase):
    """TTT2 gives an attack whose voice clip list says no shout a random shout of the fighter's list; Tekken 3 never
    does. In the Tekken 3 look every move of his carries one shared list with TTT2's mark of saying nothing (shout
    999); the 3DS look's moveset keeps TTT2's random shouts (its own voice fills those slots)."""

    def graft(self, look_voice):
        g = object.__new__(G.Graft3)
        g.T = {'voiceclips': [{'value': 0x02000001}, {'value': G.VOICECLIP_END}]}        # (the donor's lists)
        g.stats = collections.Counter()
        if look_voice is not None:
            g.look_voice = look_voice
        return g

    def test_tekken3_look(self):
        for look_voice in (False, None):                    # (None: a converter made before the attribute)
            g = self.graft(look_voice)
            k = g.no_random_shout()
            self.assertEqual(k, 2)
            self.assertEqual(g.no_random_shout(), k)        # one list for all his moves
            self.assertEqual([v['value'] for v in g.T['voiceclips'][k:]], [0x020003E7, 0xFFFFFFFF])
            self.assertEqual(len(g.T['voiceclips']), 4)
            self.assertEqual(sum(g.stats.values()), 2)

    def test_mark_is_ttt2s_silent_shout(self):
        self.assertEqual(G.MS.SILENT_SHOUT, 2 << 24 | 999)

    def test_none_in_the_3ds_look(self):
        g = self.graft(True)
        self.assertIsNone(g.no_random_shout())
        self.assertEqual(len(g.T['voiceclips']), 2)
        self.assertEqual(sum(g.stats.values()), 0)


class BoundTest(unittest.TestCase):
    """The definition's bounds: the named moves get the donor's bound hit condition (its 467 requirement list, its
    most used bound reaction) before their own, which stays for every other hit; a name he has not, or a move that
    hits nothing, is an error."""

    def graft(self, bounds):
        g = object.__new__(G.Graft3)
        T = {'requirements': [dict(condition=0, param=0), dict(condition=G.TT_END, param=0),
                              dict(condition=467, param=0), dict(condition=G.TT_END, param=0),
                              dict(condition=466, param=0), dict(condition=G.TT_END, param=0),
                              dict(condition=G.TT_END, param=0)],
             'hit_conditions': [dict(req=2, damage=20, reactions=7), dict(req=4, damage=20, reactions=8),
                                dict(req=6, damage=20, reactions=9),               # 0-2: the donor's bound move
                                dict(req=6, damage=14, reactions=3)],              # 3: his move's (always)
             'moves': [dict(hit_condition=0), dict(hit_condition=3), dict(hit_condition=None)]}
        g.d = FakeMoveset(['B', 'his', 'still'], T['moves'][:1], [], T['hit_conditions'][:3])
        g.d.tables['requirements'] = T['requirements']
        g.T = T
        g.defn = types.SimpleNamespace(MOVESET={'bounds': bounds})
        g.kn = {'Go_m001': Ref(False, 1), 'Go_m002': Ref(False, 2)}
        g.newidx = {Ref(False, 1): 1, Ref(False, 2): 2}
        g.stats = collections.Counter()
        return g

    def test_bound_added_before_his_hit(self):
        from ttt2char.convert import tagsystem
        g = self.graft({'Go_m001': True})
        g.bounds()
        hits = tagsystem.hits(g.T, g.T['moves'][1]['hit_condition'])
        self.assertEqual([(tagsystem.reqs(g.T, h['req']), h['damage'], h['reactions']) for h in hits],
                         [([(467, 0)], 14, 7), ([], 14, 3)])
        self.assertEqual(g.T['moves'][0]['hit_condition'], 0)                          # the donor's untouched
        self.assertEqual(g.stats['explicit bound enabled'], 1)

    def test_errors_and_nothing_named(self):
        with self.assertRaises(ValueError):
            self.graft({'Go_m009': True}).bounds()                                     # not his
        with self.assertRaises(ValueError):
            self.graft({'Go_m002': True}).bounds()                                     # hits nothing
        g = self.graft({})
        g.bounds()
        self.assertEqual(g.T['moves'][1]['hit_condition'], 3)


class AnsweredTest(unittest.TestCase):
    def test_answered(self):
        g = bare(fighter())

        def row(direction, button=0, move_id=0):
            return dict(direction=direction, button=button, req=0, extradata=0, win_start=1, win_end=G.OPEN,
                        start_frame=1, move_id=move_id, option=0)
        g.T['group_cancels'] = [row(0x100), row(G.GROUP_END)]
        cl = [row(0x8, G.PRESS | 1), row(0x200), row(G.GROUP, 0, 0), row(G.DASH_FORWARD), row(G.LIST_END)]
        answered = g.answered_by(cl)
        self.assertTrue(answered(row(0x8, G.PRESS | 1)))
        self.assertFalse(answered(row(0x10, G.PRESS | 1)))
        self.assertFalse(answered(row(0, G.PRESS | 1)))           # any direction: he answers d/f only
        self.assertTrue(answered(row(0x200)))                       # his u/f direction row
        self.assertTrue(answered(row(0x100)))                       # his group's u
        self.assertFalse(answered(row(0x80)))
        self.assertTrue(answered(row(G.DASH_FORWARD)))
        self.assertFalse(answered(row(G.DASH_BACK)))
        self.assertFalse(answered(row(0)))                          # an automatic row (the tag system's)


class LearntTest(unittest.TestCase):
    def test_hitlevel(self):
        L = G.Learnt()
        L.hitlevels[moves3.HIGH].update({0x512: 3, 0x217: 1})
        L.flags.update({True: 2})
        x = moves3.Move(move(hit_type=moves3.HIGH), 0, 0)
        x.hit_flags = 0x40
        self.assertEqual(L.hitlevel(x), 0x400512)
        y = moves3.Move(move(hit_type=moves3.LOW), 0, 0)
        self.assertEqual(L.hitlevel(y), moves3.LOW)                  # nothing learnt: the same value
        L.flags.update({False: 5})
        self.assertEqual(L.hitlevel(x), 0x512)                       # flags disagree in most pairs: left out

    def test_vuln_and_extra(self):
        L = G.Learnt()
        self.assertEqual(L.vuln(0x842), 0x842)
        L.vulns[0x6042].update({0xC842: 2})
        self.assertEqual(L.vuln(0x6042), 0xC842)
        L.extradata[('press', 6)].update({386: 3})
        L.extradata[('press', 7)].update({150: 1})
        self.assertEqual(L.extra('press', 7), 150)
        self.assertEqual(L.extra('press', 9), 386)                   # the kind's
        self.assertIsNone(L.extra('auto', 6))
        L.extradata[('auto', 6)].update({0x1ADC: 5, 0x401: 1})
        self.assertEqual(L.extra('auto', 6), 0x1ADC)
        self.assertEqual(L.extra('auto', 6, lambda v: v & G.CAPTURE_BITS == 0x1ADC), 0x401)
        self.assertEqual(L.extra('auto', 9, lambda v: v == 0x1ADC), 0x401)         # the kind's, skipped too

    def test_reaction_keys(self):
        L = G.Learnt()
        rec = tuple(range(21))
        L.reactions[('standing', 0)]['default']['x'] += 1
        self.assertEqual(L.reaction_votes(rec, moves3.MID, 12)[0], 'standing')
        L.reactions[('record', rec[:G.REACTION_KEYS])]['default']['y'] += 1
        self.assertEqual(L.reaction_votes(rec, moves3.MID, 12)[0], 'record')
        self.assertEqual(L.reaction_votes((99,) * 21, moves3.LOW, 12), (None, None))


class FakeMoveset:
    """A made-up TTT2 moveset with what moveset3's reaction choice reads."""
    game = 'ttt2'

    def __init__(self, names, moves, reactions, hit_conditions):
        self.names, self.aliases = names, [0] * 56
        self.tables = {'moves': moves, 'reactions': reactions, 'hit_conditions': hit_conditions,
                       'requirements': [dict(condition=G.TT_END, param=0)]}

    def iter_list(self, table, i, last):
        t = self.tables[table]
        while i < len(t):
            yield i, t[i]
            if last(t[i]):
                break
            i += 1

    def move_name(self, i):
        return self.names[i]

    def resolve_alias(self, mid):
        return self.aliases[mid - 0x8000] if mid >= 0x8000 else mid


class ReactionTest(unittest.TestCase):
    def setUp(self):
        fields = G.REACTION_MOVE_FIELDS
        react = [{f: 0 for f in fields}, {f: 1 for f in fields}]                 # plays move A / move B
        still = dict(transition=G.STANDING, airborne_start=0, airborne_end=0)
        moves = [dict(still, hitlevel=0, hit_condition=None)] * 2 + [
            dict(still, hitlevel=0x217, hit_condition=0), dict(still, hitlevel=0x217, hit_condition=0),
            dict(still, hitlevel=0x217, hit_condition=1)]
        self.donor = FakeMoveset(['A', 'B', 'x', 'y', 'z'], moves, react,
                                 [dict(req=0, damage=10, reactions=0), dict(req=0, damage=10, reactions=1)])
        own = [move(), move(hit_type=moves3.MID, damage=12, active=(10, 10), reaction=7)]
        ids = [NONE] * 64
        ids[3], ids[10] = 0, 1
        data = dfile(FID, own, [record(X.END, move=3)], ids)
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        exe = program(reactions={7: tuple([10] * 21)})
        self.f = moves3.Fighter(moves3.DFile(data), moves3.DFile(common), exe, CELL)

    def pick(self, learnt):
        g = bare(self.f, learnt)
        g.d = self.donor
        return g.reaction(Ref(False, 1), 0x217)

    def test_most_used_without_votes(self):
        self.assertEqual(self.pick(G.Learnt()), 0)

    def test_votes_pick_the_row(self):
        L = G.Learnt()
        for f in ('default', 'ch', 'block'):
            L.reactions[('record', (10,) * G.REACTION_KEYS)][f]['B'] += 3
        self.assertEqual(self.pick(L), 1)

    def test_class_fallback(self):
        L = G.Learnt()
        L.reactions[('class', moves3.MID, 1)]['default']['B'] += 1
        self.assertEqual(self.pick(L), 1)



def reaction_row(move_id):
    """A TTT2 reaction row playing move_id in every field (no pushbacks)."""
    row = {}
    for name, _, _, link in G.LAYOUT['reactions'][1]:
        row[name] = None if link == 'pushbacks' else move_id if link == 'move' else 0
    return row


class KindTest(unittest.TestCase):
    """What a reaction does to the victim, in both games (made-up moves)."""

    def setUp(self):
        # TTT2: 0 the stance, 1 a hit that stands up, 2 a launch (47 frames up, then on the floor), 3 a crouching hit
        still = dict(airborne_start=0, airborne_end=0)
        moves = [dict(still, transition=G.STANDING), dict(still, transition=G.STANDING),
                 dict(transition=2, airborne_start=1, airborne_end=48), dict(still, transition=G.CROUCHING),
                 dict(still, transition=G.CROUCHING)]
        self.m = FakeMoveset(['S', 'H', 'L', 'C', 'K'], moves, [], [])
        self.m.aliases[1], self.m.aliases[2] = 0, 4
        # Tekken 3: own 0 the stance (gid 3), 1 a stagger back to it (gid 10), 2 a launch (gid 11: 47 up, gid 12 on
        # the floor for good), 3 the floor (gid 12); the victim's map leaves gid 11 out (the attacker's plays it)
        own = [move(), move(transition=3), move(air=(1, 48, 0), transition=12), move(transition=12)]
        ids = [NONE] * 64
        ids[3], ids[10], ids[11], ids[12] = 0, 1, 2, 3
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        exe = program()
        self.attacker = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], ids)),
                                       moves3.DFile(common), exe, CELL)
        vids = list(ids)
        vids[11] = NONE
        self.victim = moves3.Fighter(moves3.DFile(dfile(0, own, [record(X.END, move=3)], vids)),
                                     moves3.DFile(common), exe, CELL)

    def test_ttt2_kinds(self):
        self.assertEqual(G.ttt2_reaction_kind(self.m, 0), (G.NONE_END, 0))
        self.assertEqual(G.ttt2_reaction_kind(self.m, 1), (G.STAND, 0))
        self.assertEqual(G.ttt2_reaction_kind(self.m, 2), (G.DOWN, 47))
        self.assertEqual(G.ttt2_reaction_kind(self.m, 3), (G.CROUCH_END, 0))
        self.assertIsNone(G.ttt2_reaction_kind(self.m, 9))

    def test_tekken3_kinds(self):
        self.assertEqual(G.t3_reaction_kind(self.victim, self.attacker, 10), (G.STAND, 0))
        self.assertEqual(G.t3_reaction_kind(self.victim, self.attacker, 11), (G.DOWN, 47))   # the attacker's
        self.assertEqual(G.t3_reaction_kind(self.victim, self.attacker, 12), (G.DOWN, 0))
        self.assertIsNone(G.t3_reaction_kind(self.victim, self.attacker, 20))

    def test_cost(self):
        self.assertEqual(G.kind_cost((G.STAND, 0), (G.STAND, 0)), 0)
        self.assertEqual(G.kind_cost((G.STAND, 0), (G.DOWN, 0)), 1)
        self.assertEqual(G.kind_cost((G.DOWN, 60), (G.DOWN, 52)), 0.5)   # both launch: 8 frames
        self.assertEqual(G.kind_cost((G.DOWN, 47), (G.DOWN, 46)), 1 / 16 + 1)  # one launches, the other not
        self.assertEqual(G.kind_cost(None, (G.STAND, 0)), 0.5)
        record = (11,) * 21
        kinds = G.record_kinds(self.victim, self.attacker, record)
        self.assertEqual([f for f, _, _ in kinds][:3], ['default', 'ch', 'crouch'])
        self.assertEqual(G.row_cost(kinds, self.m, reaction_row(2)), 0)
        self.assertGreater(G.row_cost(kinds, self.m, reaction_row(1)), G.row_cost(kinds, self.m, reaction_row(2)))


class PoolTest(unittest.TestCase):
    """A launcher's record when the donor has no launching row: another TTT2 fighter's row, its moves the donor's."""

    def setUp(self):
        still = dict(airborne_start=0, airborne_end=0)
        moves = [dict(still, transition=G.STANDING, hitlevel=0, hit_condition=None),
                 dict(still, transition=G.STANDING, hitlevel=0, hit_condition=None),
                 dict(transition=2, airborne_start=1, airborne_end=48, hitlevel=0, hit_condition=None),
                 dict(still, transition=G.STANDING, hitlevel=0x217, hit_condition=0)]
        hc = [dict(req=0, damage=10, reactions=0)]
        self.donor = FakeMoveset(['S', 'H', 'L', 'x'], moves, [reaction_row(1)], hc)       # its attack: a stagger
        self.other = FakeMoveset(['S', 'H', 'L', 'y'], moves, [reaction_row(2)], hc)       # its attack: a launch
        for m in (self.donor, self.other):
            m.aliases[1] = m.aliases[2] = 0
        own = [move(), move(hit_type=moves3.MID, damage=12, active=(10, 10), reaction=7),
               move(air=(1, 48, 0), transition=12), move(transition=12)]
        ids = [NONE] * 64
        ids[3], ids[20], ids[11], ids[12] = 0, 1, 2, 3
        common = dfile(0, [move()], [record(X.END, move=3)], [NONE] * 64)
        exe = program(reactions={7: (11,) * 21})
        self.f = moves3.Fighter(moves3.DFile(dfile(FID, own, [record(X.END, move=3)], ids)),
                                moves3.DFile(common), exe, CELL)

    def graft(self, pool):
        g = bare(self.f)
        g.d, g.pool, g.dn_first = self.donor, pool, {'S': 0, 'H': 1, 'L': 2, 'x': 3}
        g.T.update(reactions=[], pushbacks=[], pushback_extras=[])
        return g

    def test_donor_row_without_a_pool(self):
        g = self.graft([])
        self.assertEqual(g.reaction(Ref(False, 1), 0x217), 0)
        self.assertGreater(g.reaction_choice[Ref(False, 1)][2], 0)

    def test_borrowed_launch(self):
        g = self.graft([self.other])
        rr = g.reaction(Ref(False, 1), 0x217)
        row = g.T['reactions'][rr]
        self.assertEqual(row['default'], 2)                     # the donor's own move of that name
        self.assertEqual(row['wallslump'], 2)
        self.assertEqual(g.reaction_choice[Ref(False, 1)][2], 0)
        self.assertEqual(g.reaction(Ref(False, 1), 0x217), rr)  # one copy
        self.assertEqual(len(g.T['reactions']), 1)

    def test_pool_rows_need_the_donors_moves(self):
        self.other.names[2] = 'Z'                                # a move the donor does not have
        g = self.graft([self.other])
        self.assertEqual(g.reaction(Ref(False, 1), 0x217), 0)


class PoseTest(unittest.TestCase):
    def test_pose_kinds(self):
        kind = G.Graft3.POSE_KIND
        self.assertEqual([kind.match(n).group(1) for n in ('zz_srm', 'xx_sls', 'ab_slm_02', 'zz_wnm_1', 'qq_wes_1')],
                         ['s', 's', 's', 'w', 'w'])
        for n in ('ZZ_sIDLE9', 'zz_sm_contQ2', 'ab_s00', 'ab_w03', 'Zz_IDLE'):
            self.assertIsNone(kind.match(n), n)

    def test_voice_types(self):
        self.assertEqual(G.VOICE_TYPES, {2: 2})                  # shouts; damage voices are numbered from the end

    def test_pose_parts_show_his_face_in_place_of_the_donors(self):
        from ttt2char.tekken3 import face3
        g = object.__new__(G.Graft3)
        g.stats = collections.Counter()
        row = lambda f, i, v: dict(frame=f, id=i, value=v)      # noqa: E731
        g.T = {'moves': [dict(extraprops=0), dict(extraprops=0)],
               'extra_move_properties': [row(G.START, face3.ANIMATION_PROP, 0x4007), row(3, 0x1234, 9),
                                         row(5, face3.EXPRESSION_PROP, 0x500), row(40, 0x1235, 1), row(0, 0, 0)]}
        g.T['extra_move_properties'][2:2] = [row(30, G.VOICE_PROP, 0x2000004)]
        made = [(30, face3.ANIMATION_PROP, 0x4021)]
        seen = []
        g.face = types.SimpleNamespace(pose_rows=lambda ref, frames, hold=False, voices=(): seen.append(voices) or made)
        g.pose_face(0, Ref(False, 1), 50)
        xp = g.T['extra_move_properties']
        k = g.T['moves'][0]['extraprops']
        self.assertEqual(seen, [[30]])                           # (the part's voice frames)
        self.assertEqual(xp[k:], [row(3, 0x1234, 9), row(30, G.VOICE_PROP, 0x2000004),
                                  row(30, face3.ANIMATION_PROP, 0x4021), row(40, 0x1235, 1), row(0, 0, 0)])
        # (the donor's face rows gone, his in frame order: after the voice row of its frame)
        made[:] = []                                             # his face neutral: the part keeps its own rows
        g.pose_face(1, Ref(False, 1), 50, hold=True)
        self.assertEqual(g.T['moves'][1]['extraprops'], 0)


if __name__ == '__main__':
    unittest.main()
