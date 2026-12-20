"""Tekken 3 command lists (tekken3/names3.py): a made-up list (word tokens, a state, alternatives, groups, a note),
the input notation, and word images read with a made-up font.

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_names.py'
"""
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char.tekken3 import bns, names3 as N      # noqa: E402
import test_tekken3_exe as TE                       # noqa: E402
import test_tekken3_pictures as TP                  # noqa: E402

GLYPHS = {chr(c): np.random.default_rng(c).random((12, 6)) < 0.4 for c in range(0x21, 0x80)}
GLYPHS[' '] = np.zeros((12, 6), bool)
WORDS = {0x01: 'Zap', 0x14: 'Whilst', 0xA1: 'Hop ', 0xA4: 'Kickity', 0xC3: 'End'}     # (k 0, 0x13, 0x1F, 0x22, 0x41)


def texture(words=WORDS, spoil=None):
    """A made-up font and words texture (120 x 128 4-bit values) and its widths; spoil: (code, cell) to change."""
    planes = np.zeros((4, 120, 128), bool)
    for ch, g in GLYPHS.items():
        i = ord(ch) - 0x20
        planes[(i >> 4) & 3, (i >> 6) * 12:(i >> 6) * 12 + 12, (i & 15) * 6:(i & 15) * 6 + 6] = g
    widths = [0] * N.WORD_COUNT
    probe = N.Words([np.zeros((120, 128), bool)] * 4, widths)
    for code, text in words.items():
        k = N.word_index(code)
        widths[k] = len(text)
        p, x, y = probe.place(k)
        for n, ch in enumerate(text):
            planes[p, y:y + 12, x + 6 * n:x + 6 * n + 6] = GLYPHS[ch]
        if spoil and spoil[0] == code:
            planes[p, y + 5, x + 6 * spoil[1] + 2] ^= True
    values = sum(planes[p].astype(np.uint8) << p for p in range(4))
    return values, widths


def entry(name, command):
    return bytes(name) + b'\0' + bytes(command) + b'\0'


LIST = bytes([4]) + entry(b'Big \x01', b'\x84\x8c\x94') \
    + entry(b'\xa4 @#', b'\x14 hopping,\x89\x9d or \xa0') \
    + entry(b'@# to \xa1\xc3', b'\x8e (\x8d or \x8f)\x92') \
    + entry(b'Grab\xfc\xfb\xfb [\xc3]', b'\x84\x84 (or \x8c)\x94')


class Tokens(unittest.TestCase):
    def test_kinds(self):
        got = N.tokens(b'\x05ab\xfb\xfc\xfd\xfe\x80\x9f\xffH\xff\xffz\xa1')
        self.assertEqual(got, [N.Word(5), 'ab\t\n  ', N.Glyph(0x80), N.Glyph(0x9F), N.Escape(ord('H')), '\xffz',
                               N.Word(0xA1)])

    def test_word_index(self):
        self.assertEqual([N.word_index(c) for c in (0x00, 0x01, 0x1F, 0x20, 0xA0, 0xA1, 0xC3, 0xC4)],
                         [None, 0, 0x1E, None, None, 0x1F, 0x41, None])


class Notation(unittest.TestCase):
    def test_steps(self):
        self.assertEqual(N.notation(N.steps([0x81, 0x82, 0x84, 0x93])), 'd, d/f, f+2')
        self.assertEqual(N.notation(N.steps([0x8C, 0x94, 0x94])), 'F+1+2, 1+2')
        self.assertEqual(N.notation(N.steps([0x80, 0x90, 0x95])), 'd/b, N+3')
        self.assertEqual(N.notation(N.steps([0x96, 0x9B, 0xA0])), '1+3, 2+4, 1+2+3+4')
        self.assertEqual(N.steps([0x8F, 0x99]), [N.Step('u/f', True, (4,))])


class Parse(unittest.TestCase):
    def setUp(self):
        self.entries = N.parse(LIST + b'junk after')

    def test_entries(self):
        e = self.entries
        self.assertEqual(len(e), 4)
        self.assertEqual([N.notation(a) for a in e[0].inputs], ['f, F+1+2'])
        self.assertEqual(e[1].state, [N.Word(0x14), ' hopping,'])
        self.assertEqual([N.notation(a) for a in e[1].inputs], ['D+3+4', '1+2+3+4'])
        self.assertEqual([N.notation(a) for a in e[2].inputs], ['U, U/B+1', 'U, U/F+1'])
        self.assertEqual([N.notation(a) for a in e[3].inputs], ['f, f+1+2', 'f, f, F+1+2'])
        self.assertEqual(e[3].name, ['Grab'])
        self.assertEqual(e[3].note, ['\t\t [', N.Word(0xC3), ']'])
        self.assertTrue(all(x.rest == '' for x in e))

    def test_refused(self):
        with self.assertRaises(N.ListError):
            N.parse(b'')
        with self.assertRaises(N.ListError):
            N.parse(LIST[:-3])
        self.assertIsInstance(N.ListError('x'), N.InputError)

    def test_text_left_over(self):
        e, = N.parse(bytes([1]) + entry(b'X', b'\x84 hold \x93'))
        self.assertEqual(e.rest, 'hold')


class Words(unittest.TestCase):
    def test_read(self):
        values, widths = texture()
        words = N.Words(N.texture_planes(values), widths)
        for code, text in WORDS.items():
            self.assertEqual(words.words[code], text)
        self.assertEqual(words.unread, {})
        self.assertEqual(words.words[0x02], '')                 # (no width: nothing)

    def test_unread(self):
        values, widths = texture(spoil=(0xA4, 3))
        words = N.Words(N.texture_planes(values), widths)
        self.assertNotIn(0xA4, words.words)
        self.assertEqual(words.unread, {0xA4: [3]})

    def test_names(self):
        values, widths = texture(spoil=(0xA4, 0))
        m = N.MoveList(LIST, N.Words(N.texture_planes(values), widths))
        self.assertEqual(m.unread_words(), [0xA4])
        self.assertEqual(m.unread_words(own={0xA4: 'Mine'}), [])
        names = m.names(own={0xA4: 'Mine'})
        self.assertEqual(names[0], (0, 'Big Zap', ['f, F+1+2']))
        self.assertEqual(names[1][1], 'Mine (1)')
        self.assertEqual(names[2][1], '(1) to Hop End')
        self.assertEqual(m.text(m.entries[1]), '{word 0xa4} (1)')
        self.assertEqual(m.state(m.entries[1]), 'Whilst hopping')
        self.assertEqual(m.note(m.entries[3]), '[End]')


class FromTheCopy(unittest.TestCase):
    def test_read(self):
        values, widths = texture()
        slot = 9
        textures = TP.tim(np.zeros((4, 8), np.uint8), 8, [0] * 256) + TP.tim(values, 4, at=N.FONT_PLACE)
        container = TP._container([textures, b'a', b'b', b'c', LIST])
        f = TE.FakeExe(size=0x90000)
        f.put(N.WIDTHS, '%dB' % N.WORD_COUNT, *widths)

        class Copy:
            exe = f.exe()

            def bns(self, n):
                return container if n == bns.slot_entry(slot, 'container') else b''

        lines = []
        m = N.read(Copy(), slot, log=lines.append)
        self.assertEqual([n for _, n, _ in m.names()], ['Big Zap', 'Kickity (1)', '(1) to Hop End', 'Grab'])
        self.assertIn('4 entries', lines[0])
        with self.assertRaises(N.ListError):
            N.read(Copy(), slot + 1)

    def test_no_font(self):
        with self.assertRaises(N.ListError):
            N.words_from([], [0] * N.WORD_COUNT)


if __name__ == '__main__':
    unittest.main()
