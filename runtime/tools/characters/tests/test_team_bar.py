"""Unit tests of the added fighters' faces on Team Battle's team bars (convert/art.py team_bar_files: the atlas's XML
with their items after the title's, their texture pages; keep_team_bars: a kept fighter's faces as an earlier shared/
has them, else left out, never Lost) and of player 2's pictures mirrored as player 1's are when the layout has player
1's labels in another sprite (Layout.player_one: Team Battle's select screen). Made-up atlases and layouts only; no
game files needed.

    python3 -m unittest tools/characters/tests/test_team_bar.py
"""
import os
import struct
import sys
import types
import unittest

import numpy as np

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, HERE)

from ttt2char import pack                             # noqa: E402
from ttt2char.convert import art                      # noqa: E402
from ttt2char.ttt2 import lmb, nut                    # noqa: E402

W, H = art.TEAM_FACE
TITLE_FACES = 4                                       # (the made-up title's fighters with a 56 x 88 face per player)


def item(n, texid, u, v, w, h, name):
    return '\t<Item id="%d" texid="%d" u="%d" v="%d" width="%d" height="%d" name="%s" />\r\n' % (n, texid, u, v, w, h,
                                                                                                    name)


def title_atlas():
    """A made-up team bar atlas as the title's is made: {key: bytes} of its XML (CRLF, faces of player 1 on texture
    0, a bigger one too, player 2's mirrored on texture 1, a '?' and a mark on texture 2) and its three textures."""
    rng = np.random.default_rng(7)
    p1 = np.zeros((112, 320, 4), np.uint8)
    for i in range(TITLE_FACES):
        face = np.zeros((H, W, 4), np.uint8)
        face[..., 3] = 255
        face[...] = (90, 90, 96, 255)                              # (the frame every fighter's face has)
        face[4:-4, 4:-4] = rng.integers(0, 256, (H - 8, W - 8, 4), dtype=np.uint8)
        face[4:-4, 4:-4, 3] = 255
        p1[0:H, 58 * i:58 * i + W] = face
    p1[0:104, 240:316] = rng.integers(0, 256, (104, 76, 4), dtype=np.uint8)     # (a bigger face, Tiger's)
    p2 = p1[:, ::-1].copy()
    misc = np.zeros((64, 64, 4), np.uint8)
    misc[:, :, :] = (200, 0, 0, 255)
    rows, n = [], 0
    for player, tex in ((0, p1), (1, p2)):
        for i in range(TITLE_FACES):
            u = 58 * i if player == 0 else 320 - 58 * i - W
            rows.append(item(n, player, u, 0, W, H, 'face_t%02d_85_p%d' % (i, player + 1)))
            n += 1
        rows.append(item(n, player, 240 if player == 0 else 4, 0, 76, 104, 'face_tig_85_p%d' % (player + 1)))
        n += 1
    rows.append(item(n, 2, 0, 0, 32, 32, 'face_hatena'))
    rows.append(item(n + 1, 2, 32, 0, 32, 32, 'batsu_lose'))
    text = '<?xml version="1.0"?>\r\n\r\n<Root>\r\n' + ''.join(rows) + '\r\n</Root>\r\n'
    textures = [nut.make_texture(t, g + 1, fmt=2, mips=1) for g, t in enumerate((p1, p2, misc))]
    return {art.TEAM_ITEMS: text.encode('utf-8'), art.TEAM_FACES: nut.write(textures)}


class Archives:
    def __init__(self, entries):
        self.entries = entries

    def read(self, key):
        return self.entries[key]


class Source:
    """A fighter's pictures as art.Sources gives them: a left-to-right ramp (not the same mirrored), its level `tone`."""

    backdrop = None

    def __init__(self, tone=1.0):
        self.tone, self.framed_calls = tone, []

    def framed(self, place, w, h, mirror=False):
        self.framed_calls.append((tuple(place), w, h, bool(mirror)))
        out = np.zeros((h, w, 4), np.float32)
        out[..., 0] = np.linspace(0.0, self.tone, w)[None, :]
        out[..., 1] = 0.3
        out[..., 2] = np.linspace(self.tone, 0.0, h)[:, None]
        out[..., 3] = 1.0
        return out[:, ::-1].copy() if mirror else out


def fighter(code):
    return types.SimpleNamespace(CODE=code, NAME=code.upper())


class TeamBarFiles(unittest.TestCase):
    def setUp(self):
        self.title = title_atlas()
        self.archives = Archives(self.title)
        self.text = self.title[art.TEAM_ITEMS].decode('utf-8')
        self.first = len(art.team_items(self.text))
        self.sources = {0: Source(1.0), 2: Source(0.6)}
        self.files = art.team_bar_files(self.sources, {0: 'kzm', 2: 'vic'}, self.archives)
        self.made = self.files['keys/%08x.bin' % art.TEAM_ITEMS].decode('utf-8')
        self.pages = nut.read(self.files['keys/%08x.add' % art.TEAM_FACES])['textures']

    def test_the_titles_items_stay_first_and_as_they_were(self):
        mine = art.team_items(self.made)
        self.assertEqual(mine[:self.first], art.team_items(self.text))
        last = self.text.rindex('/>') + 2 + 2                       # (its last item's line, CRLF and all)
        self.assertTrue(self.made.startswith(self.text[:last]))
        self.assertTrue(self.made.endswith('\r\n\r\n</Root>\r\n'))
        self.assertNotIn('\r\r', self.made)
        self.assertEqual(self.made.count('\n'), self.made.count('\r\n'))

    def test_two_items_per_fighter_named_as_the_titles_on_its_page(self):
        mine = art.team_items(self.made)[self.first:]
        self.assertEqual([m['name'] for m in mine], ['face_kzm_85_p1', 'face_kzm_85_p2', 'face_vic_85_p1',
                                                    'face_vic_85_p2'])
        self.assertEqual([m['id'] for m in mine], [str(self.first + i) for i in range(4)])
        self.assertEqual([m['texid'] for m in mine], ['3', '3', '5', '5'])      # (three textures of the title's)
        self.assertEqual([m['u'] for m in mine], ['0', '60', '0', '60'])
        self.assertEqual({(m['v'], m['width'], m['height']) for m in mine}, {('0', '56', '88')})

    def test_an_empty_place_has_a_blank_page_and_no_items(self):
        self.assertNotIn('4', [m['texid'] for m in art.team_items(self.made)])
        self.assertEqual(len(self.pages), 3)                        # (a page per place up to the last fighter's)
        self.assertEqual([(t['fmt'], t['w'], t['h'], len(t['mips']), t['gidx']) for t in self.pages],
                         [(2, art.TEAM_PAGE, H, 1, 4 + i) for i in range(3)])
        self.assertEqual(int(nut.decode(self.pages[1])[..., 3].max()), 0)

    def test_player_twos_face_is_player_ones_mirrored_and_framed_as_the_titles(self):
        self.assertEqual([c[3] for c in self.sources[0].framed_calls], [False, True])
        self.assertEqual({c[:3] for c in self.sources[0].framed_calls}, {(art.FACE_TALL, W, H)})
        page = art._float(nut.decode(self.pages[0]))
        one, two = page[:, :W], page[:, art.TEAM_PAGE // 2:art.TEAM_PAGE // 2 + W]
        self.assertTrue(art.mirrored(one, two))
        self.assertLess(np.abs(one[:, ::-1] - two).mean(), 0.02)
        # (where every title face agrees, the frame, it is the title's: a corner)
        np.testing.assert_allclose(one[1, 1, :3], np.array([90, 90, 96]) / 255.0, atol=0.03)
        self.assertGreater(np.abs(one - art._float(nut.decode(self.pages[2]))[:, :W]).mean(), 0.02)   # (its own)

    def test_no_fighters_no_items(self):
        files = art.team_bar_files({}, {}, self.archives)
        self.assertEqual(files['keys/%08x.bin' % art.TEAM_ITEMS].decode('utf-8'), self.text)
        self.assertEqual(nut.read(files['keys/%08x.add' % art.TEAM_FACES])['textures'], [])


class WithoutItems(unittest.TestCase):
    def test_lines_go_and_the_rest_are_numbered_on(self):
        text = title_atlas()[art.TEAM_ITEMS].decode('utf-8')
        n = len(art.team_items(text))
        more = art.with_team_items(text, [(3, 0, 0, W, H, 'face_a_85_p1'), (3, 60, 0, W, H, 'face_a_85_p2'),
                                          (4, 0, 0, W, H, 'face_b_85_p1'), (4, 60, 0, W, H, 'face_b_85_p2')])
        less = art.without_team_items(more, {'face_a_85_p1', 'face_a_85_p2'})
        self.assertEqual(less, art.with_team_items(text, [(4, 0, 0, W, H, 'face_b_85_p1'),
                                                          (4, 60, 0, W, H, 'face_b_85_p2')]))
        self.assertEqual([m['id'] for m in art.team_items(less)], [str(i) for i in range(n + 2)])
        self.assertEqual(art.without_team_items(more, set()), more)


class Kept(unittest.TestCase):
    """keep_team_bars: shared/ made again while a fighter's game cannot be read (its pictures Blank)."""

    def setUp(self):
        self.archives = Archives(title_atlas())
        self.codes = {0: 'kzm', 2: 'vic'}
        # (the earlier shared/: both from their games)
        self.earlier_files = art.team_bar_files({0: Source(1.0), 2: Source(0.6)}, self.codes, self.archives)
        self.kept = [(2, fighter('vic'))]

    def made_again(self):
        """shared/'s team bar files made again with Victor's pictures blank (art.Blank's: nothing)."""
        blank = Source(0.0)
        blank.framed = lambda place, w, h, mirror=False: np.zeros((h, w, 4), np.float32)
        return art.team_bar_files({0: Source(1.0), 2: blank}, self.codes, self.archives)

    def names(self, files):
        return [m['name'] for m in art.team_items(files['keys/%08x.bin' % art.TEAM_ITEMS].decode('utf-8'))]

    def test_its_page_as_the_earlier_ones(self):
        files = art.keep_team_bars(self.made_again(), self.earlier_files.get, self.kept, self.archives)
        pages = nut.read(files['keys/%08x.add' % art.TEAM_FACES])['textures']
        before = nut.read(self.earlier_files['keys/%08x.add' % art.TEAM_FACES])['textures']
        self.assertEqual(pages[2]['mips'], before[2]['mips'])
        self.assertEqual(pages[0]['mips'], before[0]['mips'])        # (made again the same)
        self.assertIn('face_vic_85_p2', self.names(files))
        self.assertEqual(files['keys/%08x.bin' % art.TEAM_ITEMS], self.earlier_files['keys/%08x.bin' % art.TEAM_ITEMS])

    def test_left_out_never_lost_when_the_earlier_ones_lack_them(self):
        title_items = self.archives.read(art.TEAM_ITEMS)
        moved = art.team_bar_files({0: Source(1.0), 1: Source(0.6)}, {0: 'kzm', 1: 'vic'}, self.archives)
        short = dict(self.earlier_files)
        short['keys/%08x.add' % art.TEAM_FACES] = nut.write(
            nut.read(self.earlier_files['keys/%08x.add' % art.TEAM_FACES])['textures'][:2])
        for why, earlier in (('a shared/ made before the team bars', {}),
                             ('its items not in the earlier XML (the title\'s)',
                              dict(self.earlier_files, **{'keys/%08x.bin' % art.TEAM_ITEMS: title_items})),
                             ('its items at another place', moved),
                             ('no page at its place', short),
                             ('the earlier pages unreadable',
                              dict(self.earlier_files, **{'keys/%08x.add' % art.TEAM_FACES: b'not NTP3'}))):
            files = art.keep_team_bars(self.made_again(), earlier.get, self.kept, self.archives)
            self.assertEqual(self.names(files)[-2:], ['face_kzm_85_p1', 'face_kzm_85_p2'], why)
            self.assertNotIn('face_vic_85_p1', self.names(files), why)
            self.assertEqual(len(nut.read(files['keys/%08x.add' % art.TEAM_FACES])['textures']), 3, why)

    def test_keep_takes_the_team_bars_last(self):
        # (keep() hands its files to keep_team_bars after the HUD's: none kept, nothing changes)
        files = self.made_again()
        self.assertIs(art.keep(files, {}.get, [], self.archives), files)


# ------------------------------------------------------------------------------------------------ player 2 mirrored
def payload_of_symbols(names):
    out = [struct.pack('>I', len(names))]
    for name in names:
        b = name.encode('latin1')
        out.append(struct.pack('>I', len(b)) + b + bytes(((len(b) + 4) & ~3) - len(b)))
    return b''.join(out)


def records(t, rows):
    fmt = lmb.Records.FORMATS[t]
    return lmb.Records(t, struct.pack('>I', len(rows)) + b''.join(struct.pack(fmt, *r) for r in rows))


def words(t, values):
    return lmb.Words(t, struct.pack('>%dI' % len(values), *values))


CODES = ['pau', 'ali', 'jun']


def two_rows_layout():
    """A layout as Team Battle's select screen is made: player 1's faces in one sprite (10: a label per fighter,
    face_p1_<code>, showing its shape at depth 0), player 2's in another (11, face_p2_<code>), both placed by the
    root (12); shapes 1-3 player 1's (pau, ali, jun), 4-6 player 2's, each a 16 x 16 region of one 64 x 64 page."""
    names = [''] + ['face_p%d_%s' % (p, c) for p in (1, 2) for c in CODES] + ['pic', 'row', 'page']
    sym = {n: k for k, n in enumerate(names)}

    def shape(cid, x, y):
        u0, v0, u1, v1 = x / 64, y / 64, (x + 16) / 64, (y + 16) / 64
        return lmb.Shape(cid, 0, [lmb.Graphic(0, [[0, 0, u0, v0], [16, 0, u1, v0], [16, 16, u1, v1],
                                                  [0, 16, u0, v1]], [0, 1, 2, 0, 2, 3])])

    def row(sid, player, first):
        labels = [lmb.Label(sym['face_p%d_%s' % (player, c)], i) for i, c in enumerate(CODES)]
        frames = [lmb.Frame(i, [lmb.Place(char=first + i, pid=10 * player + i, name=sym['pic'], depth=0,
                                          mode=lmb.MODE_REPLACE if i else lmb.MODE_PLACE)]) for i in range(3)]
        keys = [lmb.Frame(i, [lmb.Place(char=first + i, pid=10 * player + i, name=sym['pic'], depth=0)], True)
                for i in range(3)]
        return lmb.Sprite(sid, 3, labels, frames, keys)
    lm = lmb.Lmb()
    lm.header = b'LMB\0' + bytes(0x3C)
    lm.trailer = b''
    root = lmb.Sprite(12, 1, [], [lmb.Frame(0, [lmb.Place(char=10, pid=30, name=sym['row'], depth=0),
                                                 lmb.Place(char=11, pid=31, name=sym['row'], depth=1)])])
    lm.items = [lmb.Symbols(payload_of_symbols(names)), records(lmb.T_COLORS, []),
                records(lmb.T_MATRICES, [(1, 0, 0, 1, 0, 0)]), records(lmb.T_POSITIONS, [(0, 0)]),
                records(lmb.T_BOUNDS, [(0, 0, 16, 16)]), records(lmb.T_ATLASES, [(0, sym['page'], 64, 64)]),
                words(lmb.T_PROPS, [0, 1, 2, 12, 0xFFFFFFFF, 12, 1 << 16, 0x42700000, 0x44A00000, 0x44340000, 0, 0]),
                words(lmb.T_COUNTS, [6, 0, 3, 0])]
    lm.items += [shape(1 + i, 16 * i, 0) for i in range(3)] + [shape(4 + i, 16 * i, 32) for i in range(3)]
    lm.items += [row(10, 1, 1), row(11, 2, 4), root, lmb.Raw(lmb.T_END, b'')]
    lm.props[3] = 40
    lm = lmb.Lmb.read(lm.write())
    # the page: player 1's faces (a ramp each, different levels) in its top half, player 2's mirrored in the bottom
    page = np.zeros((64, 64, 4), np.uint8)
    page[..., 3] = 255
    for i in range(3):
        face = np.zeros((16, 16, 4), np.uint8)
        face[..., 0] = np.linspace(0, 80 + 80 * i, 16).astype(np.uint8)[None, :]
        face[..., 1] = 40 * i
        face[..., 3] = 255
        page[0:16, 16 * i:16 * i + 16] = face
        page[32:48, 16 * i:16 * i + 16] = face[:, ::-1]
    textures = nut.read(nut.write([nut.make_texture(page, 0, fmt=2, mips=1)]))
    return lm, textures


class PlayerTwoMirrored(unittest.TestCase):
    def test_player_ones_pictures_found_in_another_sprite(self):
        lm, textures = two_rows_layout()
        source = Source(1.0)
        source.title_name = lambda w, h: np.zeros((h, w, 4), np.float32)
        layout = art.Layout(lm, textures, source, 'kzm', CODES, pack.place(0))
        layout.add_labels()
        self.assertTrue(layout.changed)
        self.assertEqual([c[3] for c in source.framed_calls], [False, True])     # (player 1's, then player 2's)
        sprites = {sp.id: lm.labels_of(sp) for sp in lm.sprites()}
        self.assertIn('face_p1_kzm', sprites[10])
        self.assertIn('face_p2_kzm', sprites[11])

    def test_none_when_no_sprite_has_them(self):
        lm, textures = two_rows_layout()
        layout = art.Layout(lm, textures, Source(1.0), 'kzm', CODES, pack.place(0))
        row = [sp for sp in lm.sprites() if sp.id == 11][0]
        self.assertIsNone(layout.player_one(row, lm.labels_of(row), 'face_p3_', '', 0, (16, 16), False))
        ref = layout.player_one(row, lm.labels_of(row), 'face_p1_', '', 0, (16, 16), False)
        self.assertEqual(ref.shape, (3, 16, 16, 4))


if __name__ == '__main__':
    unittest.main()
