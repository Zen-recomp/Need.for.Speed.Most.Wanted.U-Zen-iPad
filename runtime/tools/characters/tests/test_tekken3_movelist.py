"""Command-list entries walked from a state (convert/movelist_rows.py, the entry option 'state' the Tekken 3 fighter's
definition uses: while crouching, while jumping, a stick held on into the next move), on synthetic movesets."""
import unittest

from ttt2char.convert import movelist_rows as R
from test_movelist_rows import Moveset, ONLY, THREE, FOUR, glyphs, read_mvlt

D, DB, DF, U, F = 0x4, 0x2, 0x8, 0x100, 0x40
TF = THREE | FOUR


def made_up():
    """A stance with a jump (u alone), a crouch (alias slot 2) with d/f+3+4 and d|d/b+3+4, the latter into a move whose
    first frame with d/b held goes on to another; the jump's 3+4 early is one move, later another."""
    m = Moveset()
    ram, low, oops, crush, heli = (m.move([]) for _ in range(5))
    turn = m.move([m.row(DB, 0, oops, window=(1, 1)), m.row(0, 0, low, window=(2, 23), start=23)])
    crouch = m.move([m.row(DF, ONLY | TF, ram), m.row(D | DB, ONLY | TF, turn)])
    jump = m.move([m.row(0x240, ONLY | TF, crush, window=(1, 8)), m.row(0, ONLY | TF, heli, window=(1, 15), start=15)])
    m.set_rows(m.stance, [m.row(D, ONLY | TF, turn), m.row(U, 0, jump)])
    m.aliases = [0, m.stance, crouch]
    return m, dict(ram=ram, low=low, oops=oops, crush=crush, heli=heli, turn=turn, crouch=crouch, jump=jump)


class StateWalk(unittest.TestCase):
    def setUp(self):
        self.m, self.k = made_up()

    def walk(self, state):
        return R.Walk(self.m.T, self.m.aliases, 2000, state)

    def test_starts(self):
        self.assertIsNone(self.walk(None).start)
        self.assertEqual(self.walk('crouch').start, self.k['crouch'])
        self.assertEqual(self.walk('jump').start, self.k['jump'])         # (the stance's u alone goes there)

    def test_the_stance_walk_is_unchanged(self):
        w = self.walk(None)
        found = R.paths(w, {self.k['ram'], self.k['oops'], self.k['heli'], self.k['turn']})
        self.assertEqual(set(found), {self.k['turn']})                   # (no held sticks, no state's moves)

    def test_crouch_with_a_held_stick(self):
        w = self.walk('crouch')
        path = R.paths(w, {self.k['oops']})[self.k['oops']]
        self.assertEqual([s[0] for s in path], [('press', (D, TF)), ('hold', DB)])
        text, inputs, plain, now, begun = R.render(w, path)
        # D held (the crouch), then d/b+3+4 pressed together (the press's row takes d/b too), d/b still held
        self.assertEqual(text, glyphs(('d', 1 + 8), ('d', 0), ('b', TF)))
        self.assertEqual([tuple(b) for b in inputs], [(0, 0x40, 21, 1), (0x60, 0xC0, 1, 2), (0, 0xC0, 2, 0)])
        self.assertIsNone(plain)

    def test_crouch_press(self):
        w = self.walk('crouch')
        path = R.paths(w, {self.k['ram']})[self.k['ram']]
        text, inputs, _, _, _ = R.render(w, path)
        self.assertEqual(text, glyphs(('d', 1 + 8), ('d', 2), ('b', TF)))
        self.assertEqual([tuple(b) for b in inputs], [(0, 0x40, 21, 1), (0x60, 0x60, 1, 2)])

    def test_jump_press_frame(self):
        w = self.walk('jump')
        path = R.paths(w, {self.k['heli'], self.k['crush']})
        self.assertEqual(path[self.k['heli']][0][:2], (('press', (R.NEUTRAL, TF)), 10))
        text, inputs, _, _, _ = R.render(w, path[self.k['heli']])
        self.assertEqual(text, glyphs(('d', 6 + 8), ('b', TF)))
        # u held 3 frames, held on (a jump let go early is another jump), then the press at the jump's frame 10
        self.assertEqual([tuple(b) for b in inputs], [(0, 0x10, 3, 1), (0, 0x10, 9, 0), (0x60, 0, 1, 1)])

    def test_convert_with_states(self):
        k = self.k
        entries = ['Moves', (k['oops'], 'A', {'state': 'crouch'}), (k['heli'], 'B', {'state': 'jump'}),
                   (k['ram'], 'C', {}), (k['turn'], 'D', {})]
        logs = []
        _, rows, demos = read_mvlt(R.convert(self.m.T, self.m.aliases, entries, log=logs.append))
        self.assertIn('Moves', rows[0]['strings'][0])                                   # (a title, decorated)
        self.assertEqual([e['strings'][0] for e in rows[1:]], ['A', 'B', 'D'])          # (C: not from the stance)
        self.assertEqual(rows[1]['strings'][3], glyphs(('d', 1 + 8), ('d', 0), ('b', TF)))
        self.assertEqual(rows[2]['strings'][3], glyphs(('d', 6 + 8), ('b', TF)))
        self.assertEqual(demos[0][1][0], bytes([0, 0x40, 21, 1]))
        self.assertTrue(any('no input from the stance reaches C' in s for s in logs))

    def test_a_state_without_its_move(self):
        m = Moveset()
        target = m.move([])
        m.set_rows(m.stance, [m.row(0, ONLY | THREE, target)])
        m.aliases = [0, m.stance, m.stance]
        self.assertIsNone(R.Walk(m.T, m.aliases, 2000, 'jump').start)
        logs = []
        out = R.convert(m.T, m.aliases, [(target, 'A', {'state': 'jump'}), (target, 'B', {})], log=logs.append)
        _, rows, _ = read_mvlt(out)
        self.assertEqual([e['strings'][0] for e in rows], ['B'])


if __name__ == '__main__':
    unittest.main()
