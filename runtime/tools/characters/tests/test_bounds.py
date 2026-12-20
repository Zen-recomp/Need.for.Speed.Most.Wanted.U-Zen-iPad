"""Unit tests of the definition's bounds (MOVESET['bounds']: convert/move_overrides.py) on a converted Tekken 8 shape,
and of the command list's bound marks (move_overrides.command_bounds), on made-up tables (no game files needed).

    python3 -m pytest -q tools/characters/tests/test_bounds.py
"""
import collections
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from test_tagsystem import Tables  # noqa: E402
from ttt2char.convert import idmaps as M, move_overrides, tagsystem as TS  # noqa: E402


class Base(unittest.TestCase):
    """A converter's tables (the donor's bound shape, a stance) and the parts move_overrides reads."""

    def setUp(self):
        T = Tables()
        self.T = T
        self.bound, self.after, self.air, self.ground = (T.reaction(n) for n in (10, 11, 12, 13))
        self.r467, self.r466, self.never = T.req((467, 0)), T.req((466, 0)), T.req()
        self.stance = T.move('Zbr_sKAM00_')
        T.aliases[1] = self.stance
        self.c = types.SimpleNamespace(T=T.t, aliases=T.aliases, game='t8', stats=collections.Counter(),
                                       bound_req=self.r467, bound_reaction=self.bound,
                                       after_bound_reaction=self.after, map_req=lambda i: None, kn={}, newidx={},
                                       defn=types.SimpleNamespace(MOVESET={'bounds': {}}))

    def move(self, name, *hits, **fields):
        i = self.T.move(name, hit_condition=self.T.hits(*hits) if hits else None, **fields)
        self.c.kn[name] = 1000 + i                      # (her Tekken 8 index -> the converted one)
        self.c.newidx[1000 + i] = i
        return i

    def hits(self, i):
        return [(h['req'], h['damage'], h['reactions'])
                for h in TS.hits(self.c.T, self.c.T['moves'][i]['hit_condition'])]


class Bounds(Base):
    def test_made_a_bound(self):
        """Tekken 8's d+2 shape [air][default] -> TTT2's [467 -> bound][466 -> air][default], the air entry's damage."""
        i = self.move('Zbr_2RP', (self.r466, 17, self.air), (self.never, 18, self.ground))
        self.c.defn.MOVESET['bounds'] = {'Zbr_2RP': True}
        move_overrides.apply(self.c)
        self.assertEqual(self.hits(i), [(self.r467, 17, self.bound), (self.r466, 17, self.air),
                                        (self.never, 18, self.ground)])
        self.assertEqual(self.c.stats['explicit bound enabled'], 1)

    def test_one_bound_entry(self):
        """A move with a bound entry already keeps one."""
        i = self.move('Zbr_4RK', (self.r467, 20, self.bound), (self.r466, 20, self.air), (self.never, 20, self.ground))
        self.c.defn.MOVESET['bounds'] = {'Zbr_4RK': True}
        move_overrides.apply(self.c)
        self.assertEqual([h[0] for h in self.hits(i)], [self.r467, self.r466, self.never])

    def test_bound_removed(self):
        """False: no 467 entry; an air entry with the bound reaction plays the donor's air hit after a bound."""
        i = self.move('Zbr_9RK', (self.r467, 13, self.bound), (self.r466, 13, self.T.reaction(10)),
                      (self.never, 13, self.ground))
        self.c.defn.MOVESET['bounds'] = {'Zbr_9RK': False}
        move_overrides.apply(self.c)
        self.assertEqual(self.hits(i), [(self.r466, 13, self.after), (self.never, 13, self.ground)])


class CommandBounds(Base):
    """The presses of a command walked through the converted moveset from standing."""

    def setUp(self):
        super().setUp()
        T = self.T
        heat = T.req((1028, 1))
        self.d2 = self.move('Zbr_2RP')
        self.f4 = self.move('Zbr_6RK')
        self.f4_heat = self.move('Zbr_6RK_EX')
        self.jab = self.move('Zbr_lp00')
        self.jab2 = self.move('Zbr_LPLP')
        group = TS.write(T.t, 'group_cancels', [
            dict(direction=0x4, button=0x40000002, req=self.always(), extradata=0, win_start=1, win_end=32767,
                 start_frame=1, move_id=self.d2, option=0),
            dict(direction=0x40, button=0x40000008, req=heat, extradata=0, win_start=1, win_end=32767,
                 start_frame=1, move_id=self.f4_heat, option=0),           # Heat: not walked
            dict(direction=0x40, button=0x40000008, req=self.always(), extradata=0, win_start=1, win_end=32767,
                 start_frame=1, move_id=self.f4, option=0),
            dict(direction=M.GROUP_END, button=0, req=0, extradata=0, win_start=0, win_end=0, start_frame=0,
                 move_id=0, option=0)])
        T.t['moves'][self.stance]['cancel'] = T.cancels(
            dict(direction=0x20, button=0x40000001, req=self.always(), move_id=self.jab),
            dict(direction=M.GROUP, move_id=group), T.end())
        T.t['moves'][self.jab]['cancel'] = T.cancels(
            dict(direction=0, button=0x40000001, req=self.always(), win_start=3, win_end=12, move_id=self.jab2),
            T.end(30))

    def always(self):
        return self.T.req((0, 0))

    def test_none_without_bounds(self):
        self.assertIsNone(move_overrides.command_bounds(self.c))

    def test_marks(self):
        self.c.defn.MOVESET['bounds'] = {'Zbr_2RP': True, 'Zbr_6RK': True, 'Zbr_LPLP': False}
        marks = move_overrides.command_bounds(self.c)
        self.assertEqual(marks([(0x4, 2, 0)]), {1: True})                     # d+2
        self.assertEqual(marks([(0x40, 8, 0)]), {1: True})                    # f+4, past the Heat row
        self.assertEqual(marks([(0x20, 1, 0), (0x20, 1, 5)]), {2: False})     # 1,1: its 2nd hit
        self.assertEqual(marks([(0x20, 1, 0), (0x20, 1, 20)]), {})            # too late for the window
        self.assertEqual(marks([(0x20, 2, 0)]), {})                           # no row takes 2

    def test_frames_from_the_row_moving_on(self):
        """A press's frame of a move counts from the frame the previous row moved on at (its start frame, or the
        press's frame when later): the demo's press on a window's last frame is in it, and a string pressed early
        waits for the row's start frame."""
        T = self.T
        third = self.move('Zbr_LPLPLP')
        T.t['moves'][self.jab]['cancel'] = T.cancels(
            dict(direction=0, button=0x40000001, req=self.always(), win_start=3, win_end=12, start_frame=10,
                 move_id=self.jab2), T.end(30))
        T.t['moves'][self.jab2]['cancel'] = T.cancels(
            dict(direction=0, button=0x40000001, req=self.always(), win_start=1, win_end=5, move_id=third),
            T.end(30))
        self.c.defn.MOVESET['bounds'] = {'Zbr_LPLP': True, 'Zbr_LPLPLP': True}
        marks = move_overrides.command_bounds(self.c)
        n = 0x20
        self.assertEqual(marks([(n, 1, 0), (n, 1, 12)]), {2: True})                 # its window's last frame
        self.assertEqual(marks([(n, 1, 0), (n, 1, 13)]), {})
        self.assertEqual(marks([(n, 1, 0), (n, 1, 4), (n, 1, 14)]), {2: True, 3: True})   # 2nd from frame 10 on
        self.assertEqual(marks([(n, 1, 0), (n, 1, 4), (n, 1, 16)]), {2: True})      # (frame 6 of it: too late)
        self.assertEqual(marks([(n, 1, 0), (n, 1, 11), (n, 1, 16)]), {2: True, 3: True})  # (pressed late: from 11)

    def test_a_press_after_the_move_went_on(self):
        """A press after the move went on by an automatic row (no input, always; the earliest) is walked from the
        move it went on to; a row that does not always hold, or one into the stance, is not followed."""
        T = self.T
        on, third = self.move('Zbr_LP_ON'), self.move('Zbr_LPLP3')
        T.t['moves'][self.jab]['cancel'] = T.cancels(
            dict(direction=0, button=0, req=self.T.req((81, 0)), win_start=1, win_end=32767, move_id=self.stance),
            dict(direction=0, button=0, req=self.always(), win_start=20, win_end=20, start_frame=20, move_id=on),
            dict(direction=0, button=0, req=self.always(), win_start=30, win_end=30, start_frame=30,
                 move_id=self.stance), T.end(40))
        T.t['moves'][on]['cancel'] = T.cancels(
            dict(direction=0, button=0x40000001, req=self.always(), win_start=1, win_end=10, move_id=third),
            T.end(30))
        self.c.defn.MOVESET['bounds'] = {'Zbr_LPLP3': True}
        marks = move_overrides.command_bounds(self.c)
        n = 0x20
        self.assertEqual(marks([(n, 1, 0), (n, 1, 25)]), {2: True})          # frame 5 of the move it went on to
        self.assertEqual(marks([(n, 1, 0), (n, 1, 15)]), {})                 # (before it moved on: no row)
        self.assertEqual(marks([(n, 1, 0), (n, 1, 35)]), {})                 # (frame 15 of it: past its window)

    def dash_and_sequence(self):
        """The stance with a dash (f,f) whose move takes f+2, an input sequence b,f+1 (neutral, b, neutral, f+1,
        as converted lists keep them) and the jab; the presses' bound moves named."""
        T = self.T
        self.ff2, self.bf1 = self.move('Zbr_66RP'), self.move('Zbr_46LP')
        self.dash = self.move('Zbr_sDASHF')
        T.t['moves'][self.dash]['cancel'] = T.cancels(
            dict(direction=0x40, button=0x40000002, req=self.always(), win_start=1, win_end=20, move_id=self.ff2),
            T.end(20))
        T.t['input_sequences'].append(dict(s_00=0, window=15, amount=4, inputs=len(T.t['inputs'])))
        T.t['inputs'] += [dict(direction=d, button=b) for d, b in ((0x20, 0x80000000), (0x10, 0x80000000),
                                                                    (0x20, 0x80000000), (0x40, 0x40000001))]
        T.t['moves'][self.stance]['cancel'] = T.cancels(
            dict(direction=move_overrides.SEQ0, button=0, req=self.always(), move_id=self.bf1),
            dict(direction=0x20, button=0x40000001, req=self.always(), move_id=self.jab),
            dict(direction=move_overrides.DASHES[0x40], button=0, req=self.always(), move_id=self.dash),
            dict(direction=0x4, button=0x40000002, req=self.always(), move_id=self.d2), T.end())
        self.c.defn.MOVESET['bounds'] = {'Zbr_66RP': True, 'Zbr_46LP': True, 'Zbr_lp00': True, 'Zbr_2RP': True}
        return move_overrides.command_bounds(self.c)

    def test_a_dash_and_an_input_sequence(self):
        """Every move named gets its mark, a dash's or a motion's too: the stick's taps alone (buttons 0) take the
        dash row (tapped, let go, tapped again) and, with the press, the input sequence they make."""
        marks = self.dash_and_sequence()
        f, n, b = 0x40, 0x20, 0x10
        self.assertEqual(marks([(f, 0, 0), (n, 0, 5), (f, 0, 10), (f, 2, 15)]), {1: True})       # f,F+2
        self.assertEqual(marks([(f, 0, 0), (n, 0, 5), (f, 0, 10), (f, 2, 40)]), {})             # past its window
        self.assertEqual(marks([(b, 0, 0), (n, 0, 1), (f, 1, 3)]), {1: True})                   # b,f+1
        self.assertEqual(marks([(b, 0, 0), (f, 1, 1)]), {1: True})                              # (without neutral)
        self.assertEqual(marks([(0x4, 0, 0), (0x4, 2, 1)]), {1: True})       # the stick pushed before its press
        self.assertEqual(marks([(n, 1, 0), (f, 0, 3)]), {1: True})           # a press, then the stick held alone
        self.assertEqual(marks.moves(), {self.ff2: True, self.bf1: True, self.jab: True, self.d2: True})

    def test_a_string_the_game_goes_on_with(self):
        """A press whose move goes on by itself (an automatic row: no input, always) into a named move is marked:
        the string's later hit bounds (f,f+1+2's second hit); not past the stance, nor a row that does not always
        hold."""
        T = self.T
        second, third = self.move('Zbr_1LP2'), self.move('Zbr_1LP3')
        T.t['moves'][self.jab]['cancel'] = T.cancels(
            dict(direction=0, button=0, req=self.always(), win_start=20, win_end=20, move_id=second), T.end(30))
        T.t['moves'][second]['cancel'] = T.cancels(
            dict(direction=0, button=0, req=self.T.req((81, 0)), win_start=10, win_end=10, move_id=third),
            dict(direction=0, button=0, req=self.always(), win_start=12, win_end=12, move_id=self.stance), T.end(30))
        self.c.defn.MOVESET['bounds'] = {'Zbr_1LP2': True}
        marks = move_overrides.command_bounds(self.c)
        self.assertEqual(marks([(0x20, 1, 0)]), {1: True})
        self.assertTrue(marks.reaches(self.jab))
        self.c.kn['Zbr_sKAM00_'], self.c.newidx['stance'] = 'stance', self.stance
        self.c.defn.MOVESET['bounds'] = {'Zbr_1LP3': True, 'Zbr_sKAM00_': True}
        marks = move_overrides.command_bounds(self.c)
        self.assertEqual(marks([(0x20, 1, 0)]), {})                  # (81: not always; the stance: not walked)
        self.assertIsNone(marks.reaches(self.jab))

    def test_a_stick_no_row_takes_ends_the_walk(self):
        """(a held state the walk does not know, the crouch's rise: no mark rather than the stance's jab)"""
        marks = self.dash_and_sequence()
        self.assertEqual(marks([(0x20, 1, 0)]), {1: True})                                       # the jab
        self.assertEqual(marks([(0x4, 0, 0), (0x20, 0, 21), (0x20, 1, 22)]), {})                 # rising 1
        self.assertEqual(marks([(0x10, 0, 0), (0x20, 0, 1), (0x10, 0, 2), (0x20, 1, 3)]), {})    # b,b: no dash row
        self.assertEqual(marks([(0x40, 0, 0), (0x20, 0, 1), (0x40, 0, 2), (0x40, 4, 3)]), {})    # f,F+3: none


if __name__ == '__main__':
    unittest.main()
